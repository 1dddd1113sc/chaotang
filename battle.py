# -*- coding: utf-8 -*-
"""battle.py —— 出征战斗结算（原版 `JuntuanFightManager` 的离线等价）

口径来源：`docs/orig_deep/94-出征战斗结算.md`（逐条抄自 bundle，
每条公式都附了原文片段）。本模块只落**能确证**的部分；文档 §10 列出的
13 项未确证内容，这里一律**不猜**——凡涉及它们的地方都在返回值里标 `未确证`。

已确证的公式（编号对应 94 号文档）
----------------------------------
§2  `getJundui2HP(bz, jundui, isMy)` = `floor(jundui * xueliang * qiwang * (isMy ? 1 : enemyHPRatio))`
    `enemyHPRatio` = `eval(hp_ratio, [nandu])`，`hp_ratio` 缺省 `40/(n+10)`
§2  `getHP2Jundui(bz, hp, isMy)`  = `floor(hp / xueliang / qiwang / (isMy ? 1 : enemyHPRatio))`
§3  `getBingzhongAtk(u)`   = `u.atk   * (1 + buff ATK_ADD)`
§3  `getBingzhongDefine(u)`= `u.define* (1 + buff DEFINE_ADD)`
§3  `getJuntuanAttrs(u,k)` = `u[k] * (1 + ATTR_PERCENT) + ATTR_ADD`
§4.1 `getJunduiAtk(a,d)`   = `atk(a) * i/(i+define(d)) * a.jundui * (1 + hurtAdd + officerATK)`
§4.2 `getSkillHurt`        = `0.01 * skill.gongshi1 * (1 + SKILL_HURT_ADD)`（无技能则 1）
§4.3 `getJunduiHurt(a,d,skill)`:
        WALL → 0
        `base = getJunduiAtk(a,d)`
        `r = IGNORE_SKILL ? 1 : getSkillHurt(...)`
        `o = base*r*(1+0.001*attrs(a,"wuli"))*a.shiqi*0.01`
        `o *= 1 + TOTAL_HURT_ADD + HURTED_ADD + (countryHurtRate-1)`
        `floor(o)`
§5.2 回合上限：`fightHuiHeMax` 硬编码 **6**，循环判 `a > 6` ⇒ **实打 7 回合**（0..6）
§6.7 `getFightResult`: 敌方无存活→1(胜)；否则我方有存活→0(续)；否则→2(负)
§5.5 城墙只挨打不输出 (`getJunduiHurt` 首行 / `findTargets` 返回空)

用法
----
    import battle
    r = battle.simulate(attacker, defender, nandu=3, seed=1)
    r["result"]   # 1=胜 0=未分胜负(超时) 2=负
    r["rounds"]   # 逐回合记录
    r["未确证"]    # 本次结算里用到但无代码依据的项（空 = 全部可确证）

单位 dict 形状（与 `setFightObj` 一致，缺省值已按原版填好）：
    {"id", "isMy", "type"("JUNTUAN"|"CITY"|"WALL"), "bingzhong", "jundui",
     "max_jundui", "hp", "max_hp", "sudu", "atk", "define", "shiqi",
     "wuli", "juntuan": {...}}
"""
import json
import math
import os
import random

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
TABLES = os.path.join(ROOT, "tables")

FIGHT_HUIHE_MAX = 6          # ← 硬编码 getter，见 94 号文档 §5.2
UNIT_JUNTUAN = "JUNTUAN"
UNIT_CITY = "CITY"
UNIT_WALL = "WALL"

RESULT_CONTINUE, RESULT_WIN, RESULT_LOSE = 0, 1, 2

_CFG = None


