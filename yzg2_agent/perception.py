# -*- coding: utf-8 -*-
"""perception.py —— 感知系统（P1）

把 runtime._perceive() 里内联的视图切片独立成模块，并给动态角色（P5）
按职类加合适的视图。

三层视图
--------
  L1 摘要头（所有角色共享）
      皇帝概览（name/huangwei/money/year/season/month）
      + 在位重臣锚点（anchor.key_holders，默认 12 名）—— 防杜撰
  L2 职类视图（模板声明，仅动态角色）
      按职类从 deep state 切几把小键，白名单压缩（复用 agents.project）
      预算截断：总字符上限 VIEW_BUDGET，超出按优先级截断
  L3 推演算块（可选，briefs 用）
      agents.BLOCKS 里的只读推演（官职空缺/派系版图/…），runtime 默认不挂

设计原则（沿四篇顶会结论）
--------------------------
- head 是防杜撰底线，所有角色使用同一份存档头和游戏时序
- L2 只切**小键**（UserInfoManager 标量 / palaceData / nvguanData），
  不切 roleManagr/cityMap（巨键用 query_roster 工具查，不进 prompt）
- 预算硬截断：超出 VIEW_BUDGET 字符的键丢弃尾部，标 [截断]
"""
from __future__ import annotations

import json
import math
import os
import sys
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import agents                      # noqa: E402  视图压缩（project/_compact）


# ============================================================
# 预算
# ============================================================

VIEW_BUDGET_CHARS = 4000          # L2 总字符上限（≈ 2000 token）
KEY_TRUNCATE_MIN = 100            # 剩余空间不足此值则不塞（避免碎末）


# ============================================================
# 职类 → 视图键（只选小键）
# ============================================================

# 设计逻辑：
# - UserInfoManager（标量白名单）人人有 —— 让角色知道皇帝的大致状态
# - palaceData（801 字符）只给宫廷角色（内廷/后宫/太后）
# - nvguanData（69 字符）给后宫/内廷
# - shiLiMap（压缩后 ~2000 字符）只给他国角色（使节需知天下大势）
# - roleManagr/cityMap 一律不进 prompt（巨键，走 query_roster / get_fact 工具）

TEMPLATE_VIEWS: dict[str, list[str]] = {
    "courtier": ["UserInfoManager"],
    "eunuch":   ["UserInfoManager", "palaceData"],
    "medic":    ["UserInfoManager"],
    "consort":  ["UserInfoManager", "palaceData", "nvguanData"],
    "prince":   ["UserInfoManager"],
    "dowager":  ["UserInfoManager", "palaceData"],
    "guard":    ["UserInfoManager"],
    "menial":   ["UserInfoManager"],
    "jianghu":  ["UserInfoManager"],
    "foreign":  ["UserInfoManager", "shiLiMap"],
    "generic":  ["UserInfoManager"],
}


# ============================================================
# L1：摘要头（从 runtime._perceive 提取，输出不变）
# ============================================================

def head_view(deep: dict, anchor_n: int = 12) -> dict[str, Any]:
    """摘要头：皇帝概览、在职统计、在位重臣和当前游戏钟。"""
    uim = (deep or {}).get("UserInfoManager") or {}
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
    from core.role_state import is_present
    on_office = [r for r in dm if is_present(r) and r.get("guanzhi")]

    head: dict[str, Any] = {
        "皇帝": {k: uim.get(k) for k in
                 ("name", "huangwei", "money", "year", "season", "month")},
        "概览": {"角色总数": len(dm), "在职": len(on_office)},
    }
    # 在位重臣锚点（防杜撰）
    try:
        import anchor
        head["在位重臣"] = anchor.key_holders(deep, anchor_n)
        # 缺口①②（开关梳理）：朝局闸门 + 本朝记事限频 —— 原游戏 isBan/EventLockMap 的感知层
        try:
            cs = anchor.court_stability(deep)
            if cs.get("值") is not None:
                head["朝局"] = cs
        except Exception:
            pass
        try:
            cn = anchor.chronicle(deep)
            if cn:
                head["本朝记事"] = cn
        except Exception:
            pass
    except Exception:
        pass
    head["起居时序"] = clock_view(deep)
    return head


