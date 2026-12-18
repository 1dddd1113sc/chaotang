# -*- coding: utf-8 -*-
"""timesys.py —— 时辰 / 体能系统（F 项）

全部逐条对齐 ``game_raw/main.min.js``，不臆造。

原版实证
========

1) 日内时辰表（``DataManager.timeData``）::

       TimeData: this.time = ["清晨", "晌午", "晚上", "深夜"]
                 this.season = ["春", "夏", "秋", "冬"]
                 this.month = ["正月", "二月", …, "腊月"]
       getUserTime() { return timeData.time[getUserInfo("time")] }

   → ``UserInfoManager.time`` 取值 0..3，就是**第几个时段**，不是「已推进次数」。

2) 推进一步的完整语义（``UserInfoManager.setDirTime``）::

       setDirTime(e) {
         if ("过一天" === e) { setUserInfo("time", 4); … }        // 直接 +4
         else                { setUserInfo("time", 1); … }        // 平常 +1
         …
         min_time = 0;
         if (time > 3) {                                          // ★ 跨天
           time = 0;
           month++;
           if (month >= 12) { month = 0; year++; age++; }
         }
         if (跨天) userInfo.huihe += 1;
       }

   ``setUserInfo`` 是**累加**（``setUserInfo("time",1)`` 未传第三参 → 增量）。
   所以 ``time`` 每天走 0→1→2→3→4，第 4 次推进令 ``time>3`` 成立 → 归 0 并跨天。
   **4 步一天。**

3) 跨天的月/年推进**不在这里做**：本项目的月引擎是 ``monthly.run(advance_clock=True)``，
   它做的正是 ``huihe+1`` / ``month+1`` / ``>=12 归零 + year+1 + age+1``，与原版逐字一致。
   故本模块只推**日内**钟点，跨天交 ``monthly.run``，绝不两处各推一套（否则双倍结算）。

4) 时辰不是唯一的"消耗"：原版每个动作结束都走 ``timelapse()`` → ``setTime("")``，
   即**一切耗时动作各推一步**。重建版原先只在 halls.py 里写了个 ``uim["time"] = ""``
   的壳（既不自增也不跨天），导致**休憩回体力零代价、可无限刷**。本模块补上真推进。

5) 体能 ``tineng``（``cd_items[31]``，max 1000）决定**体力上限**::

       tiliMax = cd_init[juben][11].max + round(tineng / 10)
       initData(): _userInfo.tili = _userInfo.tiliMax = 上式

   实测印证：``cd_init__free[11] = {name:"tili", max:100}``、``cd_init__free[8].tineng=100``
   → ``100 + round(100/10) = 110``，与真实存档 ``game_100`` 的 ``tiliMax=110`` **完全吻合**。
   （cainiao / hougong 两档基数是 120。）

6) 体力归零的后果（``tiLiPunish``）::

       皇上晕倒了…【体力恢复，健康减少】
       userInfo.tili = 75; setUserInfo("shouming", -2)

7) 玩法入口统一用 ``elapse``。普通行动的第四步和「过一天」都执行一次月结，
   成功后同时提交时段、年月与世界变化。``advance`` 仅提供日内时段原语。

8) 熬夜（帝卡 2149 才有细刻 shichen 层，``dzxyTime``）：本文档**不实现**，
   理由见 ``docs/archive/mechanics/时辰体能-原版实证与实现-2026-10-20.md``「未做」一节。
"""
from copy import deepcopy

# ── 时辰表：逐字搬 DataManager/TimeData.time ────────────────────────────
PHASES = ("清晨", "晌午", "晚上", "深夜")
PER_DAY = len(PHASES)          # 4 步一天（time 0..3，第 4 步跨天）

NIGHT_FROM = 2                 # time >= 2 即入夜（原版「夜已深了」按此项判定）

# 体力上限基数：cd_init__<juben>[11].max
TILI_BASE = {"free": 100, "housong": 100, "cainiao": 120, "hougong": 120,
             "lishi": 100, "zidingyi": 100}
TILI_BASE_DEFAULT = 100

# 晕倒惩罚（tiLiPunish，逐字对齐原版 callBackFunc）::
#     userInfo.tili = 75;
#     setUserInfo("shouming", -2);
#     setUserInfoByMax("jiankang", cd_items[5], -20)
FAINT_TILI = 75
FAINT_SHouMING = -2
FAINT_JIANKANG = -20


def _num(v, default=0):
    """存档里的数值字段常是 '' / None / '3' 混杂，统一取整。"""
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return default
        try:
            return int(float(s))
        except ValueError:
            return default
    return default


