# -*- coding: utf-8 -*-
"""core/actions -- 「谁能在什么时候改什么」的可断言视图

`actions.py` 是重建版的主链路：动作注册、权限、校验、落档全在一处。
这里不改它，只把它的**契约**读出来，让权限矩阵、描述覆盖、路线分类
变成可以断言的表，而不是散在 2,300 行 if/elif 里的口头约定。

铁律：`core` 不许 import `agent`。所以"这个动作会不会改档"在这里自己判
（判据就是 `_GUIDE_ONLY_ACTIONS`），不被 agent 层反过来定义；测试里再做一次
交叉核对，两条独立路径得出同一个答案才算数。

    from core.actions import contract
    contract.actors()               # 五个大臣身份
    contract.actions_of("taijian")  # 太监能办哪些
    contract.describe("xiuxi")      # {roles, guide_only, writes_state, desc…}
    contract.coverage()             # 每个动作都有描述吗
    contract.audit()                # 契约问题清单，空表示自洽
"""
from __future__ import annotations

import os
import sys

__all__ = [
    "actors", "actions_of", "all_actions", "permitted", "describe",
    "coverage", "matrix", "audit", "writes_state", "guide_only",
    "requires_approval", "dispatch", "dispatch_table",
]


def _mod():
    """拿 `actions` 模块。仓库根不在 sys.path 时补一下（测试/工具都这么用）。"""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    import actions as A
    return A


# ---------------------------------------------------------------- 权限矩阵

def actors():
    """能办差的身份（PERMISSIONS 的键，已排序）。"""
    return sorted(_mod().PERMISSIONS)


def actions_of(actor):
    """该身份被允许的动作（保持表内原顺序，去重）。"""
    return list(_mod().PERMISSIONS.get(actor) or [])


def all_actions():
    """所有身份合起来能办的动作（排序去重）。"""
    out = set()
    for acts in _mod().PERMISSIONS.values():
        out.update(acts)
    return sorted(out)


def permitted(actor, action):
    """这个人能不能办这件事。未知身份一律 False（缺省只读）。"""
    return action in (_mod().PERMISSIONS.get(actor) or [])


def matrix():
    """{身份: [动作…]}，附每个身份的条数，便于快照比对。"""
    return {a: actions_of(a) for a in actors()}


# ---------------------------------------------------------------- 分类

def guide_only(action):
    """只出「御批指引」、不落档的动作（原版靠游戏内亲手点）。"""
    return action in _mod()._GUIDE_ONLY_ACTIONS


def requires_approval(action):
    """现阶段不许自动办、必须玩家准奏的动作（协议白名单）。"""
    return action in _mod().REQUIRE_APPROVAL


def writes_state(action):
    """这个动作会不会改存档。

    `_GUIDE_ONLY_ACTIONS` 只登记应用器为 NOOP 的纯指引动作。外交六项已由
    `_apply_diplomacy` 真实写入 `shiLiMap`，因此不在该集合中，契约与 Agent
    提案都会如实报告 `writes_state=True`。
    """
    return not guide_only(action)


# ---------------------------------------------------------------- 描述与自洽

def describe(action):
    """一个动作的完整契约。未知动作返回 None。"""
    A = _mod()
    if action not in all_actions() and action not in A.REQUIRE_APPROVAL:
        return None
    spec = A.ACTIONS.get(action) or {}
    roles = [a for a in actors() if permitted(a, action)]
    return {
        "action": action,
        "roles": roles,
        "guide_only": guide_only(action),
        "requires_approval": requires_approval(action),
        "writes_state": writes_state(action),
        "field": spec.get("field"),
        "max": spec.get("max"),
        "range": spec.get("range"),
        "is_list": bool(spec.get("is_list")),
        "desc": spec.get("desc") or A.SPECIAL_DESC.get(action) or "",
    }


def coverage():
    """每个动作都有描述吗。

    两处来源：`ACTIONS`（adjust_* 通用路的 field/desc）与 `SPECIAL_DESC`（菜单文案）。
    一个动作两处都没有，说明前端点下去没人知道该显示什么——那就是缺口。
    """
    A = _mod()
    described, missing = [], []
    for act in all_actions():
        if (A.ACTIONS.get(act) or {}).get("desc") or A.SPECIAL_DESC.get(act):
            described.append(act)
        else:
            missing.append(act)
    return {"described": described, "missing": missing,
            "total": len(all_actions())}


def audit():
    """契约问题清单。空列表 = 自洽。"""
    A = _mod()
    problems = []

    # ① 同一身份里重复登记（表里手写，容易复制粘贴出错）
    for actor, acts in A.PERMISSIONS.items():
        dup = sorted({a for a in acts if acts.count(a) > 1})
        if dup:
            problems.append("%s 重复登记：%s" % (actor, "、".join(dup)))

    # ② 准奏预留动作不该出现在任何身份的允许表里
    overlap = sorted(set(A.REQUIRE_APPROVAL) & set(all_actions()))
    if overlap:
        problems.append("准奏预留动作被允许：%s" % "、".join(overlap))

    # ③ 每个允许的动作都得有描述，否则前端无从呈现
    missing = coverage()["missing"]
    if missing:
        problems.append("无描述动作：%s" % "、".join(missing))

    # ④ guide-only 的动作名必须真的在允许表里（否则是表里漏登记）
    stray = sorted(set(A._GUIDE_ONLY_ACTIONS) - set(all_actions()))
    if stray:
        problems.append("guide-only 但无身份可办：%s" % "、".join(stray))

    # ⑤ 每条动作都得说得出「谁校验、谁落档」（注册表拆分后新增）
    #    准奏预留三项不在此列：它们在校验第一道门就被拒，本来就没有落档面。
    blind = [a for a, d in dispatch_table().items()
             if a not in A.REQUIRE_APPROVAL
             and (not d["validator"] or not d["applier"])]
    if blind:
        problems.append("查不到校验器/应用器：%s" % "、".join(blind))

    return problems


# ---------------------------------------------------------------- 分发注册表

def dispatch(action):
    """这条动作**由谁校验、由谁落档**——把 2,300 行 if/elif 压成两个名字。

    `actions.VALIDATORS` / `actions.APPLIERS` 是物理拆分后新增的模块级表
    （原先写在 `validate()` 体内的局部 `_V` 字典 + 一串 `if action == ...`）。
    这里只读它们，不做第二套判断：拿不到就如实报 `role_attr` 兜底或 `None`。
    """
    A = _mod()
    v = A.VALIDATORS.get(action)
    if v is not None:
        v_name = getattr(v, "__name__", str(v))
    elif action == "zongren":
        v_name = "内联·纯指引"
    elif action in A.ACTIONS:
        v_name = "_validate_role_attr"
    else:
        v_name = None

    a = A.APPLIERS.get(action)
    if a is None:
        a_name = "_apply_role_attr" if action in A.ACTIONS else None
    elif a is A.NOOP or a == A.NOOP:
        a_name = "NOOP·不落档"
    else:
        a_name = getattr(a, "__name__", str(a))
    return {"action": action, "validator": v_name, "applier": a_name,
            "writes_state": writes_state(action)}


def dispatch_table():
    """全部动作 → `dispatch()`。含准奏预留三项（它们没有应用器，如实为 None）。"""
    A = _mod()
    acts = set(all_actions()) | set(A.REQUIRE_APPROVAL)
    return {a: dispatch(a) for a in sorted(acts)}
