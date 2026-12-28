# -*- coding: utf-8 -*-
"""economy.py —— 原版月度收支（税收 / 支出 / 季度结算）

口径逐条对齐原版 `SalaryManager`（考据见 docs/orig_deep/13-经济内政.md §2）：

    getEarnings(city)      单城收入
    getCityEarnings(city)  单城再打折（7/8/9 月全税，其余 0.66）
    chanZhi(1) / shouRu()  全国收入
    zhiChu()               支出五项
    shengYu()              盈余 = 收 - 支
    getMonthTotalMoney()   季度结算（countAveEarn → 名臣加成 → 元祖税 → 卡牌）

关键口径（最容易被漏的几处）：
  · 单城收入带 **(5 + g)** 时间项：g = 2 - huihe/120，回合 0 时 ×7、回合 240 后 ×5
  · 结算闸门是 **huihe**（全局回合），不是 month
  · `countAveEarn`：不足 3 个月取**最后一个月**，满 3 个月取**平均**
  · 灾害事件 `event_table.event==1` 原文字面是 **+120%**（不做"修正"，原样搬）

重建版此前**完全没有**这块：`_apply_tax` 只写 shuilv，税收永不进 money。
"""
import math


def _num(v, default=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _lv(c, k):
    """cityMap 里 nongye/shangye/kuangye 是 [ 值, ... ] 数组。"""
    v = c.get(k)
    if isinstance(v, list) and v:
        return _num(v[0])
    return _num(v)


# 城市类型系数表（下标 = city.type - 1）：农业×, 商业×, 矿业×
_TYPE_COEF = {
    1: (2.5, 1.0, 0.5),      # 农业
    2: (1.0, 2.5, 0.5),      # 商业
    3: (1.0, 0.5, 0.5),      # 荒凉
    4: (1.5, 2.0, 0.5),      # 海港
    5: (0.5, 0.5, 2.0),      # 矿业
}

# 税率档 → 实际百分比（cd_country__shuilv；shuilv 存的是档位 0-4）
_TAX_PCT = {0: 5, 1: 10, 2: 15, 3: 20, 4: 25}


def tax_pct(uim):
    """税率百分比：shuilv 是档位 0-4。存档里有时直接是 15 这种百分数，两种都认。"""
    s = uim.get("shuilv")
    if not isinstance(s, (int, float)) or isinstance(s, bool):
        return 15
    s = int(s)
    if s in _TAX_PCT:
        return _TAX_PCT[s]
    return s if 0 < s <= 100 else 15


def tax_level(uim):
    """旧档可直接存百分数，非标准税率只用于对照，不强行归入五档。"""
    pct = tax_pct(uim)
    return next((level for level, rate in _TAX_PCT.items() if rate == pct), None)


def _city_shou_ru_rate(city, kind=None):
    """原版 getCityShouRuRate：城市收入总率（卡牌/建筑加成），离线档无卡牌层 → 0。"""
    return 0.0


def _hold(deep):
    """本国属地城池。

    ⚠ 口径统一：`guishu == 1` 才是本国属地（审查 A 的 S4 指出两套口径打架）。
    本档 `guishu` 实测取值 [1,2,5..16]，没有 None —— 之前 `in (1,None)` 是错的兜底。
    """
    return [c for c in (deep.get("cityMap") or [])
            if isinstance(c, dict) and c.get("guishu") == 1]


def get_earnings(city, uim, roles_by_id):
    """单城收入。逐行对照原版 getEarnings。"""
    if not isinstance(city, dict):
        return 0
    a_nong = round(_lv(city, "nongye") / 1000 * 100) / 100
    n_shang = round(_lv(city, "shangye") / 1000 * 100) / 100
    i_kuang = round(_lv(city, "kuangye") / 1000 * 100) / 100
    r = _num(city.get("renkou")) + _num(city.get("zhuangding"))     # 人丁
    # 知府道德：`city["zhifu"]` 全档为 None；`city["_zhifu"]` 是**整个角色 dict**（已展开）。
    # 拿 dict 去 roles_by_id 查永远查不到 → daode 恒 0 → 收入系数恒 0.2（原版 0.2~1.2）。
    daode = 0
    zf = city.get("_zhifu")
    if isinstance(zf, dict):
        daode = _num(zf.get("daode"))
    elif zf is not None and zf in roles_by_id:
        daode = _num(roles_by_id[zf].get("daode"))
    o = 0.2 + 0.01 * daode                                          # 知府道德 0.2~1.2
    u = 0.01 * tax_pct(uim)                                         # 税率系数 0.05~0.25
    huihe = _num(uim.get("huihe"))
    g = 2 - 2 / 240 * huihe
    if g < 0:
        g = 0
    ct = _num(city.get("type"), 1)
    coef = _TYPE_COEF.get(ct) or _TYPE_COEF[1]
    h = 1 + _city_shou_ru_rate(city)
    l = a_nong * coef[0] * (1 + _city_shou_ru_rate(city, "nongye"))
    p = n_shang * coef[1] * (1 + _city_shou_ru_rate(city, "shangye"))
    d = i_kuang * coef[2] * (1 + _city_shou_ru_rate(city, "kuangye"))
    s = r * h * (l + p + d)
    return int(round(s * o * u * (5 + g)))


def get_city_earnings(city, uim, roles_by_id):
    """单城税收再打折：7/8/9 月全税，其余月 ×0.66。"""
    x = get_earnings(city, uim, roles_by_id)
    ev = city.get("event_table")
    if isinstance(ev, dict):
        a = (x + math.ceil(1.2 * x)) if ev.get("event") == 1 else 0
    else:
        a = x
    month = _num(uim.get("month"))
    i = 1 if month in (7, 8, 9) else 0.66
    return a * i


def chan_zhi(deep, uim, roles_by_id):
    """全国收入 = Σ 本国城池 getCityEarnings。"""
    total = 0.0
    for c in _hold(deep):
        total += get_city_earnings(c, uim, roles_by_id)
    return total


def shou_ru(deep, uim, roles_by_id):
    return math.floor(chan_zhi(deep, uim, roles_by_id))


# 原版 CommonSetting.junTuanCost（bundle：`e.junTuanCost=1.5`）——军团**单兵**耗费。
# 此前读 `uim["juntuan_kaizhi_val"]`（存档恒 0）→ 军团支出恒 0，少算 6.7 万。
JUNTUAN_COST_PER_SOLDIER = 1.5

# ROLE_TYPE（原版枚举，已核实）：臣子=1 太医=5 内廷=9 妃子=2 皇后=4 美人=10 太后=11 皇子=3 公主=7
RT_CHEN = 1
RT_FEI = 2
RT_HUANGZI = 3
RT_QUEEN = 4
RT_TAIYI = 5
RT_GONGZHU = 7
RT_NEITING = 9
RT_MEIREN = 10
RT_TAIHOU = 11
# 后宫费用入参（原版 getHouGongNormalCost 的表）：太后/皇子/皇孙/曾孙/皇后/妃子/公主/王爷
HOUGONG_TYPES = (RT_TAIHOU, RT_HUANGZI, 50, 120, RT_QUEEN, RT_FEI, RT_GONGZHU, 195)


def _tables():
    """懒加载：官职表 / 俸档表 / 爵位表 / 位分表。"""
    if not _CACHE:
        import json
        import os
        root = os.path.join(os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__))), "tables")

        def _ld(name):
            try:
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    t = json.load(f)
                return {int(k): v for k, v in t.items() if isinstance(v, dict)}
            except Exception:
                return {}
        _CACHE["officer"] = _ld("cd_positions__officerGuanZhi.json")
        _CACHE["salary"] = _ld("cd_positions__salary.json")
        _CACHE["jvewei"] = _ld("cd_positions__jveWei.json")
        _CACHE["weifen"] = _ld("cd_positions__weiFen.json")
        _CACHE["shenfen"] = _ld("cd_positions__shenfen.json")
    return _CACHE


