# -*- coding: utf-8 -*-
"""war.py —— 出征 / 攻城真写档（D 项）

原版实证（`game_raw/main.min.js`）：

### ① 开战六闸 `JunTuanManager.isAllowWar(e, t)`
    t.jiangling 未配主将            → 「暂未配置主将」
    t.roles.length < 2              → 「当前已无可用将军」
    !isAllocGenerals(e)             → 「请配置三军将领」
    任一战阵 armyNum == 0           → 「战阵内未配置足够士兵，请拨给兵力」
    isSoldierEnough(e, t) == 0      → 「可用兵力不足」
    shiqi <= 5                      → 「士气不足，无法开战」

### ② 攻城判定 `getCityFightResult(city)` —— **纯权重随机，无战斗引擎**
    t = 总兵 wuli, a = 总兵 zhili
    n = 1 + QZ(city.jundui, 3e5, 1e5) + QZ(a, 80, 10) + QZ(t, 80, 10)      // 惨败
    i = 2 + QZ1(city.jundui, 3e5, 1e5) + QZ1(a, 60, 10) + QZ1(t, 60, 10)   // 普通
    r = 4 + QZ1(a, 30, 10) + QZ1(t, 30, 10)                                // 简单
    按 [n, i, r] 权重抽一个结果

    QZ(e,t,a)  = floor(clamp(e - t, 0, ∞) / a)   // 越高权重越大
    QZ1(e,t,a) = floor(clamp(t - e, 0, ∞) / a)   // 越低权重越大

### ③ 战后结算（`otherCityFight` 派系分支，逐条照抄）
    惨败：我军 ×0.6，守军 ×0.6，守方总兵 gongxun +10，**城池不换手**
    普通：我军 ×0.7，守军 ×0.7，守方失城（guishu 变），守将押送京都
    简单：我军 ×0.8，守军 ×0.8，守方失城，守将押送京都
    全部：折损 = ceil((1-系数) × 守军)，甩奏折战报

`CityManager` 侧另有 `updateCityJunxin` / `updateCityJingJi`（非专业模式）。

⚠ 原版**有完整回合制战斗引擎**（`JuntuanFightManager`：速度序、技能、兵种、buff、
  HP、30 回合上限）。本模块**不复刻引擎**，只实现 ②③ 这两段「攻城结果判定 + 落档」，
  也就是原版老模式的 `getCityFightResult` 路径——这是原版确实存在的一条简化判定，
  不是本版臆造的近似。
"""

import math
import random

ATTR_WULI = "wuli"
ATTR_ZHILI = "zhili"

# 战后兵力保留系数（原版 Math.ceil(系数 * jundui)）
KEEP = {"惨败": 0.6, "普通": 0.7, "简单": 0.8}
DIED = {"惨败": 0.4, "普通": 0.3, "简单": 0.2}


