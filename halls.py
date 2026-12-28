# -*- coding: utf-8 -*-
"""halls.py —— 宫殿内的「实做」动作（C 项：口谕 → 二级界面）

原版实证（`game_raw/main.min.js`，三座学习类宫殿共用一套结构）：

    studyEvent(属性, {type}, 回调) → 8 条随机对白取一条 → num ∈ {0,3,1,2,1,2,1,2}
    r = [2,4,6,8][num]                  // 属性增幅
    s = -(基数) + num                    // 体力消耗（基数：藏书/琴音 8，习武 10）
    setUserInfoByMax(属性, cd_items[上限], r)
    setUserInfoByMax("tili", cd_items[6]=100, s)
    结束：setTime("")                    // 消耗本回合行动时段

| 宫殿 | 函数 | 加属性 | 上限条目 | 体力基数 |
|---|---|---|---|---|
| 藏书阁 | `cangShuGe` | **wenxue 文学** | cd_items[28] max=1000 | 8 |
| 习武场 | `xiWuChang` | **wuli 武力** | cd_items[28] max=1000 | 10 |
| 琴音楼 | `qinYinLou` | **meili 魅力** + `caiyi` 才艺 | — / cd_items[30] max=1000 | 8 |

⚠ 琴音楼原版写的是 `studyEvent("meili", …)`，但实际结算 `setUserInfoByMax("caiyi", …
   n[a.num])` —— 加的是**才艺**，`meili` 只用于挑「文才型近臣」。本版按结算字段实现。

`palaceAttrAdd(role, attr, val)`：出游随从（`chuyouData.attr`）可额外加成属性，
本版若无随从则记 0。
"""

import random

ROOT_ATTR_CAP = {"tili": 100, "wenxue": 1000, "wuli": 1000, "caiyi": 1000, "meili": 1000}

# num 抽取池：8 条对白的 num 依次为 0/3/1/2/1/2/1/2（ArrayRandom 等概率）
_NUM_POOL = (0, 3, 1, 2, 1, 2, 1, 2)
_GAIN = (2, 4, 6, 8)

# 宫殿 → (属性字段, 中文名, 体力基数, 对白表)
HALLS = {
    "cangshuge": {"attr": "wenxue", "name": "文学", "tili_base": 8, "hall": "藏书阁",
                  "lines": {0: "无法专心读书，感觉没有收获。",
                            1: "翻到一本好书，感觉突飞猛进。",
                            2: "欣赏名人诗词，感觉有所领悟。",
                            3: "专心撰写诗文，感觉触类旁通。"}},
    "xiwu": {"attr": "wuli", "name": "武力", "tili_base": 10, "hall": "习武场",
             "lines": {0: "练习顿感疲惫，感觉收获很少。",
                       1: "打伤了武教头，感觉突飞猛进。",
                       2: "练习基本练习，感觉有所领悟。",
                       3: "进行对打切磋，感觉触类旁通。"}},
    "qinyin": {"attr": "caiyi", "name": "才艺", "tili_base": 8, "hall": "琴音楼",
               "lines": {0: "心里静不下来，感觉没有收获。",
                         1: "完全停不下来，感觉突飞猛进。",
                         2: "欣赏经典琴曲，感觉有所领悟。",
                         3: "练习经典琴曲，感觉触类旁通。"}},
}