_CACHE = {}


def _tbl(kind):
    return _tables().get(kind) or {}


def salary_tier(deep, office):
    """调俸落在存档顶层的 14 号俸囊。兼容只在皇帝字段下存俸档的旧档。"""
    for owner in (deep, deep.get("UserInfoManager") or {}):
        bag = ((owner.get("storageData") or {}).get("saveData") or {}).get("14") or {}
        for row in bag.values():
            if isinstance(row, dict) and row.get("1") == office:
                level = row.get("3")
                return level if type(level) is int else 4
    return 4


def officer_salary(role, year, level):
    """各档只改变官职俸银，爵位俸单计，两项都按仕龄折算。"""
    pct = _num((_tbl("salary").get(level) or {}).get("percent"))
    base = _officer_gongzi(role.get("guanzhi")) * (100 + pct) / 100
    multiplier = math.floor(_num(role.get("shiling")) / 5) + 1 if year >= 5 else 1
    return (base + _jvewei_gongzi(role)) * multiplier


def salary_plans(deep):
    """按下次月结的年份汇总同一职号的所有领俸人，含跨年触发的仕龄加俸。"""
    uim = deep.get("UserInfoManager") or {}
    month = _num(uim.get("month")) + 1
    year = _num(uim.get("year")) + month // 12
    groups = {}
    for role in _roles_by_id(deep).values():
        if role.get("type") in (RT_CHEN, RT_TAIYI, RT_NEITING) and role.get("guanzhi"):
            groups.setdefault(role["guanzhi"], []).append(role)
    plans = {}
    for office, group in groups.items():
        tier = salary_tier(deep, office)
        amounts = [round(sum(officer_salary(r, year, lv) for r in group)) for lv in range(9)]
        plans[office] = {"current": tier, "amounts": amounts, "holders": len(group),
                         "next_year": year, "next_month": month % 12}
    return plans