def _num(v, d=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return d
    return v


def get_rang_value(v, lo, hi):
    """`MathUtils.getRangValue(e,t,a)` = clamp(e, t, a)。"""
    return lo if v < lo else (hi if v > hi else v)


def qz(v, threshold, step):
    """`getQuanZhongNum`：floor(clamp(v - threshold, 0, ∞) / step)。"""
    return math.floor(get_rang_value(v - threshold, 0, float("inf")) / step)


def qz1(v, threshold, step):
    """`getQuanZhongNum1`：floor(clamp(threshold - v, 0, ∞) / step)。"""
    return math.floor(get_rang_value(threshold - v, 0, float("inf")) / step)


def fight_weights(city, zongbing=None):
    """原版 `getCityFightResult` 的三档权重 → (惨败, 普通, 简单)。"""
    t = _num((zongbing or {}).get(ATTR_WULI))
    a = _num((zongbing or {}).get(ATTR_ZHILI))
    j = _num(city.get("jundui"))
    n = 1 + qz(j, 3e5, 1e5) + qz(a, 80, 10) + qz(t, 80, 10)
    i = 2 + qz1(j, 3e5, 1e5) + qz1(a, 60, 10) + qz1(t, 60, 10)
    r = 4 + qz1(a, 30, 10) + qz1(t, 30, 10)
    return n, i, r


def roll_outcome(city, zongbing=None, rng=None):
    """按权重抽结果：返回 '惨败' / '普通' / '简单'，附权重明细。"""
    n, i, r = fight_weights(city, zongbing)
    total = n + i + r
    rng = rng or random
    pick = rng.randrange(total)
    if pick < n:
        out = "惨败"
    elif pick < n + i:
        out = "普通"
    else:
        out = "简单"
    return out, {"惨败": n, "普通": i, "简单": r, "总权重": total}


def zongbing_of(deep, city):
    """该城总兵（原版 `city.zongbing`）。

    ⚠ 实测两处坑：
      1. 字段名是 **`_zongbing`**（带下划线），不是 `zongbing`；知府同理 `_zhifu`。
         同类坑还有民心 `_minxin`。
      2. 值是**内嵌的角色对象**（含 name/wuli/zhili/…），不是角色 id。
    两种形态都兼容；取不到则 None（原版按 0 属性计权，即最弱守将）。
    """
    zb = city.get("_zongbing")
    if zb is None:
        zb = city.get("zongbing")
    if isinstance(zb, dict):
        return zb if zb.get("name") or zb.get("id") is not None else None
    if isinstance(zb, bool) or not isinstance(zb, int):
        return None
    for r in ((deep or {}).get("roleManagr") or {}).get("dataMap") or []:
        if isinstance(r, dict) and r.get("id") == zb:
            return r
    return None


def find_city(deep, cid):
    cm = (deep or {}).get("cityMap")
    if isinstance(cm, list):
        return next((c for c in cm if isinstance(c, dict) and c.get("id") == cid), None)
    if isinstance(cm, dict):
        for k in ("dataMap", "cityList", "list"):
            v = cm.get(k)
            if isinstance(v, list):
                return next((c for c in v if isinstance(c, dict) and c.get("id") == cid), None)
    return None


def record_campaign(deep, intent, army, city, result):
    """御批事务中记战前、战后实数。时间取出发时刻，月结失败随动作一同回滚。"""
    import mapview
    import timesys
    order, receipt = intent["_order"], intent["结算"]
    uim = deep.get("UserInfoManager") or {}
    before, stationed = int(order["troops"] or 0), int(order["garrison"] or 0)
    receipt.setdefault("我军", f"{before:,} → {army['jundui']:,}")
    receipt.setdefault("守军", f"{stationed:,} → {city['jundui']:,}")
    # 兼容仅有最近战报的旧读者。历史只留核对兵额所需的事实，不嵌套月报或御案。
    deep["campaignReport"] = dict(receipt)
    history = deep.get("campaignHistory")
    if not isinstance(history, list):
        history = deep["campaignHistory"] = []
    history.append({
        "行动": intent["action"], "结果": result, "交锋": receipt.get("交锋"),
        "回合": uim.get("huihe", 0), "时辰": timesys.phase(uim),
        "军团号": army["id"], "军团": order["army"], "城号": city["id"], "城池": city.get("name"),
        "我军": [before, army["jundui"]], "驻军": [stationed, city["jundui"]],
        "归属": [order["country"], city.get("guishu")], "备注": receipt.get("备注"),
        "可战": mapview.army_brief(army)["可战"], "上限": army.get("maxjundui"),
    })


def settle(deep, army, city, outcome, my_country=1):
    """按原版战后结算落档。返回结算明细；就地修改 `army` / `city`。

    惨败：双方 ×0.6，城不换手，守将 gongxun +10
    普通：双方 ×0.7，城归我方
    简单：双方 ×0.8，城归我方
    """
    k = KEEP[outcome]
    my_before = _num(army.get("jundui"))
    en_before = _num(city.get("jundui"))
    army["jundui"] = math.ceil(k * my_before)
    city["jundui"] = math.ceil(k * en_before)
    died = math.ceil(DIED[outcome] * en_before)

    captured = outcome in ("普通", "简单")
    old_guishu = city.get("guishu")
    if captured:
        city["guishu"] = my_country
    return {
        "结果": outcome,
        "我军": {"前": my_before, "后": army["jundui"]},
        "守军": {"前": en_before, "后": city["jundui"], "折损": died},
        "城池": city.get("name"),
        "归属": f"{old_guishu} → {city.get('guishu') if captured else old_guishu}",
        "易手": captured,
    }


def forecast(deep, city, zongbing=None):
    """给界面的胜算预估（不改档）。"""
    zb = zongbing if zongbing is not None else zongbing_of(deep, city)
    n, i, r = fight_weights(city, zb)
    total = n + i + r
    return {
        "城池": city.get("name"),
        "守军": _num(city.get("jundui")),
        "总兵": (zb or {}).get("name"),
        "总兵武力": _num((zb or {}).get(ATTR_WULI)),
        "总兵智力": _num((zb or {}).get(ATTR_ZHILI)),
        "权重": {"惨败": n, "普通": i, "简单": r},
        "概率": {"惨败": round(100.0 * n / total, 1),
                "普通": round(100.0 * i / total, 1),
                "简单": round(100.0 * r / total, 1)},
        "攻克率": round(100.0 * (i + r) / total, 1),
    }