def clock_view(deep: dict) -> dict[str, Any]:
    """向角色提供完整的游戏时序，不按现实时间推断经过多久。"""
    from core.clock import GameClock
    import timesys

    clock = GameClock(deep)
    uim = (deep or {}).get("UserInfoManager") or {}
    return {
        "年": uim.get("year"), "月份": clock.month + 1,
        "时辰": clock.phase, "回合": clock.huihe,
        "本轮余步": clock.steps_left,
        "体力": uim.get("tili"), "体力上限": timesys.tili_max_of(uim, uim.get("juben")),
        "流逝规则": "查看与逐句交谈期间时序不自行流逝，召见结束或耗时事务结算后推进一时段，"
                    "四时段走完进入下一游戏月并结算天下事务。",
    }


_OBSERVED_EMPEROR = {"money": "国库", "huangwei": "皇威", "tili": "体力",
                     "jiankang": "健康", "kuaile": "快乐"}
_OBSERVED_PERSON = {"type": "职类", "guanzhi": "官职", "weifen": "位分",
                    "zhongcheng": "忠诚", "yexin": "野心", "qinmi": "亲密",
                    "chongai": "宠爱", "zhenxin": "真心", "jiankang": "健康"}


def observation(deep: dict, holder: dict | None = None) -> dict:
    """对话观察只存少量已知实值，随既有角色对话史按档位和朝代隔离。"""
    def values(row, keys):
        return {key: row[key] for key in keys
                if isinstance(row.get(key), (int, float))
                and not isinstance(row[key], bool) and math.isfinite(row[key])}

    uim = (deep or {}).get("UserInfoManager") or {}
    return {"姓名": (holder or {}).get("name"), "立绘": (holder or {}).get("icon"),
            "时序": values(uim, ("year", "month", "huihe", "time")),
            "皇帝": values(uim, _OBSERVED_EMPEROR),
            "本人": values(holder or {}, _OBSERVED_PERSON)}


def observed_changes(previous: dict | None, current: dict) -> dict:
    """比较相邻两次成功交谈时的存档，不把数值差解释成未经记录的事件。"""
    if not isinstance(previous, dict) or previous.get("姓名") != current.get("姓名"):
        return {}
    if "立绘" in previous and previous["立绘"] != current.get("立绘"):
        return {}
    changes = {}
    for group, labels in (("皇帝", _OBSERVED_EMPEROR), ("本人", _OBSERVED_PERSON)):
        before, after = previous.get(group), current.get(group)
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        rows = [{"项目": label, "前值": before[key], "现值": after[key]}
                for key, label in labels.items()
                if key in before and key in after and before[key] != after[key]]
        if rows:
            changes[group] = rows
    before, after = previous.get("时序"), current.get("时序")
    if isinstance(before, dict) and before and after and before != after:
        from core.clock import GameClock
        def display(clock):
            return {"年": clock.get("year"), "月份": clock.get("month", 0) + 1,
                    "回合": clock.get("huihe"), "时辰": GameClock(clock).phase}
        changes["时序"] = {"前次": display(before), "本次": display(after)}
    return changes


# ============================================================
# L2：职类视图切片（白名单压缩 + 预算截断）
# ============================================================

def slice_view(deep: dict,
               keys: list[str],
               budget: int = VIEW_BUDGET_CHARS) -> dict[str, Any]:
    """按 keys 切 deep state，复用 agents.project 压缩，预算截断。

    agents.project 已处理 roleManagr/cityMap/shiLiMap/UserInfoManager 的
    白名单压缩（ROLE_FIELDS/CITY_FIELDS/SHILI_FIELDS/UIM_FIELDS）。
    本函数在此基础上做总字符预算：超出则丢弃尾部键并标 [截断]。
    """
    raw = agents.project(deep, {"视图": keys})
    out: dict[str, Any] = {}
    used = 0
    for k in keys:
        if k not in raw:
            continue
        v = raw[k]
        s = json.dumps(v, ensure_ascii=False)
        remain = budget - used
        if remain < KEY_TRUNCATE_MIN:
            break
        if len(s) <= remain:
            out[k] = v
            used += len(s)
        else:
            # 截断：保留能放下的部分 JSON 文本（带截断标记）
            out[k] = s[:remain] + "…[截断]"
            used = budget
            break
    return out