def _tbl(name):
    p = os.path.join(TABLES, name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def war_constant():
    """`cd_warConstant.cfg`：flag → 值（原版 `getFightConstant`）。"""
    t = _tbl("cd_warConstant__cfg.json")
    if isinstance(t, dict) and t and all(isinstance(v, dict) for v in t.values()):
        return {v.get("flag"): v.get("value") for v in t.values() if isinstance(v, dict)}
    return t if isinstance(t, dict) else {}


def soldiers():
    global _CFG
    if _CFG is None:
        _CFG = _tbl("cd_soldiers__cfg.json")
    return _CFG


def _fc(flag, default=0):
    v = war_constant().get(flag)
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def enemy_hp_ratio(nandu):
    """`enemyHPRatio` = `eval(cr.formatString(getFightConstant("hp_ratio"), [nandu]))`。

    `hp_ratio` 的值是形如 `"40/({0}+10)"` 的**模板字符串**，原版直接 eval。
    离线版不 eval 任意字符串：只支持「数字/运算符/变量占位」这种单一表达式，
    用受限求值（见 `_safe_eval`），遇到不认识的形式就退回内置默认 `40/(n+10)`。
    """
    tpl = None
    for v in (_tbl("cd_warConstant__cfg.json") or {}).values():
        if isinstance(v, dict) and v.get("flag") == "hp_ratio":
            tpl = v.get("value")
            break
    if not isinstance(tpl, str):
        return 40.0 / (nandu + 10.0)
    expr = tpl.replace("{0}", repr(float(nandu)))
    val = _safe_eval(expr)
    return val if val is not None else 40.0 / (nandu + 10.0)


def _safe_eval(expr):
    """只允许 数字 / + - * / ( ) / . 的表达式求值（替代原版的裸 eval）。"""
    ok = set("0123456789.+-*/() ")
    if not expr or any(c not in ok for c in expr):
        return None
    try:
        return float(eval(compile(expr, "<hp_ratio>", "eval"), {"__builtins__": {}}, {}))
    except Exception:
        return None


def bingzhong_hp(bingzhong_id):
    """`getBingzhongHp` = `xueliang * qiwang`。"""
    row = soldiers().get(str(bingzhong_id)) or {}
    return row.get("xueliang", 0) * _fc("qiwang", 4)


def jundui2hp(bingzhong_id, jundui, is_my, nandu):
    n = bingzhong_hp(bingzhong_id) * jundui
    return math.floor(n if is_my else n * enemy_hp_ratio(nandu))


def hp2jundui(bingzhong_id, hp, is_my, nandu):
    base = bingzhong_hp(bingzhong_id)
    if not base:
        return 0
    n = hp / base
    return math.floor(n if is_my else n / enemy_hp_ratio(nandu))


def bingzhong_atk(u, buff=0.0):
    return u.get("atk", 0) * (1 + buff)


def bingzhong_define(u, buff=0.0):
    return u.get("define", 0) * (1 + buff)


def juntuan_attrs(u, key, percent=0.0, add=0.0):
    return u.get(key, 0) * (1 + percent) + add


def jundui_atk(a, d, nandu, hurt_add=0.0, officer_atk=0.0):
    """§4.1 —— 注意 `i/(i+define)` 是**软上限**，减伤不会归零。"""
    i = float(nandu)
    n = bingzhong_define(d)
    base = bingzhong_atk(a) * i / (i + n) * a.get("jundui", 0)
    return base * (1 + hurt_add + officer_atk)


def skill_hurt(attacker, defender, skill=None, buff=0.0):
    """§4.2 —— 无技能返回 1（纯普攻）。"""
    if not skill or not skill.get("gongshi1"):
        return 1.0
    pct = 0.01 * float(skill.get("gongshi1"))
    return pct * (1 + buff)


def jundui_hurt(a, d, nandu, skill=None, *, ignore_skill=False,
                hurt_add=0.0, officer_atk=0.0, skill_buff=0.0,
                total_hurt_add=0.0, hurted_add=0.0, country_rate=1.0):
    """§4.3 —— 唯一伤害结算入口。"""
    if a.get("type") == UNIT_WALL:
        return 0
    base = jundui_atk(a, d, nandu, hurt_add, officer_atk)
    r = 1.0 if ignore_skill else skill_hurt(a, d, skill, skill_buff)
    o = base * r * (1 + 0.001 * juntuan_attrs(a, "wuli")) * a.get("shiqi", 0) * 0.01
    o *= 1 + total_hurt_add + hurted_add + (country_rate - 1)
    return math.floor(o)


def fight_result(units):
    """§6.7 —— 敌方全灭→1；否则我方还有活的→0；否则→2。"""
    enemy_alive = any(u.get("hp", 0) > 0 and not u.get("isMy") for u in units)
    if not enemy_alive:
        return RESULT_WIN
    if any(u.get("hp", 0) > 0 and u.get("isMy") for u in units):
        return RESULT_CONTINUE
    return RESULT_LOSE


def _living(units, is_my):
    return [u for u in units if u.get("isMy") is is_my and u.get("hp", 0) > 0
            and u.get("type") == UNIT_JUNTUAN]


def formation_target_order(attacker, units):
    """J04 多阵战例规则，供策划验算。正式出征仍合并主阵，simulate 保持原有选敌方式。

    row 0 为前排，1 为后排，lane 从左向右编号。每次行动前按存活状态重新取序。
    """
    lane = attacker.get("lane", 0)
    foes = _living(units, not attacker["isMy"])
    ordered = sorted(foes, key=lambda u: (u.get("row", 0), abs(u.get("lane", 0) - lane),
                                          u.get("lane", 0), u["id"]))
    return [u["id"] for u in ordered]


def simulate(attacker_units, defender_units, nandu=3, seed=0, log=None, *, round_limit=None):
    """打一遍完整战斗。

    `attacker_units` / `defender_units` 是同等形状的 dict 列表（同上）。
    返回 {"result", "rounds", "units", "未确证"}。
    """
    rng = random.Random(seed)
    units = [dict(u) for u in list(attacker_units) + list(defender_units)]
    for u in units:
        u.setdefault("hp", 0)
        u.setdefault("max_hp", u.get("hp", 0))
        u.setdefault("jundui", 0)
        u.setdefault("max_jundui", u.get("jundui", 0))
        u.setdefault("shiqi", 100)
        u.setdefault("type", UNIT_JUNTUAN)
    rounds = []
    result = RESULT_CONTINUE
    unproven = set()

    a = 0
    while True:
        if a >= (FIGHT_HUIHE_MAX + 1 if round_limit is None else round_limit):          # ← 原版就是 `>`,所以实打 7 回合
            break
        # 每回合按速度降序行动（§3.4 sortJunTuan）
        order = sorted(units, key=lambda u: -u.get("sudu", 0))
        acts = []
        for u in order:
            if u.get("hp", 0) <= 0:
                continue                     # 0 血单位仍在场，只是不再行动
            if u.get("type") == UNIT_WALL:
                continue                     # 城墙不输出（§5.5）
            foes = _living(units, not u.get("isMy"))
            if not foes:
                break
            # 目标选择：原版 findTargets 有站位/阵型逻辑（§10 未确证），
            # 这里退化为「随机存活敌方单位」，并如实记账。
            unproven.add("目标选择（findTargets 站位/阵型未确证，退化为随机）")
            tgt = rng.choice(foes)
            dmg = jundui_hurt(u, tgt, nandu)
            before = tgt["hp"]
            tgt["hp"] = max(0, min(tgt["max_hp"], before - dmg))
            acts.append({"攻": u.get("id"), "受": tgt.get("id"),
                         "伤害": dmg, "血": [before, tgt["hp"]]})
        rounds.append({"huihe": a, "行为": acts})
        result = fight_result(units)
        if result:
            break
        a += 1
    return {"result": result, "rounds": rounds, "units": units,
            "未确证": sorted(unproven), "回合数": len(rounds)}


def units_from_juntuan(juntuan, is_my, nandu, role_getter=None):
    """按 `setFightObj` 把军团/城池转成作战单位（§5.4）。

    `juntuan` 是存档里的 juntuan 对象：`generals` 每项含
    `bingzhong`/`jundui`/`roleId`；`bingzhongs` 是兵种→数量。

    ⚠ 存档里 `cityMap` 字段带下划线前缀（`_bingzhongs`/`_zhifu`…），
    而原版代码读不带前缀的名字——这里两种都接受。
    """
    out = []
    base_id = 0 if is_my else 3
    gens = juntuan.get("generals") or []
    for idx, g in enumerate(gens):
        bz = g.get("bingzhong")
        jd = g.get("jundui", 0)
        row = soldiers().get(str(bz)) or {}
        role = role_getter(g.get("roleId")) if role_getter else None
        wuli = (role or {}).get("wuli", 0)
        out.append({
            "id": base_id + idx, "isMy": is_my, "type": UNIT_JUNTUAN,
            "bingzhong": bz, "jundui": jd, "max_jundui": jd,
            "hp": jundui2hp(bz, jd, is_my, nandu),
            "max_hp": jundui2hp(bz, jd, is_my, nandu),
            "sudu": row.get("sudu", 0),
            "atk": row.get("gongji", 0),
            "define": row.get("fanyu", 0),
            "shiqi": juntuan.get("shiqi", 100),
            "wuli": wuli,
        })
    return out


def settlement_units(juntuan, is_my, nandu):
    """战后回写：HP → 兵数（§5 → getHP2Jundui）。不改动传入对象。"""
    out = []
    for u in juntuan:
        out.append({"id": u.get("id"), "bingzhong": u.get("bingzhong"),
                    "兵数": hp2jundui(u.get("bingzhong"), u.get("hp", 0),
                                      u.get("isMy"), nandu),
                    "最大兵数": u.get("max_jundui")})
    return out


def six_gates(juntuan, city=None):
    """`JunTuanManager.isAllowWar` 的六道闸（§8）。

    返回 `[{"闸": 名称, "通过": bool, "说明": ...}]`。
    口径：主将 / 将领≥2 / 三军将领已分配 / 战阵兵额 / 可用兵力 / 士气>5。
    """
    gens = juntuan.get("generals") or []
    assigned = [g for g in gens if g.get("roleId")]
    total = 0
    for g in gens:
        total += g.get("jundui", 0)
    shiqi = juntuan.get("shiqi", 100)
    return [
        {"闸": "有主将", "通过": bool(juntuan.get("jiangling") or gens)},
        {"闸": "将领≥2", "通过": len(gens) >= 2},
        {"闸": "将领均已分配", "通过": bool(gens) and len(assigned) == len(gens)},
        {"闸": "战阵兵额", "通过": bool(juntuan.get("zhanzhen_id") is not None
                                    or juntuan.get("zhanzhen"))},
        {"闸": "有可用兵力", "通过": total > 0},
        {"闸": "士气>5", "通过": shiqi > 5},
    ]
