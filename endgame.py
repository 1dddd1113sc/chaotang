# -*- coding: utf-8 -*-
"""endgame.py —— 结局 / 评分系统（B 项）

原版实证（`game_raw/main.min.js`，两套评分并存，均已照抄）：

① `newEndScore()` —— **现行评级**（分文化/经济/军事三块，按难度乘系数）
     newEndScore = floor( (getWenHuaScore + getEconomicsScore + getArmyScore) * 难度系数 )
     难度系数 = [.2, .8, 1, 1.2, 1.5, 1.8][userInfo.nandu]
     ↑ 所谓「评分×1.2」即难度下标 3（高级状元），**不是历史模式加成**

② `endScore()` —— 旧版简单求和（仍用于部分 UI）
     e = 1 + 45*朝臣数 + 45*后宫数 + 2*珍宝数 + 丹药种类数 + round(money/1e5)
           + (智力+武力+魅力+道德) + 3*(age-15) + 20*本国领地数
     e *= 1 + chengFaModelPingFenAdd      // 惩罚模式 0.01*30 = +0.3
     return floor(max(e, 1))

③ `getNewEmper(score)` —— 按分数查 `cd_score__lv` 定 level，再在 `cd_huangdi` 里
     同 level 且 `tiaojianId` 全满足者中随机取一位当「结局称号」。

数据表：
  tables/cd_score__cfg.json     28 条分项（type 1 文化 / 2 经济 / 3 军事），含 chushu 除数与 value
  tables/cd_score__lv.json      5 档评级（level 1..5，min/max 区间）
  tables/cd_huangdi.json        35 位皇帝结局称号，各带 level + tiaojianId
  tables/cd_tiaojian__tiaojian.json  22 条条件（22 种 type）
  tables/cd_juqing__difficulty.json  6 档难度（下标即 nandu）
  tables/cd_juqing__cfg.json    chengFaModelPingFenAdd=30
"""

import json
import math
import os

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))

_C = {}


def _rows(name):
    if name not in _C:
        p = os.path.join(ROOT, "tables", name + ".json")
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            _C[name] = d
        except Exception:
            _C[name] = {}
    return _C[name]


