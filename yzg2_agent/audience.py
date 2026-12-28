# -*- coding: utf-8 -*-
"""Process-local audience receipts; only server-owned dialogue context may issue them.

The caller sets eligible=False for errors, empty replies, guard rewrites or vacancy.
Client audience_id groups turns, never grants eligibility. Restart invalidates receipts.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import secrets
import threading

import plotevent
import save_store as ss
import state_decoder as sd
from core.role_state import is_present

_LOCK = threading.RLock()
_TICKETS: dict[str, dict] = {}
_AUDIENCES: dict[tuple, str] = {}


class PendingAudience(ss.SaveConflict):
    """A valid unfinished audience must be settled before ending the month."""

    def __init__(self, audiences: list[dict]):
        self.audiences = audiences
        names = "、".join(dict.fromkeys(item["name"] for item in audiences))
        self.reason = f"{names}的召对尚未办结，请先办结召对再推进一月。回执已保留，可重试结算。"
        super().__init__(self.reason)


def _dynasty(deep: dict) -> str | None:
    uim = deep.get("UserInfoManager") or {}
    country = uim.get("guohao") or ""
    emperor = (uim.get("xing") or "") + (uim.get("name") or "")
    return f"{country}|{emperor}" if country or emperor else None


def _role(deep: dict, rid: int) -> dict | None:
    rows = (deep.get("roleManagr") or {}).get("dataMap") or []
    if not isinstance(rows, list):
        rows = []
    user = deep.get("UserInfoManager") or deep.get("InfoManager") or {}
    followers = user.get("suicong") if isinstance(user, dict) else []
    if isinstance(followers, dict):
        followers = list(followers.values())
    if isinstance(followers, list):
        rows = rows + followers
    return next((row for row in rows if isinstance(row, dict)
                 and type(row.get("id")) is int and row["id"] == rid), None)


def _minister(row: dict | None) -> bool:
    return (is_present(row) and type(row.get("type")) is int
            and row["type"] == 1 and bool(str(row["name"]).strip()))


def _eligible(row, venue):
    if venue == "zongren":
        import actions
        return bool(actions.zongren_children({"roleManagr": {"dataMap": [row]}}))
    if venue == "city":
        return (is_present(row) and row.get("type") == 8
                and row.get("state") not in (7, 11, "7", "11")
                and row.get("from") == 42 and bool(str(row.get("name", "")).strip()))
    if venue not in ("chuxiu", "harem"):
        return _minister(row)
    import harem
    if not harem.in_palace(row):
        return False
    if venue == "chuxiu":
        return row.get("type") == 10
    return row.get("type") in harem.CONSORT_TYPES


def _failed(reason: str) -> dict:
    return {"ok": False, "settled": False, "reason": reason}


def _clock(deep: dict) -> tuple:
    uim = deep.get("UserInfoManager") or {}
    return tuple(uim.get(key) for key in ("year", "month", "time", "huihe"))


def _matches(record: dict, deep: dict) -> bool:
    current = _role(deep, record["rid"])
    return (_dynasty(deep) == record["dy"] and _eligible(current, record["venue"])
            and current.get("icon") == record["icon"] and current["name"] == record["name"])


@contextmanager
def month_advance_guard():
    """Hold receipt and save locks, in that order, through manual month commit.

    The caller invokes require_settled(slot, decoded_state) inside this context,
    after checking its slot and revision and before making world changes.
    """
    with _LOCK, ss.write_lock:
        yield


def pending_audiences(slot: str, deep: dict) -> list[dict]:
    """List recoverable receipts inside month_advance_guard on authoritative state."""
    pending = []
    for record in _TICKETS.values():
        if record["slot"] == slot and record["result"] is None and _matches(record, deep):
            pending.append({key: record[key] for key in ("ticket", "role", "slot", "name")})
    return pending


def require_settled(slot: str, deep: dict) -> None:
    """Reject manual advance inside month_advance_guard while a receipt can settle.

    Changed identities, another dynasty and successful receipts cannot block a
    month they cannot affect. Existing valid receipts remain retryable.
    """
    pending = pending_audiences(slot, deep)
    if pending:
        raise PendingAudience(pending)


def issue(*, slot: str, deep: dict, holder: dict | None,
          audience_id: str, eligible: bool = True, venue: str = '') -> dict | None:
    """Issue/reuse {ticket, role: 'role:N', slot} after a successful real audience.

    slot, deep, holder and eligible are server-owned. The API must derive eligible
    from its final response, not accept it (or the context) from client input.
    """
    if (eligible is not True or not isinstance(deep, dict)
            or not isinstance(holder, dict) or not isinstance(slot, str)
            or not slot or not isinstance(audience_id, str) or not audience_id.strip()
            or type(holder.get("id")) is not int or not _eligible(holder, venue)):
        return None
    with _LOCK, ss.write_lock:
        if ss.active_slot() != slot:
            return None
        rid = holder["id"]
        current = _role(deep, rid)
        if (not _eligible(current, venue) or current["name"] != holder["name"]
                or current.get("icon") != holder.get("icon") or current.get("type") != holder.get("type")):
            return None
        dynasty = _dynasty(deep)
        if not dynasty:
            return None
        key = (slot, dynasty, rid, audience_id.strip())
        token = _AUDIENCES.get(key)
        if token and _TICKETS[token]["result"] is None:
            record = _TICKETS[token]
            if (record["name"] != holder["name"] or record["venue"] != venue
                    or record["icon"] != holder.get("icon")):
                return None
        else:
            # Continuing after a completed audience starts another one, even
            # when another tab still sends the previous client audience_id.
            # The redeemed ticket retains its original idempotent response.
            # A model can finish after a simultaneous month commit. Its old
            # snapshot cannot issue a new receipt in the newly advanced world.
            try:
                doc = ss.load(slot)
                if not doc:
                    return None
                arch = doc["arch"]
                live = sd.decode_state(arch[ss.data_key_of(arch)])
            except Exception:
                return None
            identity = {"rid": rid, "dy": dynasty, "name": holder["name"],
                        "venue": venue, "icon": holder.get("icon")}
            if not _matches(identity, live) or _clock(live) != _clock(deep):
                return None
            token = secrets.token_urlsafe(32)
            record = {"ticket": token, "role": f"role:{rid}", "slot": slot,
                      "rid": rid, "dy": dynasty, "name": holder["name"],
                      "venue": venue, "icon": holder.get("icon"), "result": None}
            _TICKETS[token] = record
            _AUDIENCES[key] = token
        return {key: record[key] for key in ("ticket", "role", "slot")}


def settle(ticket: str, role: str, slot: str) -> dict:
    """Redeem once on the active save via revision CAS; unsaved failures may retry.

    Completed and expired replies are detached copies of the original response.
    Receipt metadata never enters the decoded game state or a durable journal.
    """
    with _LOCK, ss.write_lock:
        record = _TICKETS.get(ticket) if isinstance(ticket, str) else None
        if record is None:
            # Receipts are process-local. After a restart there is no action
            # to retry for an otherwise complete receipt on the active save.
            if (isinstance(ticket, str) and ticket and isinstance(role, str) and role
                    and slot and ss.active_slot() == slot):
                return {**_failed("原场召对回执已失效，本次离场未额外耗时。"), "expired": True}
            return _failed("召对票据已失效或不存在")
        if role != record["role"] or slot != record["slot"]:
            return _failed("召对票据与人物或档位不符")
        if ss.active_slot() != slot:
            return _failed("召对票据仅适用于当前活动档")
        if record["result"] is not None:
            return deepcopy(record["result"])
        try:
            doc = ss.load(slot)
            if not doc:
                return _failed("活动档不存在")
            arch = dict(doc["arch"])
            data_key = ss.data_key_of(arch)
            deep = sd.decode_state(arch[data_key])
            current = _role(deep, record["rid"])
            if not _matches(record, deep):
                record["result"] = {**_failed("召对人物身份已变或已离场，本场结束，未额外耗时。"),
                                    "expired": True}
                return deepcopy(record["result"])
            if record["venue"] in ("city", "zongren"):
                import timesys
                elapsed = timesys.elapse(deep)
                result = {"ok": True, "settled": True, "id": record["rid"],
                          "role": current["name"], "venue": record["venue"], "deltas": {},
                          "时辰": {"名": elapsed["时辰名"], "跨天": elapsed["跨天"],
                                  "今日剩余": elapsed["今日剩余"]}}
                if elapsed.get("月结"):
                    result["月结"] = elapsed["月结"]
            elif record["venue"] in ("chuxiu", "harem"):
                import harem
                import timesys
                harem.record_meeting(deep, current)
                elapsed = timesys.elapse(deep)
                result = {"ok": True, "settled": True, "id": record["rid"], "role": current["name"],
                          "deltas": {}, "时辰": {"名": elapsed["时辰名"], "跨天": elapsed["跨天"],
                                                "今日剩余": elapsed["今日剩余"]}}
                if elapsed.get("月结"):
                    result["月结"] = elapsed["月结"]
            else:
                result = plotevent.settle_zhaojian(deep, record["rid"])
            if not isinstance(result, dict) or result.get("ok") is not True:
                return _failed((result or {}).get("reason", "召对结算失败")
                               if isinstance(result, dict) else "召对结算失败")
            sd.compress_state(deep)
            arch[data_key] = sd.encode_state(deep)
            if ss.active_slot() != slot:
                return _failed("活动档已切换，请重新召对")
            saved = ss.save(slot, arch, label=doc.get("label") or "",
                            op="zhaojian_settle", expect_rev=doc["rev"])
        except Exception as exc:
            return _failed(f"召对结算未落档：{exc}")
        record["result"] = {"ok": True, "settled": True, "ticket": ticket,
                            "role": role, "slot": slot, "result": deepcopy(result),
                            "rev": saved["rev"]}
        ss.clear_cache()
        return deepcopy(record["result"])