def _officer_gongzi(office):
    """官职俸银：`cd_positions__officerGuanZhi[office].gongzi`。"""
    spec = _tbl("officer").get(office) or {}
    g = spec.get("gongzi")
    return g if isinstance(g, (int, float)) and not isinstance(g, bool) else 0


def _jvewei_gongzi(role):
    """爵位俸：`cd_positions__jveWei[jvewei].gongzi`。"""
    jv = role.get("jvewei")
    if not isinstance(jv, (int, float)) or isinstance(jv, bool):
        return 0
    spec = _tbl("jvewei").get(int(jv)) or {}
    g = spec.get("gongzi")
    return g if isinstance(g, (int, float)) and not isinstance(g, bool) else 0


def _gongzi_by_rank(role):
    """角色俸银：优先爵位表，其次位分表（原版 getRolesTotalGongZi 的口径）。

    ⚠ 存档角色侧**没有 `gongzi` 字段**（实测 0/414）—— 此前读 `role["gongzi"]`
      恒为 0，后宫支出整块少算。俸银一律查表。
    """
    g = _jvewei_gongzi(role)
    if g:
        return g
    wf = role.get("weifen")
    if isinstance(wf, (int, float)) and not isinstance(wf, bool):
        spec = _tbl("weifen").get(int(wf)) or {}
        g2 = spec.get("gongzi")
        if isinstance(g2, (int, float)) and not isinstance(g2, bool):
            return g2
    sf = role.get("shenfen")
    if isinstance(sf, (int, float)) and not isinstance(sf, bool):
        spec = _tbl("shenfen").get(int(sf)) or {}
        g3 = spec.get("gongzi")
        if isinstance(g3, (int, float)) and not isinstance(g3, bool):
            return g3
    return 0