def _num(v, d=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
        return d
    return v


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def final_state(uim):
    """只有已落档的明确标记才封局。旧档未记载的死因不按当前属性倒推。"""
    state = uim.get("__state")
    if state in ("TUI_WEI", "DIE"):
        return state
    if _num(uim.get("emperorDead")) == 1:
        return "DIE"
    return None


def monthly_cause(uim):
    """按月末判定顺序只报第一项，缺失或非法寿元跳过。"""
    age = _num(uim.get("age"))
    if age > 61:
        return "TUI_WEI", f"高龄退位（{age} 岁，超过 61 岁）"
    life = _num(uim.get("shouming"), None)
    correction = _num(uim.get("chengFaModelShouMingAdd"))
    if life is not None and life + correction <= 0:
        return "DIE", f"寿元已尽（寿元 {life}，修正 {correction:+}）"
    if _num(uim.get("zhongdu")) > 0:
        return "DIE", "中毒"
    if _num(uim.get("zhengbian")) == 1:
        return "DIE", "政变"
    return None, None


def ending_status(deep):
    uim = (deep or {}).get("UserInfoManager") or {}
    state = final_state(uim)
    reason = uim.get("__ending_reason") if state else None
    legacy = bool(state and not reason)
    if legacy:
        reason = "退位" if state == "TUI_WEI" else "驾崩（旧档未载死因）"
    return {"正式": bool(state), "状态": state, "主因": reason, "旧档": legacy,
            "寿元已载": _num(uim.get("shouming"), None) is not None,
            "试算主因": None if state else monthly_cause(uim)[1]}


def reset_ended_template(uim):
    """只处理已结束的模板，保留正常年龄及有效寿元。"""
    if not final_state(uim):
        return
    if _num(uim.get("age")) > 61:
        start = _num(uim.get("startAge"))
        uim["age"] = start if 0 < start <= 61 else 15
    life = _num(uim.get("shouming"), None)
    if life is not None and life + _num(uim.get("chengFaModelShouMingAdd")) <= 0:
        uim.pop("shouming")
    for key in ("__state", "__ending_reason", "emperorDead"):
        uim.pop(key, None)
    if _num(uim.get("zhongdu")) > 0:
        uim["zhongdu"] = 0
    if _num(uim.get("zhengbian")) == 1:
        uim["zhengbian"] = 0


# ══════════════════════════════════════════════════════════════
# 基础取数
# ══════════════════════════════════════════════════════════════

def roles(deep):
    return ((deep or {}).get("roleManagr") or {}).get("dataMap") or []


def cities(deep):
    """城池列表。实测存档 `cityMap` 形态不一：可能是 list，也可能是 {dataMap: [...]}。"""
    cm = (deep or {}).get("cityMap")
    if isinstance(cm, list):
        return [c for c in cm if isinstance(c, dict)]
    if isinstance(cm, dict):
        for key in ("dataMap", "cityList", "list"):
            v = cm.get(key)
            if isinstance(v, list):
                return [c for c in v if isinstance(c, dict)]
            if isinstance(v, dict):
                return [x for x in v.values() if isinstance(x, dict)]
    return []


def nandu(deep):
    """原版 `userInfo.nandu`：难度下标 0-5。存档无此字段时按 2（中级进士，系数 1.0）。"""
    n = _num(((deep or {}).get("UserInfoManager") or {}).get("nandu"), 2)
    return int(_clamp(n, 0, 5))


DIFFICULTY_RATE = (0.2, 0.8, 1.0, 1.2, 1.5, 1.8)   # newEndScore 实证系数表


def difficulty_rate(deep):
    return DIFFICULTY_RATE[nandu(deep)]


def difficulty_name(deep):
    d = _rows("cd_juqing__difficulty")
    row = d.get(str(nandu(deep))) or {}
    return row.get("content") or f"难度{nandu(deep)}"


def chengfa_add(deep):
    """原版 `chengFaModelPingFenAdd = isSLChengFaModel ? 0.01*30 : 0`。"""
    uim = (deep or {}).get("UserInfoManager") or {}
    if not uim.get("isSLChengFaModel"):
        return 0.0
    cfg = _rows("cd_juqing__cfg")
    val = 0
    for v in cfg.values():
        if isinstance(v, dict) and v.get("flag") == "chengFaModelPingFenAdd":
            try:
                val = float(v.get("value") or 0)
            except Exception:
                val = 0.0
            break
    return 0.01 * val


# ══════════════════════════════════════════════════════════════
# ① getScoreByType —— 按表直接除算的分项（type 1/2/3）
# ══════════════════════════════════════════════════════════════

def score_by_type(deep, t, lines=None):
    """原版 `getScoreByType(type)`：

        cd_score.cfg.filter(r => r.type === type).map(r =>
            userInfo[r.name] !== undefined ? userInfo[r.name] / r.chushu * r.value : 0)

    ⚠ `chushu` 为 0 时原版会得 Infinity/NaN，本版跳过该条（表里只有 id 0/1 这类
      「次数上限」条目，其 name 为空，实际不会命中 userInfo）。
    """
    uim = (deep or {}).get("UserInfoManager") or {}
    total = 0.0
    for r in _rows("cd_score__cfg").values():
        if not isinstance(r, dict) or r.get("type") != t:
            continue
        name = r.get("name")
        if not name:
            continue
        chushu = _num(r.get("chushu"))
        if not chushu:
            continue
        label = r.get("desc", name).strip().split("，")[0].removeprefix("玩家").removesuffix("属性")
        total += _contribution(lines, label, _num(uim.get(name), None), chushu, _num(r.get("value")))
    return total


def _contribution(lines, name, value, divisor, factor):
    points = (value or 0) / divisor * factor
    if lines is not None:
        lines.append({"项目": name, "数值": value, "除数": divisor, "权重": factor, "得分": points})
    return points


def _score_value(sid):
    r = _rows("cd_score__cfg").get(str(sid)) or {}
    return _num(r.get("value"), 1)


# ══════════════════════════════════════════════════════════════
# ② 三块分数
# ══════════════════════════════════════════════════════════════

# 存档字段别名（实测得出，勿凭字段名猜）：
#   · 民心实际键是 `_minxin`（`minxin` 不存在；`minxin_max` 存在但恒 0）
#   · `nongye`/`shangye` 是 [当前, 上限] 二元组，取 [0]
_CITY_ALIAS = {"minxin": "_minxin"}


def _city_val(c, field):
    """取城池某属性的数值；二元组取首项。"""
    key = _CITY_ALIAS.get(field, field)
    v = c.get(key)
    if isinstance(v, list) and v:
        v = v[0]
    return _num(v, None)


def _avg_city(deep, field):
    vals = [_city_val(c, field) for c in cities(deep)]
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else 0.0


# ROLE_STATE 实证（main.min.js）：NULL=-1 NORMAL=0 DIE=1 ILL_DIE=2 YOUNG_DIE=3
# EARLY_DIE=4 WAI_FENG=5 … LENG_GONG=9 ON_PRISON=10 ON_DIE_PRISON=11 …
# `getSpecialRole` 前置过滤为 `state !== ROLE_STATE.DIE`（=1），此处把 1-4 四种
# 死亡态一并排除（原版只写了 DIE，另三态在其它路径里已不在 dataMap，保守取并集）。
ROLE_STATE_DEAD = (1, 2, 3, 4)


def _is_mingren(r):
    """是否名人。

    原版判据 `"名人" === e.mingren[0]`（带 `mingren` 数组的角色）。
    ⚠ 实测存档形态不同：`mingren` 要么是 **None**（非名人，333/414 条），
      要么是 `{"id":…, "from":…}` 的名人库引用对象（state_decoder 压过的引用）。
      故此处按「有引用即名人」判定，兼容原版的字符串数组形态。
    """
    m = r.get("mingren")
    if isinstance(m, list):
        return len(m) > 0
    if isinstance(m, dict):
        return bool(m)
    return False


def _special_counts(deep):
    """白/蓝/红名人数（原版 `getSpecialRole`，实证三分类）：

        BLUE   = 名人（mingren 有引用）
        RED    = jinChen == 1
        WHILTE = 非名人 && jinChen == 0
    前置过滤：`shouming > 0 && state !== DIE`（在世）。

    文化分里白名还要再过一道门槛：六维（武力/智力/道德/统御/政治/野心）均值
    ≥ `cd_score__cfg[2].value`（=60）才计 `value(3)=10` 分。蓝/红名无此门槛。
    """
    threshold = _score_value(2)          # 白名门槛（表值 60）
    white = blue = red = 0
    for r in roles(deep):
        if not isinstance(r, dict) or not r.get("name"):
            continue
        if _num(r.get("shouming"), 1) <= 0:
            continue
        if _num(r.get("state"), 0) in ROLE_STATE_DEAD:
            continue
        is_jin = _num(r.get("jinChen")) == 1
        if _is_mingren(r):
            blue += 1
        elif is_jin:
            red += 1
        else:
            vals = [_num(r.get(k)) for k in
                    ("wuli", "zhili", "daode", "tongshuai", "zhengzhi", "yexin")
                    if isinstance(r.get(k), (int, float))]
            if vals and sum(vals) / len(vals) >= threshold:
                white += 1
    return white, blue, red


def wen_hua_score(deep, detail=None):
    """`getWenHuaScore()`：文学 + 科举次数 + 白/蓝/红名人数 + 建筑珍宝(文化)。"""
    lines = [] if detail is not None else None
    base = s = score_by_type(deep, 1, lines)

    kejv_max = _score_value(0)                     # 744（62*12）
    kejv_num = _num(((deep or {}).get("EventLockMap") or {}).get("keJvNum"), None)
    kejv = min(kejv_max, kejv_num) if kejv_num is not None else None
    s += _contribution(lines, f"科举（至多 {kejv_max} 次）", kejv, 1, _score_value(1))

    white, blue, red = _special_counts(deep)
    for name, count, sid in (("白名", white, 3), ("蓝名", blue, 4), ("红名", red, 5)):
        s += _contribution(lines, name, count if roles(deep) else None, 1, _score_value(sid))
    s += _contribution(lines, "建筑珍宝（离线计件）", _score_jianzhu_zhenbao(deep, 1), 1, 1)
    if detail is not None:
        detail["文化"] = {"贡献": lines, "六维": round(base, 2),
                        "科举次数": kejv or 0, "白名": white, "蓝名": blue, "红名": red,
                        "建筑珍宝": round(_score_jianzhu_zhenbao(deep, 1), 2),
                        "小计": round(s, 2)}
    return s


def economy_score(deep, detail=None):
    """`getEconomicsScore()`：经济分项 + 平均治安 + 平均民心 + 人口/10万。"""
    lines = [] if detail is not None else None
    base = s = score_by_type(deep, 2, lines)
    zhian = _avg_city(deep, "zhian")
    minxin = _avg_city(deep, "minxin")
    renkou = sum(_num(c.get("renkou")) for c in cities(deep) if isinstance(c, dict))
    for name, field, value, sid in (("平均治安", "zhian", zhian, 8), ("平均民心", "minxin", minxin, 9),
                                     ("总人口", "renkou", renkou, 10)):
        known = any(_city_val(c, field) is not None for c in cities(deep))
        s += _contribution(lines, name, value if known else None, 100000 if sid == 10 else 1, _score_value(sid))
    s += _contribution(lines, "建筑珍宝（离线计件）", _score_jianzhu_zhenbao(deep, 2), 1, 1)
    if detail is not None:
        detail["经济"] = {"贡献": lines, "国库分项": round(base, 2),
                        "平均治安": round(zhian, 2), "平均民心": round(minxin, 2),
                        "人口": int(renkou), "建筑珍宝": round(_score_jianzhu_zhenbao(deep, 2), 2),
                        "小计": round(s, 2)}
    return s


def army_score(deep, detail=None):
    """`getArmyScore()`：军事分项 + 本国领地块数×100 + 建筑珍宝(军事)。"""
    lines = [] if detail is not None else None
    base = s = score_by_type(deep, 3, lines)
    lingdi = own_lingdi_count(deep)
    s += _contribution(lines, "本国城池", lingdi if cities(deep) else None, 1, _score_value(21))
    s += _contribution(lines, "建筑珍宝（离线计件）", _score_jianzhu_zhenbao(deep, 3), 1, 1)
    if detail is not None:
        detail["军事"] = {"贡献": lines, "军备分项": round(base, 2),
                        "本国城池": lingdi, "建筑珍宝": round(_score_jianzhu_zhenbao(deep, 3), 2),
                        "小计": round(s, 2)}
    return s


def own_lingdi_count(deep):
    """本国领地数（原版 `getCountryLingDiById(1).length`；1 = 玩家势力）。"""
    return sum(1 for c in cities(deep)
               if isinstance(c, dict) and _num(c.get("guishu"), 0) == 1)


def _score_jianzhu_zhenbao(deep, t):
    """`getScoreFromJianZhuAndZhenBao(t)`：建筑 + 珍宝的结局分。

    离线存档无 `jianZhuMoudle.getEndScore` / `zhenBaoBag.getEndScore` 的等价结构，
    按存档里已有的建筑表/珍宝表求和（无则 0），不臆造权重。
    """
    total = 0.0
    for key, per in (("jianZhu", 1), ("zhenBao", 1)):
        bag = (deep or {}).get(key)
        if isinstance(bag, list):
            total += len(bag) * per
        elif isinstance(bag, dict):
            v = bag.get("dataMap") or bag.get("list") or []
            if isinstance(v, list):
                total += len(v) * per
    return total


# ══════════════════════════════════════════════════════════════
# ③ 两套总分
# ══════════════════════════════════════════════════════════════

def new_end_score(deep, detail=None):
    """原版 `newEndScore()`：三块和 × 难度系数，floor。"""
    w = wen_hua_score(deep, detail)
    e = economy_score(deep, detail)
    a = army_score(deep, detail)
    rate = difficulty_rate(deep)
    raw = w + e + a
    if detail is not None:
        detail["难度"] = {"档位": nandu(deep), "名": difficulty_name(deep), "系数": rate,
                        "三项和": round(raw, 2), "原始合计": raw}
    return int(raw * rate) if rate else int(raw)


def old_end_score(deep, detail=None):
    """原版 `endScore()`：旧版简单求和 + 惩罚模式修正，floor(max(e,1))。"""
    uim = (deep or {}).get("UserInfoManager") or {}
    officer = sum(1 for r in roles(deep) if isinstance(r, dict) and r.get("type") == 1)
    harem = sum(1 for r in roles(deep)
                if isinstance(r, dict) and r.get("type") in (2, 3, 4, 14))
    zhenbao = 2 * len(((deep or {}).get("zhenBao") or []))
    danyao = len(((deep or {}).get("danYaoMap") or []))
    money = math_round(_num(uim.get("money")) / 1e5)
    six = sum(_num(uim.get(k)) for k in ("zhili", "wuli", "meili", "daode"))
    age = 3 * (_num(uim.get("age")) - 15)
    lingdi = 20 * own_lingdi_count(deep)
    e = 1 + 45 * officer + 45 * harem + zhenbao + danyao + money + six + age + lingdi
    add = chengfa_add(deep)
    e *= 1 + add
    out = int(max(e, 1))
    if detail is not None:
        detail["旧版求和"] = {"朝臣": officer, "后宫": harem, "珍宝": zhenbao // 2,
                            "丹药种类": danyao, "国库项": money, "四维": six,
                            "年龄项": age, "领地项": lingdi,
                            "惩罚修正": add, "总分": out}
    return out


def math_round(v):
    """JS `Math.round`（.5 向上），与 Python 的银行家舍入不同。"""
    import math
    return int(math.floor(v + 0.5))


# ══════════════════════════════════════════════════════════════
# ④ 评级 + 结局称号
# ══════════════════════════════════════════════════════════════

def score_level(score):
    """`cd_score__lv`：按 min/max 区间取 level；越界取最近档。"""
    rows = [v for v in _rows("cd_score__lv").values() if isinstance(v, dict)]
    if not rows:
        return 0
    for r in rows:
        if _num(r.get("min")) <= score <= _num(r.get("max")):
            return int(_num(r.get("level")))
    # 超出表范围：取最大档
    return int(_num(max(rows, key=lambda r: _num(r.get("max"))).get("level")))


def _condition_detail(deep, cid):
    """缺资料的条件保持未知，不能把计分用的零值当作达成证据。"""
    row = _rows("cd_tiaojian__tiaojian").get(str(cid)) or {}
    typ, val = row.get("type"), row.get("value")
    uim = (deep or {}).get("UserInfoManager") or {}
    label = (row.get("desc") or f"条件 {cid}").strip()
    if typ in (3, 19, 10):
        label += str(val)
    got, actual = None, None
    if typ == 1:
        officers = [r for r in roles(deep) if isinstance(r, dict) and r.get("type") == 1]
        if officers and all(_num(r.get(k), None) is not None for r in officers for k in ("zhili", "wuli")):
            a, b = (sum(r[k] for r in officers) / len(officers) for k in ("zhili", "wuli"))
            got, actual = a > b, f"智慧 {a:g}，武力 {b:g}"
    elif typ in (2, 3, 13, 19):
        cs = cities(deep)
        fields = ("nongye", "shangye") if typ == 2 else ("guishu" if typ == 13 else row.get("name"),)
        if cs and all(_city_val(c, field) is not None for c in cs for field in fields):
            if typ == 2:
                a, b = (_avg_city(deep, f) for f in fields)
                got, actual = a >= b, f"农业 {a:g}，商业 {b:g}"
            elif typ == 13:
                own = own_lingdi_count(deep)
                got, actual = own == len(cs), f"本国 {own}/{len(cs)} 城"
            else:
                actual = _avg_city(deep, fields[0])
                got = actual >= val if typ == 3 else actual <= val
    elif typ == 12:
        actual = _num(uim.get("age"), None)
        if actual is not None:
            got = actual >= val
    elif typ == 14:
        for now, start in (("year", "startYear"), ("age", "startAge")):
            current, initial = (_num(uim.get(key), None) for key in (now, start))
            if current is not None and initial is not None and current >= initial:
                actual = current - initial
                got = actual < val
                break
    elif typ == 21 and cities(deep) and roles(deep):
        import economy
        rb = {r.get("id"): r for r in roles(deep) if isinstance(r, dict)}
        income, cost = economy.shou_ru(deep, uim, rb), economy.zhi_chu(deep, uim, rb)
        got, actual = cost > income, f"支出 {cost}，收入 {income}"
    return {"条件": label, "可判定": got is not None, "达成": got, "当前": actual}


def _tiaojian_ok(deep, cid):
    return _condition_detail(deep, cid)["达成"]


def emperor_ending(deep, score):
    """`getNewEmper(score)`：按 level 取同档 `cd_huangdi`，条件全满足者里取第一位。

    原版是 `ArrayRandom`（随机一位）；离线取**第一位满足者**以保证可复现，
    并在返回值里列出同档全部候选，界面可自行轮换。
    """
    lv = score_level(score)
    rows = [v for v in _rows("cd_huangdi").values()
            if isinstance(v, dict) and _num(v.get("level")) == lv]
    ok, unmet, checks = [], [], []
    for r in rows:
        conditions = [_condition_detail(deep, cid) for cid in (r.get("tiaojianId") or [])]
        checks.append({"id": r.get("id"), "name": r.get("name"), "条件": conditions})
        bad = [item for item in conditions if item["达成"] is not True]
        if bad:
            unmet.append({"id": r.get("id"), "name": r.get("name"), "未满足": bad})
        else:
            ok.append(r)
    pick = ok[0] if ok else None
    return {"level": lv,
            "checks": checks,
            "pick": ({"id": pick.get("id"), "name": pick.get("name"),
                      "introduction": pick.get("introduction")} if pick else None),
            "matched": [r.get("name") for r in ok],
            "unmet": unmet}


# ══════════════════════════════════════════════════════════════
# ⑤ 汇总
# ══════════════════════════════════════════════════════════════

def summary(deep):
    """给界面/API 一份完整结局评分报告。"""
    detail = {}
    new = new_end_score(deep, detail)
    old = old_end_score(deep, detail)
    end = emperor_ending(deep, new)
    return {
        "终局": ending_status(deep),
        "分数": new,
        "旧版分数": old,
        "评级": end["level"],
        "难度": {"档位": nandu(deep), "名": difficulty_name(deep),
                 "系数": difficulty_rate(deep)},
        "结局称号": end["pick"],
        "同档可选": end["matched"],
        "称号依据": end["checks"],
        "未满足条件": end["unmet"],
        "分项": detail,
    }