def _num(v, d=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return d
    return v


def roll(hall_id, rng=None):
    """按原版抽一次结果：返回 (num, gain, tili_cost, line)。"""
    h = HALLS.get(hall_id)
    if not h:
        raise KeyError(f"未知宫殿 {hall_id}")
    rng = rng or random
    num = rng.choice(_NUM_POOL)
    gain = _GAIN[num]
    cost = -(h["tili_base"]) + num          # 与原文 `s=-8+t.num` / `s=-10+t.num` 一致
    return num, gain, cost, h["lines"][num]


def can_study(deep, hall_id=None):
    """Whether the chosen hall can still grant progress without draining empty turns."""
    uim = (deep or {}).get("UserInfoManager") or {}
    if _num(uim.get("tili")) <= 0:
        return False
    if hall_id is not None:
        h = HALLS.get(hall_id)
        if not h:
            return False
        return _num(uim.get(h["attr"])) < ROOT_ATTR_CAP.get(h["attr"], 1000)
    # 无宫殿参数时只判断三项学习属性；体力本身不能使已满属性重新可学。
    return any(_num(uim.get(k)) < ROOT_ATTR_CAP.get(k, 1000)
               for k in ("caiyi", "wenxue", "wuli"))


def tili(deep):
    return _num(((deep or {}).get("UserInfoManager") or {}).get("tili"))


def _effective_gain(have, gain, cost):
    """体力不够时按比例折算，至少一点。预览与正式用功共用。"""
    if have < -cost:
        return max(1, int(gain * have / -cost)), -have
    return gain, cost


def study(deep, hall_id, rng=None):
    """执行一次学习。

    返回 {ok, hall, attr, gain, cost, tili, line} 或 {ok:False, reason}。
    ⚠ 体力不足（< 消耗量）时原版仍会执行并把体力压到 0；本版按「体力须够」拦一道，
       避免出现负体力（原版 `setUserInfoByMax` 下界为 0）。
    """
    h = HALLS.get(hall_id)
    if not h:
        return {"ok": False, "reason": f"未知宫殿 {hall_id}"}
    uim = deep.setdefault("UserInfoManager", {})
    if not can_study(deep, hall_id):
        return {"ok": False, "reason": "文学/武力/才艺/体力俱已至上限，无可再学"}

    num, gain, cost, line = roll(hall_id, rng)

    # 体力不足：按剩余体力折算成效（原版无此分支，此处只为不产生负值）
    have = _num(uim.get("tili"))
    if have <= 0:
        return {"ok": False, "reason": "体力已尽，须先歇息（养心殿休息/睡一天）"}
    gain, cost = _effective_gain(have, gain, cost)

    attr = h["attr"]
    cap = ROOT_ATTR_CAP.get(attr, 1000)
    before = _num(uim.get(attr))
    uim[attr] = min(cap, before + gain)
    real_gain = uim[attr] - before

    uim["tili"] = max(0, have + cost)
    # 原版结束都会 timelapse → setTime("")，即时辰推进一步。
    # ⚠ 这里**不推钟**：`palace_study` 已登记在 actions.TIME_COST，
    #   由 actions._charge_time 统一推一次。两处都推会走两步（实测 2≠1）。
    #   本函数可单独调用（tests 直接用），故只回业务结果，时钟交给动作层。

    return {"ok": True, "hall": h["hall"], "attr": attr, "attrName": h["name"],
            "gain": real_gain, "roll": gain, "cost": cost,
            "tili": uim["tili"], "line": line, "capped": uim[attr] >= cap}


def halls_state(deep):
    """给界面：三座宫殿当前可学与否 + 玩家四维。"""
    import actions
    import timesys
    uim = (deep or {}).get("UserInfoManager") or {}
    energy = tili(deep)
    clock = actions.approval_clock(deep)
    timing = clock["timing"]
    out = []
    for hid, h in HALLS.items():
        attr = h["attr"]
        cur = _num(uim.get(attr))
        cap = ROOT_ATTR_CAP.get(attr, 1000)
        outcomes = [_effective_gain(energy, gain, roll - h["tili_base"])
                    for roll, gain in enumerate(_GAIN)] if can_study(deep, hid) else []
        gains = [min(cap - cur, gain) for gain, _ in outcomes]
        costs = [-cost for _, cost in outcomes]
        out.append({
            "id": hid, "hall": h["hall"], "attr": attr, "attrName": h["name"],
            "value": cur, "cap": cap,
            "tiliBase": h["tili_base"],
            "enough": bool(outcomes), "gain": [min(gains), max(gains)] if gains else [],
            "cost": [min(costs), max(costs)] if costs else [],
            "risk": bool(costs and max(costs) >= energy),
            "reason": "体力已尽，须先恢复" if energy <= 0 else "属性已满" if cur >= cap else "",
            "time": timing[timing["actions"]["palace_study"]],
        })
    rests = []
    for action in ("xiuxi", "youyuan", "shuiyitian"):
        intent = {"action": action}
        trial = {"UserInfoManager": dict(uim)}
        ok, info = actions._validate_rest(intent, trial)
        if ok:
            actions._apply_rest(intent, trial, info)
        after = trial["UserInfoManager"]
        changes = {label: after[key] - uim[key] for key, label in
                   (("tili", "体力"), ("kuaile", "快乐"), ("jiankang", "健康"))
                   if after.get(key) != uim.get(key)}
        rests.append({"id": action, "changes": changes, "reason": "" if ok else info,
                      "time": timing[timing["actions"][action]]})
    return {"tili": energy, "tiliCap": clock["体力上限"], "phase": clock["时辰"],
            "health": uim.get("jiankang"), "joy": uim.get("kuaile"), "rests": rests,
            "faint": {"tili": timesys.FAINT_TILI, "health": timesys.FAINT_JIANKANG,
                      "life": timesys.FAINT_SHouMING}, "halls": out}