def zhi_chu(deep, uim, roles_by_id):
    """支出五项（原版 `zhiChu`）：

        round( getUserJunduiCost + getCountryJunTuanCost + getGongjiangCost
               + getAllOfficerSalary + getAllHouGongCost ) * (1 + card_2430)

    逐项对齐（审查 B 的 P0-1d/e/f 修法）：
      · 军团：`Σ round(jundui × (1.5 + junfei_er_pay))` —— 单兵 1.5 两是常量，
        不是 `juntuan_kaizhi_val`（存档恒 0）。
      · 百官俸禄：**太医(5) + 内廷(9)** 与臣子(1) 都要算，且乘俸档
        `(1+0.01×salary.percent)`，再加爵位俸 `jveWei.gongzi`。
      · 后宫：按 `cd_positions__weiFen/__shenfen/__jveWei` 查表（角色侧无 gongzi 字段），
        类型集合取原版 `[太后, 皇子, 皇孙, 曾孙, 皇后, 妃子, 公主, 王爷]`。
    """
    # ① 在京士兵（userInfo.jundui 原版直接当银两加）
    e = _num(uim.get("jundui"))

    # ② 军团：单兵 1.5 + junfei_er_pay
    per = JUNTUAN_COST_PER_SOLDIER + _num(uim.get("junfei_er_pay"))
    for grp in (deep.get("userjunTuan") or []):
        if not isinstance(grp, dict):
            continue
        for item in (grp.get("junTuanMap") or []):
            d = (item or {}).get("data") if isinstance(item, dict) else None
            if isinstance(d, dict):
                e += int(round(_num(d.get("jundui")) * per))

    # ③ 工匠
    e += math.floor(2 * _num(uim.get("gongjiang")))

    # ④ 百官俸禄 = getAllOfficerSalary（太医+内廷） + getCurDaChenSalary（臣子）
    year = _num(uim.get("year"))
    for r in roles_by_id.values():
        t = r.get("type")
        if not isinstance(t, int):
            continue
        if t == RT_CHEN or t == RT_TAIYI or t == RT_NEITING:
            office = r.get("guanzhi")
            if not office:
                continue
            e += officer_salary(r, year, salary_tier(deep, office))

    # ⑤ 后宫 = getHouGongNormalCost（按类型集合 + 查表俸银）
    for r in roles_by_id.values():
        if r.get("type") in HOUGONG_TYPES:
            e += _gongzi_by_rank(r)

    return int(round(e))


def sheng_yu(deep, uim, roles_by_id):
    return shou_ru(deep, uim, roles_by_id) - zhi_chu(deep, uim, roles_by_id)


def count_ave_earn(month_moneys):
    """原版 countAveEarn：不足 3 月取最后一个月，满 3 月取平均。"""
    rows = [m for m in (month_moneys or []) if isinstance(m, list) and len(m) >= 2]
    t = len(rows)
    if t == 0:
        return 0
    if t < 3:
        return int(rows[t - 1][0] - rows[t - 1][1])
    return math.floor(sum(r[0] - r[1] for r in rows) / t)


def get_month_total_money(month_moneys, chen_skill_pct=0, yuanzu_bonus=0):
    """原版 getMonthTotalMoney：季度结算金额（离线档无卡牌层）。"""
    e = count_ave_earn(month_moneys)
    e = math.ceil(e * (1 + 0.01 * chen_skill_pct))
    e += yuanzu_bonus
    return e


def month_bill(uim, income, expense):
    """试算和落档共用同一份月账。只追加本月收支，不改传入的历史。"""
    previous = uim.get("monthMoneys")
    rows = previous[-11:] if isinstance(previous, list) else []
    rows.append([income, expense])
    due = _num(uim.get("salary_huihe")) + (_num(uim.get("dianzheng_huihe")) or 3)
    settled = _num(uim.get("huihe")) >= due
    return rows, settled, get_month_total_money(rows) if settled else 0