def time_num(uim):
    """当前时段序号（0..4）。空串 / None / 缺字段都按 0（原版未推进时即 0）。

    注意：4 是**瞬时值**——只在「第 4 步刚推完、尚未归零」时出现，
    ``advance`` 会立刻把它压回 0 并报跨天。存档里不该长期停在 4。
    """
    t = _num((uim or {}).get("time"), 0)
    return max(0, min(PER_DAY, t))


def phase(uim):
    """时段名（清晨/晌午/晚上/深夜）。time 已是 4（待归零）时按深夜算。"""
    return PHASES[min(time_num(uim), PER_DAY - 1)]


def is_night(uim):
    """是否入夜：time >= 2（晚上 / 深夜）。"""
    return time_num(uim) >= NIGHT_FROM


def is_day(uim):
    return not is_night(uim)


def steps_left(uim):
    """今日还能走几步（跨天前剩余）。time=0 → 4 步，time=3 → 1 步。"""
    return max(0, PER_DAY - time_num(uim))


def day_used(uim):
    """今日是否已动过一步（原版 `userInfo.time > 0` 口径）。

    ⚠ 原版用这个判「宣政殿空无一人」（今日已散朝）。重建版同一口径，见
      actions._validate_shangchao。
    """
    return time_num(uim) > 0


def tili_max_of(uim, juben="free"):
    """体力上限 = 基数 + round(体能/10)（原版 initData / zhuangDingMaxTip 同式）。

    ⚠ 优先用存档里的 ``tiliMax``（原版也会把它落档）；只在缺省时按体能推算，
      这样既尊重既成事实，也能在新建号时给出正确初值。
    """
    have = _num((uim or {}).get("tiliMax"), 0)
    if have > 0:
        return have
    base = TILI_BASE.get(str(juben or "free"), TILI_BASE_DEFAULT)
    return base + round(_num((uim or {}).get("tineng"), 0) / 10)


def init_tili(uim, juben="free"):
    """新建号口径：tili 与 tiliMax 同值（原版 initData 两行同式）。"""
    mx = tili_max_of(uim, juben) if _num((uim or {}).get("tiliMax"), 0) > 0 \
        else TILI_BASE.get(str(juben or "free"), TILI_BASE_DEFAULT) \
        + round(_num((uim or {}).get("tineng"), 0) / 10)
    uim["tili"] = mx
    uim["tiliMax"] = mx
    return mx


def advance(state, mode="", apply=True):
    """推进时辰一步（原版 ``setTime("")`` / ``setTime("过一天")``）。

    mode == "过一天" → +4（必定跨天），否则 +1。
    跨天时把 ``time`` 归 0 并返回 ``跨天=True``；**月/年/回合的推进交给
    ``monthly.run(advance_clock=True)``**，本函数不碰 month/huihe，避免双倍结算。

    返回
    ----
    {"模式","时钟","时辰","时辰名","跨天","今日剩余","体感"}
    """
    if not apply:
        uim = (state or {}).get("UserInfoManager") or {}
        return {"模式": mode, "时钟": time_num(uim), "时辰": phase(uim),
                "时辰名": phase(uim), "跨天": False,
                "今日剩余": steps_left(uim), "今日已动": day_used(uim),
                "体感": "夜" if is_night(uim) else "昼", "未落档": True}

    uim = state.setdefault("UserInfoManager", {})
    step = PER_DAY if mode == "过一天" else 1
    before = time_num(uim)
    t = before + step
    crossed = t > PER_DAY - 1          # time > 3

    uim["time"] = 0 if crossed else t
    uim["min_time"] = 0                # 原版每次 setDirTime 都清 min_time
    after = time_num(uim)
    return {
        "模式": mode or "平常",
        "时钟": after,
        "时辰名": phase(uim),
        "时辰": after,
        "跨天": crossed,
        "今日剩余": steps_left(uim),
        "今日已动": day_used(uim),
        "体感": "夜" if is_night(uim) else "昼",
        "推进": step,
        "前一时段": PHASES[min(before, PER_DAY - 1)],
    }


