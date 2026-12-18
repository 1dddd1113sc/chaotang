# -*- coding: utf-8 -*-
"""cityevent.py —— 城中/郊野人物事件（原版 EventLockMap.jingCheng_RoleMap）

原版语义（从 mirror/game/main_*.min.js 的 EventLockMap 提取，非臆测）：

    jingCheng_RoleMap[场景] = [ {id, time, isTouch, iconId, ...}, ... ]

- 外层下标 = `LU_REN_SCENE` 场景枚举（0..10，见 SCENES）
- `id`     = `cd_npcRole.npc[<id>]` 的 **NPC 类型 id**（不是事件 id）
- `time`   = 该 NPC 在同场景里的时段（0 日 / 1 夜）
- `isTouch`= 是否已点过（0 未点 / 1 已点）
- `iconId` = 立绘编号（原版 LuRenManager.getIconId 按场景给）
- 只有 NPC 类型 27/28 才带 `roleId`/`name`/`hideName`/`reason`：
  原版 createLuRenData 里
  `(27===t||28===t) && (r.name=a.name, r.hideName=1,
                        r.reason=ArrayRandom(cd_bangPai.cfg[a.bangPaiId].reasons))`

原版还有两处约束，一并复刻：
- `clearEndNpc`：id ∈ [32..36] 的 NPC 是"一次性"，全档只出一次（记 `_onceNpcId`）
- `exclude`：某 NPC 的 `excludeId` 含他人时，二者不同屏

本模块只做**读取与触发记账**，不造随机、不写存档——那是 monthly.py 的职责。
取不到的字段一律如实返回"未知"，不编。
"""
from __future__ import annotations

import json
import os

CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

# 场景/地点名。
#
# ⚠️ 两个口径并存，别混：
#  - 原版 `LU_REN_SCENE` 枚举只有 0..10；
#  - 但存档 `jingCheng_RoleMap` 的外层下标实际用到 0..23 和 50..59，
#    与 `cd_npcRole.npc[*].type` 精确对应（格 11 的 NPC 全 type=11，格 50-59 全 type=[50..59]）。
# 故本表以 **NPC 定义里的 type 分组**为准命名（有据），
# 枚举能对上的沿用枚举名，对不上的按该格 NPC 的实际内容命名，不硬套。
SCENES = {
    0: "闲逛",
    1: "一品楼",
    2: "郊外",
    3: "怡红院",
    4: "后宫",
    5: "云湖渡",
    6: "百草园",
    7: "大雅谈",
    8: "狩猎场",
    9: "衙门",
    10: "西市",
    # 以下为 11 以上：原版枚举未覆盖，按 NPC type 分组内容命名
    11: "青楼",           # 胭脂娘子、夫人、先生
    12: "市井",           # 大师傅、小姐、老头、婆婆、赌徒
    13: "医馆",           # 青囊圣手
    14: "饮食摊",         # 食材商贩、烧烤摊主、糖人婆婆
    15: "外域客",         # 胡商、瀛洲少女、欧洲旅客、花教喇嘛
    16: "秘客",           # 仅 1 个 ???（unknown）
    18: "宫中闲逛",       # 闲逛宫女
    19: "武馆",           # 庄师父、林师父、武林人士
    20: "御花园",         # 望日葵相关
    21: "后宫魅影",       # 几个宫女、御花园魅影、织心
    22: "茶坊",           # 茶娘子
    23: "拍卖行",         # 拍卖师
}
# 50..59：怡红院各房（NPC type 50-59 全为同一批人：舞女/阁楼姑娘/神秘商人/算命先生…）
for _i in range(50, 60):
    SCENES[_i] = "怡红院·房%d" % (_i - 49)

# 原版 clearEndNpc 的一次性 NPC id 段
ONCE_IDS = (32, 33, 34, 35, 36)

# 带人物姓名/事由的 NPC 类型（原版 createLuRenData 里硬编码 27/28）
NAMED_NPC_IDS = (27, 28)

_TABLES = {}


