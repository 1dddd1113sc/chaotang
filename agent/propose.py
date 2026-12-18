# -*- coding: utf-8 -*-
"""agent/propose.py -- 提案 → 御笔确认 → 执行（铁律 2 的唯一实现）

原版有一个「点击前置钩子」：

    PalaceManager.btnClick(e,t,a){
        return cdr1.cdr6.isTriggerActiveByParams(e.touch_factor)
            ? void cdr1.cdr6.triggerCardGroup(CARD_EVENT_NODE77,{args:e.id},()=>n._btnClick(e,t,a))
            : cdr1.cdr8.showToast(e.touch_prompt) }

按钮真生效之前，先过 `CARD_EVENT_NODE77`。这就是全游戏**唯一**的注入点——
我们的 proposal 挂在同一个位置：agent 的话先变成提案，玩家朱批后才走动作。

四条状态机，只往前走：

    pending --approve--> approved --execute--> executed
       |                    |
       +--reject--> rejected +--execute 失败--> failed

`execute()` 只认 `approved`，且**执行一次就变 `executed`**，第二次调用直接拒。
这条不是洁癖：原版一回合只能点一次按钮，重复执行等于白送两次收益。
"""
from __future__ import annotations

import hashlib
import json
import os

import actions

SCHEMA = 1

#: 原版钩子名，写进每条提案，便于追溯「为什么是这个结构」
HOOK = "CARD_EVENT_NODE77"

PENDING, APPROVED, REJECTED, EXECUTED, FAILED = (
    "pending", "approved", "rejected", "executed", "failed")

#: 这些键属于协议本身，params 里出现就是夹带
RESERVED = frozenset({"action", "agent", "status", "结算", "御批指引",
                      "id", "schema", "result", "reason"})

_WORLDBOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "worldbook", "entries.json")


# ---------- 谁能做什么 ----------

def known_actions():
    """所有合法动作名（权限表 ∪ 通用 adjust 表 ∪ 御批指引类 ∪ 准奏预留类）。

    准奏预留类（`exec`/`declare_war`/`adjust_field_other`）算「认识但不许提」，
    所以进这个集合，再由 `propose()` 用 PermissionError 拒掉——比报「未知动作」
    更准确：它们不是不存在，是现阶段不许自动办。
    """
    out = set(actions.ACTIONS) | set(actions._GUIDE_ONLY_ACTIONS) | set(actions.REQUIRE_APPROVAL)
    for acts in actions.PERMISSIONS.values():
        out |= set(acts)
    return out


def permitted(actor, action, state=None):
    return action in actions.permissions_for(actor, state)


def writes_state(action):
    """这条动作会不会真落档（只有纯御批指引类不写档）。"""
    return action not in actions._GUIDE_ONLY_ACTIONS


# ---------- 标识 ----------

def proposal_id(actor, action, params):
    """确定性 id：同样的身份+动作+参数永远是同一个 id（便于去重与回归）。"""
    blob = json.dumps([actor, action, params or {}], ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))
    return "p-" + hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]


# ---------- 构造 ----------

def propose(actor, action, params=None, *, rationale="", evidence=(),
            worldbook=(), state=None):
    """造一条提案。**纯函数**：不改 `state`，不调 `actions.apply`。

    出错就直接抛，不返回半成品：agent 连「提一个自己没权的案」都不该做到。

    actor   chancellor / bingbu / yushi / taijian / shiguan（见 actions.PERMISSIONS）
    action  动作名（见 actions.ACTIONS 与 PERMISSIONS）
    params  动作参数（target_role / office / amount …），不许夹带协议字段
    """
    if not isinstance(actor, str) or (actor not in actions.PERMISSIONS
                                           and actions.actor_role(actor, state) is None):
        raise ValueError("未知身份 %r；可用：%s / role:<人物id>"
                         % (actor, "、".join(sorted(actions.PERMISSIONS))))
    actor = actions.canonical_agent(actor, state)
    if not isinstance(action, str) or action not in known_actions():
        raise ValueError("未知动作 %r" % (action,))
    if not permitted(actor, action, state):
        raise PermissionError("%s 无权提出 %s；它只能提：%s"
                              % (actor, action,
                                 "、".join(sorted(actions.permissions_for(actor, state)))))
    if action in actions.REQUIRE_APPROVAL:
        raise PermissionError("%s 属准奏预留动作，当前阶段不可提案" % action)
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise TypeError("params 必须是 dict")
    bad = RESERVED & set(params)
    if bad:
        raise ValueError("params 里不许夹带协议字段：%s" % "、".join(sorted(bad)))

    refs = list(worldbook)
    if refs:
        known = _worldbook_ids()
        unknown = [r for r in refs if r not in known]
        if unknown:
            raise ValueError("世界书里没有这些条目：%s" % "、".join(map(str, unknown)))

    ev = [str(x) for x in evidence]
    for e in ev:                        # 证据要能被复核：表名#行 或 bundle 偏移
        if not e.strip():
            raise ValueError("evidence 里不许有空串")

    return {
        "schema": SCHEMA,
        "id": proposal_id(actor, action, params),
        "hook": HOOK,
        "actor": actor,
        "action": action,
        "params": dict(params),
        "rationale": str(rationale or ""),
        "evidence": ev,
        "worldbook": refs,
        "writes_state": writes_state(action),
        "status": PENDING,
        "approved_by": None,
        "result": None,
        "reason": None,
        "turn": _turn(state),
    }