def record_spend(uim, before, after):
    """只记实际扣掉的金额。旧档从首次可核实的余额起算。"""
    ledger = ensure_ledger(uim, before)
    ledger["spent"] = _num(ledger.get("spent")) + before - after


def ensure_ledger(uim, opening):
    ledger = uim.get("treasuryLedger")
    if not isinstance(ledger, dict):
        ledger = uim["treasuryLedger"] = {"opening": opening, "spent": 0}
    else:
        ledger.setdefault("opening", opening)
        ledger.setdefault("spent", 0)
    return ledger


def treasury_statement(uim, *, rows=None, settled=False, amount=0):
    """本季期初与即时扣款独立于月账。收支以外的变动按净额单列。"""
    ledger = uim.get("treasuryLedger")
    ledger = ledger if isinstance(ledger, dict) else {}
    cash = _num(uim.get("money"))
    opening = _num(ledger.get("opening"), cash)
    spent = _num(ledger.get("spent"))
    received = _num(ledger.get("received"))
    if rows is None:
        rows = uim.get("monthMoneys")
    if not isinstance(rows, list):
        rows = []
    return {"opening": opening, "spent": spent, "received": received,
            "other": cash - opening + spent - received,
            "amount": amount, "closing": cash + amount, "settled": settled,
            "turn": _num(uim.get("huihe")), "year": _num(uim.get("year")),
            "month": _num(uim.get("month")),
            "rows": [row[:2] for row in rows if isinstance(row, list) and len(row) >= 2]}


def tax_comparison(deep, next_uim, tiers):
    """下次月结的五档对照，所有选项均沿用同一份人口、兵力、俸禄和往月账。"""
    roles = _roles_by_id(deep)
    expense = zhi_chu(deep, next_uim, roles)

    def option(uim, level):
        income = shou_ru(deep, uim, roles)
        _, settled, amount = month_bill(uim, income, expense)
        return {"level": level, "name": (tiers.get(level) or {}).get("name", "旧档"),
                "value": tax_pct(uim), "income": income, "expense": expense,
                "net": income - expense, "settled": settled, "amount": amount,
                "closing": _num(uim.get("money")) + amount}

    options = [option(dict(next_uim, shuilv=level), level) for level in _TAX_PCT]
    level = tax_level(next_uim)
    return {"year": _num(next_uim.get("year")), "month": next_uim["month"], "turn": next_uim["huihe"],
            "current": options[level] if level is not None else option(next_uim, None),
            "tiers": options}


def _roles_by_id(deep):
    out = {}
    for r in ((deep.get("roleManagr") or {}).get("dataMap") or []):
        if isinstance(r, dict) and r.get("id") is not None:
            out[r["id"]] = r
    return out


def monthly_node(deep):
    """月度节点快照：把「税期该报什么」算出来（供 alerts 播报 + UI 展示）。

    返回 {"shouRu", "zhiChu", "shengYu", "taxPct", "cityCount", "huihe", "month"}
    """
    uim = (deep or {}).get("UserInfoManager") or {}
    rb = _roles_by_id(deep or {})
    cities = _hold(deep or {})
    return {
        "shouRu": shou_ru(deep or {}, uim, rb),
        "zhiChu": zhi_chu(deep or {}, uim, rb),
        "shengYu": sheng_yu(deep or {}, uim, rb),
        "taxPct": tax_pct(uim),
        "cityCount": len(cities),
        "huihe": _num(uim.get("huihe")),
        "month": _num(uim.get("month")),
    }


if __name__ == "__main__":
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    os.environ.setdefault("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
    import make_brief
    deep, src = make_brief.deep_state()
    print("数据源:", src)
    node = monthly_node(deep)
    for k, v in node.items():
        print(f"  {k:10} = {v:,}" if isinstance(v, int) else f"  {k:10} = {v}")