# ============================================================
# 组装：perceive()
# ============================================================

def perceive(deep: dict,
             persona=None,
             spec: dict | None = None,
             view_keys: list[str] | None = None,
             budget: int = VIEW_BUDGET_CHARS) -> dict[str, Any]:
    """组装感知视图。

    参数
    ----
    deep      : make_brief.deep_state() 返回的深度状态
    persona   : P5 动态角色（有则按模板职类切 L2）
    spec      : 内置阁臣 spec（有则只取 head，L2 不挂——保持 P0 行为）
    view_keys : 显式覆写视图键（优先于模板/spec）
    budget    : L2 总字符上限

    返回
    ----
    head dict。动态角色多一个 "视图" 键。
    """
    head = head_view(deep)

    # 决定 L2 视图键
    if view_keys is not None:
        vkeys = view_keys
    elif persona is not None:
        vkeys = TEMPLATE_VIEWS.get(persona.模板, TEMPLATE_VIEWS["generic"])
    else:
        # 内置阁臣或裸调用：L2 不挂（P0 行为不变）
        vkeys = None

    if vkeys:
        view = slice_view(deep, vkeys, budget=budget)
        if view:
            head["视图"] = view

    return head


def template_view_keys(模板: str) -> list[str]:
    """查模板的视图键（观测/调试）。"""
    return list(TEMPLATE_VIEWS.get(模板, TEMPLATE_VIEWS["generic"]))


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import make_brief

    print("=" * 66)
    print("perception.py 自检（离线，读真实存档）")
    print("=" * 66)

    deep, src = make_brief.deep_state()
    print(f"存档：{src}")

    print("\n[1] 摘要头（L1）：")
    h = head_view(deep)
    print(f"   键：{list(h.keys())}")
    print(f"   皇帝：{h['皇帝']}")
    print(f"   概览：{h['概览']}")
    ak = h.get("在位重臣")
    print(f"   在位重臣：{len(ak)} 名" if isinstance(ak, list) else "   在位重臣：(缺)")

    print("\n[2] 模板视图键（L2 声明）：")
    for t, ks in TEMPLATE_VIEWS.items():
        print(f"   {t:9s} → {ks}")

    print("\n[3] slice_view 压缩效果：")
    for k in ["UserInfoManager", "palaceData", "nvguanData", "shiLiMap"]:
        v = slice_view(deep, [k])
        s = json.dumps(v, ensure_ascii=False)
        print(f"   {k:16s} 压缩后 {len(s):>5} 字符")

    print("\n[4] perceive：内置阁臣（head only）")
    h1 = perceive(deep, spec={"视图": ["UserInfoManager", "roleManagr"]})
    print(f"   键：{list(h1.keys())}  （无「视图」= P0 行为不变）")

    print("\n[5] perceive：动态角色（head + L2）")
    from yzg2_agent.persona import resolve
    p = resolve("name:潘君兰", deep)
    h2 = perceive(deep, persona=p)
    print(f"   键：{list(h2.keys())}")
    v = h2.get("视图", {})
    print(f"   视图键：{list(v.keys())}")
    total = sum(len(json.dumps(val, ensure_ascii=False)) for val in v.values())
    print(f"   视图总体积：{total} 字符")

    print("\n[6] 预算截断（budget=300）：")
    h3 = perceive(deep, persona=p, budget=300)
    v3 = h3.get("视图", {})
    print(f"   视图键：{list(v3.keys())}  总字符：{sum(len(json.dumps(x, ensure_ascii=False)) for x in v3.values())}")

    print("\n[7] 内廷角色视图（palaceData）：")
    p32 = resolve("role:32", deep)
    h4 = perceive(deep, persona=p32)
    v4 = h4.get("视图", {})
    print(f"   视图键：{list(v4.keys())}  palaceData 在内：{'palaceData' in v4}")

    print("\n自检通过 [OK]")