def _turn(state):
    """游戏内时间标签（不是墙钟）。读不到就给空——冒充时间比没有更糟。"""
    if not isinstance(state, dict):
        return ""
    try:
        from core.clock import GameClock
        return GameClock(state).month_key
    except Exception:
        return ""


_WORLDBOOK_CACHE = {}


def _worldbook_ids():
    if "ids" not in _WORLDBOOK_CACHE:
        try:
            with open(_WORLDBOOK, encoding="utf-8") as f:
                book = json.load(f)
            _WORLDBOOK_CACHE["ids"] = {e["id"] for e in book["entries"]}
        except OSError:
            _WORLDBOOK_CACHE["ids"] = set()
    return _WORLDBOOK_CACHE["ids"]


# ---------- 状态机 ----------

def _copy(p, **kw):
    q = dict(p)
    q["params"] = dict(p.get("params") or {})
    q["evidence"] = list(p.get("evidence") or [])
    q["worldbook"] = list(p.get("worldbook") or [])
    q.update(kw)
    return q


def approve(p, by="player"):
    if p.get("status") != PENDING:
        raise ValueError("只有 pending 能朱批，当前 %s" % p.get("status"))
    return _copy(p, status=APPROVED, approved_by=str(by or "player"))


def reject(p, reason=""):
    if p.get("status") != PENDING:
        raise ValueError("只有 pending 能驳回，当前 %s" % p.get("status"))
    return _copy(p, status=REJECTED, reason=str(reason or "御笔未准"))


def dry_run(p, state):
    """不落档地问一句「这条能不能办」。返回 (ok, message)。"""
    return actions.validate(to_intent(p), state)


def to_intent(p):
    """提案 → `actions.apply` 认的 intent。这是两者唯一的适配层。"""
    intent = {"action": p["action"], "agent": p["actor"]}
    for k, v in (p.get("params") or {}).items():
        intent[k] = v
    return intent


def execute(p, state, apply_fn=None):
    """朱批后的提案落地。返回**新的** proposal（不改入参）。

    只认 `approved`；执行后变 `executed` 或 `failed`。`pending`/`rejected`/
    `executed` 一律拒——重复执行等于白送收益，原版一回合也只点一次。
    """
    status = p.get("status")
    if status != APPROVED:
        raise PermissionError("提案状态是 %s，不是 approved：先过御笔确认" % status)
    if not p.get("approved_by"):
        raise PermissionError("approved 但没有朱批人，拒绝执行")
    fn = apply_fn or actions.apply
    try:
        info = fn(to_intent(p), state)
    except Exception as exc:                       # 校验失败/中途异常都落 failed
        return _copy(p, status=FAILED, reason="%s: %s" % (type(exc).__name__, exc))
    return _copy(p, status=EXECUTED, result=info)


def is_terminal(p):
    return p.get("status") in (REJECTED, EXECUTED, FAILED)


if __name__ == "__main__":
    import io
    import sys
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    print("动作 %d 个；身份 %d 个" % (len(known_actions()), len(actions.PERMISSIONS)))
    p = propose("taijian", "xiuxi", {"note": "殿内小憩"},
                rationale="陛下连批三日奏折，宜稍歇",
                evidence=["cd_palaceTable__palaces#1"], worldbook=["scene:1"])
    print(json.dumps(p, ensure_ascii=False, indent=1))
    p2 = reject(p, "朕还有折子没看")
    print("驳回后：", p2["status"], p2["reason"])