def elapse(state, mode="", apply=True):
    """推进行动时间，跨过深夜时完成一次世界结算。

    原版用四个日内时段表示一个月的行动周期。所有结算先在副本上完成，
    失败向调用方抛出，原状态保持调用前的值。预览返回推演结果，不提交副本。
    """
    working = deepcopy(state)
    res = advance(working, mode=mode) if mode else advance(working)
    if res.get("跨天"):
        import monthly
        rep = monthly.run(working, advance_clock=True, apply=apply, strict=True)
        if not isinstance(rep, dict) or rep.get("ok") is not True:
            raise RuntimeError("月度结算未完成，请重试本次行动")
        uim = working["UserInfoManager"]
        uim["time"] = 0
        uim["min_time"] = 0
        uim["shangChao"] = 0
        for gate in ("noShangChaouiHe", "noStudyHuiHe", "noYiHongYuanHuiHe"):
            if gate in uim:
                uim[gate] = 0
        for key in ("_turn_seq", "noStudyHuiHe_day", "noYiHongYuanHuiHe_day"):
            uim.pop(key, None)
        res["月结"] = rep
        res["跨天后"] = {"月": _num(uim.get("month")), "年": _num(uim.get("year")),
                        "回合": _num(uim.get("huihe"))}
    if apply:
        # GameClock 和既有调用方可持有 UserInfoManager 的引用。
        current_uim = state.get("UserInfoManager")
        if isinstance(current_uim, dict):
            current_uim.clear()
            current_uim.update(working["UserInfoManager"])
            working["UserInfoManager"] = current_uim
        state.clear()
        state.update(working)
    else:
        res["未落档"] = True
    return res


def advance_month(state, apply=True):
    """结束当前行动周期并进入下月，与普通行动跨过深夜共用结算。"""
    return elapse(state, mode="过一天", apply=apply)


def faint_check(state):
    """体力归零 → 晕倒（原版 ``tiLiPunish``）。返回惩罚明细，未晕倒返回 None。

    原版触发点：动作算完体力后判 ``tili <= 0`` 即弹「皇上晕倒了」剧情，
    回调里把三样一次改完::

        userInfo.tili = 75;
        setUserInfo("shouming", -2);
        setUserInfoByMax("jiankang", cd_items[5], -20)

    ⚠ **只在体力归零的那一刻触发一次**：本函数顺手把体力抬回 75，
      所以同一段"体力见底"不会每步都罚一遍（原版同理，弹窗只出一次）。

    ``setUserInfoByMax`` 的钳制语义按 ``max`` 处理（健康不足 20 时落到 1，
    与原版 ``setUserInfoByMax`` 一致：``max(0, v)`` 后再判上限）。
    """
    uim = (state or {}).get("UserInfoManager") or {}
    tili = _num(uim.get("tili"), 0)
    if tili > 0:
        return None
    uim["tili"] = FAINT_TILI
    out = {"体力": FAINT_TILI, "健康": 0, "寿元": 0}
    if "shouming" in uim:
        before = _num(uim.get("shouming"), 0)
        uim["shouming"] = before + FAINT_SHouMING
        out["寿元"] = FAINT_SHouMING
        out["寿元现值"] = uim["shouming"]
    if "jiankang" in uim:
        before = _num(uim.get("jiankang"), 0)
        # 原版 setUserInfoByMax：数值下钳到 0，不越过上限
        uim["jiankang"] = max(0, before + FAINT_JIANKANG)
        out["健康"] = uim["jiankang"] - before
        out["健康现值"] = uim["jiankang"]
    out["台词"] = ["皇上，不好皇上晕倒了。快叫御医。",
                  "御医：皇上请勿过于操劳，请保重龙体。【体力恢复，健康减少】"]
    return out


def time_state(deep):
    """给界面用：时辰 / 体力 / 体能 一屏读全。"""
    uim = (deep or {}).get("UserInfoManager") or {}
    t = time_num(uim)
    mx = tili_max_of(uim, uim.get("juben"))
    tili = _num(uim.get("tili"), 0)
    return {
        "时钟": t,
        "时辰": phase(uim),
        "时辰序号": min(t, PER_DAY - 1),
        "时段表": list(PHASES),
        "昼夜": "夜" if is_night(uim) else "昼",
        "今日已动": day_used(uim),
        "今日剩余": steps_left(uim),
        "每回合步数": PER_DAY,
        "临朝中": uim.get("shangChao") == 1,
        "体力": tili,
        "体力上限": mx,
        "体力占比": round(tili / mx, 4) if mx else 0,
        "体能": _num(uim.get("tineng"), 0),
        "体能换算上限": TILI_BASE.get(str(uim.get("juben") or "free"), TILI_BASE_DEFAULT)
                        + round(_num(uim.get("tineng"), 0) / 10),
        "回合": _num(uim.get("huihe"), 0),
        "月": _num(uim.get("month"), 0),
        "年": _num(uim.get("year"), 0),
    }