def _load(name):
    if name in _TABLES:
        return _TABLES[name]
    try:
        with open(os.path.join(CODE_ROOT, "tables", name), encoding="utf-8") as f:
            raw = json.load(f)
        data = {int(k): v for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        data = {}
    _TABLES[name] = data
    return data


def npc_table():
    """cd_npcRole.npc：NPC 类型 id → 定义（含 name 列表、duihuaIds、special…）。"""
    return _load("cd_npcRole__npc.json")


def bangpai_cfg():
    """cd_bangPai.cfg：帮派 id → {name, reasons, title, ...}。"""
    return _load("cd_bangPai__cfg.json")


def _npc_name(spec):
    """NPC 定义里的 name 是列表（同一 NPC 可能有多个叫法），取第一个非空。"""
    names = spec.get("name")
    if isinstance(names, list):
        for n in names:
            if isinstance(n, str) and n.strip():
                return n.strip()
    elif isinstance(names, str) and names.strip():
        return names.strip()
    return ""


def _i(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def scene_name(idx):
    return SCENES.get(idx, "")


def events_of(deep):
    """把 jingCheng_RoleMap 摊平成事件列表（保持存档顺序）。

    每条: {场景, 场景名, id, 名称, 时段, 已触发, iconId, roleId, 事由, 一次性, 说明}
    查不到 NPC 定义的，名称留空并在「说明」里注明，不猜。
    """
    elm = (deep or {}).get("EventLockMap") or {}
    rows = elm.get("jingCheng_RoleMap") or []
    npcs = npc_table()
    bps = bangpai_cfg()
    out = []
    for si, group in enumerate(rows):
        if not isinstance(group, list):
            continue
        for e in group:
            if not isinstance(e, dict):
                continue
            nid = _i(e.get("id"))
            spec = npcs.get(nid) or {}
            name = _npc_name(spec)
            note = "" if spec else "NPC 定义表中查无此 id"
            # 27/28：原版会给真实姓名，并把帮派事由随机塞进 reason
            role_id = e.get("roleId")
            if role_id is not None:
                name = str(e.get("name") or name)
            reason = e.get("reason") or ""
            if not reason and nid in NAMED_NPC_IDS and isinstance(role_id, int):
                # 存档没记 reason 时，按原版口径从帮派原因表里取（只报候选，不假装已知）
                pass
            out.append({
                "场景": si,
                "场景名": scene_name(si),
                "id": nid,
                "名称": name,
                "时段": _i(e.get("time")),
                "已触发": bool(_i(e.get("isTouch"))),
                "iconId": e.get("iconId"),
                "roleId": role_id,
                "事由": reason,
                "一次性": nid in ONCE_IDS,
                "说明": note,
            })
    return out


def summary(deep):
    """给 Agent/前端用的一屏摘要：按场景分组 + 触发统计。"""
    evs = events_of(deep)
    by_scene = {}
    for e in evs:
        by_scene.setdefault(e["场景"], []).append(e)
    groups = []
    for si in sorted(by_scene):
        g = by_scene[si]
        groups.append({
            "场景": si,
            "场景名": scene_name(si),
            "人数": len(g),
            "已触发": sum(1 for x in g if x["已触发"]),
            "人物": [x["名称"] or f"未知({x['id']})" for x in g],
        })
    return {
        "总数": len(evs),
        "已触发": sum(1 for x in evs if x["已触发"]),
        "场景数": len(groups),
        "分组": groups,
    }


def reasons_for(npc_id, role_id, deep):
    """某个 27/28 型 NPC 可能的事由（帮派原因表）。取不到返回空列表。"""
    if _i(npc_id) not in NAMED_NPC_IDS:
        return []
    bps = bangpai_cfg()
    for r in (((deep or {}).get("roleManagr") or {}).get("dataMap")) or []:
        if isinstance(r, dict) and r.get("id") == role_id:
            bp = bps.get(_i(r.get("bangPaiId"))) or {}
            rs = bp.get("reasons")
            if isinstance(rs, list):
                return [str(x) for x in rs if x]
            return []
    return []


# ============================================================
# 写回：触发记账（供 monthly / 交互调用）
# ============================================================

def mark_touched(deep, scene, npc_id):
    """把某场景下某 NPC 标为已触发。返回命中的条数（原地改 deep）。

    对齐原版 setTouchJingChenNpc：按 (场景, id) 落 isTouch，
    并清掉 hideName（点过之后就显名了）。
    """
    rows = ((deep or {}).get("EventLockMap") or {}).get("jingCheng_RoleMap") or []
    if not (isinstance(rows, list) and 0 <= scene < len(rows)):
        return 0
    n = 0
    for e in rows[scene] or []:
        if isinstance(e, dict) and _i(e.get("id")) == _i(npc_id):
            e["isTouch"] = 1
            if "hideName" in e:
                e["hideName"] = 0
            n += 1
    return n


def clear_scene(deep, scene):
    """清空某场景的 NPC（原版 cleanJingCheng_RoleMap 会整表清空后重建）。"""
    rows = ((deep or {}).get("EventLockMap") or {}).get("jingCheng_RoleMap")
    if isinstance(rows, list) and 0 <= scene < len(rows):
        rows[scene] = []
        return True
    return False


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import sys

    sys.path.insert(0, CODE_ROOT)
    import make_brief

    print("=" * 70)
    print("cityevent.py 自检（离线，读真实存档）")
    print("=" * 70)

    deep, meta = make_brief.deep_state()
    evs = events_of(deep)
    s = summary(deep)
    print(f"\n存档：{meta} ｜ 事件 {s['总数']} 条 ｜ 已触发 {s['已触发']} ｜ 场景 {s['场景数']} 个")
    print("\n按场景:")
    for g in s["分组"]:
        print("  %-2d %-6s %2d 人（已触发 %d）: %s"
              % (g["场景"], g["场景名"] or "?", g["人数"], g["已触发"],
                 "、".join(g["人物"][:6])))

    unknown = [e for e in evs if e["说明"]]
    print(f"\nNPC 表查无的条目: {len(unknown)}")
    named = [e for e in evs if e["roleId"] is not None]
    print(f"带真实人物的条目: {len(named)}")
    for e in named:
        print("  [格%d %s] %s id=%s roleId=%s 事由=%s"
              % (e["场景"], e["场景名"], e["名称"], e["id"], e["roleId"], e["事由"]))

    # 触发记账干跑（在副本上，不污染存档）
    import copy
    d2 = copy.deepcopy(deep)
    if evs:
        e0 = evs[0]
        n = mark_touched(d2, e0["场景"], e0["id"])
        after = summary(d2)["已触发"]
        print(f"\nmark_touched 干跑: 命中 {n} 条, 已触发 {s['已触发']} → {after} "
              f"({'OK' if after == s['已触发'] + n else '异常'})")
