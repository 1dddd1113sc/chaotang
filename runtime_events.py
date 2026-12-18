# -*- coding: utf-8 -*-
"""Source-evidenced runtime predicates and resumable plot reward chains.

Only mutates the supplied expanded deep dict. No save imports, file writes, UI calls,
or implicit choices. See docs/replica/contracts/runtime_events.md. Stateful manager
operations use explicit adapters; incomplete operations remain serializable pending
requests instead of reporting a note as completed gameplay.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

UNDEFINED = object()
TRIGGER_OPS = frozenset({86, 230, 232, 235, 242, 250, 258, 260, 261, 266, 269, 270, 271, 272, 275})
REWARD_OPS = frozenset({90, 153, 170, 182, 194, 208, 220, 230, 235})
_TABLES = {}


def _get(obj, key, default=UNDEFINED):
    if isinstance(obj, dict):
        try:
            if key in obj:
                return obj[key]
        except TypeError:
            pass
        return obj.get(str(key), default)
    if isinstance(obj, (list, tuple)):
        try:
            i = int(key)
            return obj[i] if i >= 0 else default
        except (TypeError, ValueError, IndexError, OverflowError):
            return default
    if isinstance(obj, str):
        if key == "length":
            return len(obj)
        try:
            i = int(key)
            return obj[i] if i >= 0 else default
        except (TypeError, ValueError, IndexError, OverflowError):
            return default
    return default


def _truthy(value):
    if value is UNDEFINED or value is None or value is False:
        return False
    if isinstance(value, (int, float)) and (value == 0 or (isinstance(value, float) and math.isnan(value))):
        return False
    return value != "" if isinstance(value, str) else True


def _number(value):
    if value is UNDEFINED:
        return math.nan
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            s = value.strip()
            return float(s) if s else 0
        except ValueError:
            return math.nan
    return math.nan


def _eq(left, right):
    if left is UNDEFINED or left is None:
        return right is UNDEFINED or right is None
    if right is UNDEFINED or right is None:
        return False
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        return left is right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    return _number(left) == _number(right)


def js_compare(actual, target, code):
    """Original getFactorToResult(actual, target, compare_code), including undefined."""
    if code == 0:
        return _eq(actual, target)
    if code == 2:
        return not _eq(actual, target)
    if isinstance(actual, str) and isinstance(target, str):
        a, b = actual, target
    else:
        a, b = _number(actual), _number(target)
    try:
        if code == -1:
            return a < b
        if code == 1:
            return a > b
        if code == 3:
            return a >= b
        if code == 4:
            return a <= b
    except TypeError:
        pass
    return False


def _runtime(deep, create=False):
    value = deep.get("runtimeEvents")
    if not isinstance(value, dict):
        if not create:
            return {}
        value = {"schemaVersion": 1, "globals": {}, "managers": {}, "loaded": {},
                 "pending": [], "uiEffects": [], "nextId": 1}
        deep["runtimeEvents"] = value
    return value


def set_runtime_state(deep, name, value, *, scope="globals", loaded=True):
    """Install a runtime snapshot explicitly; an empty object is loaded state, not absence."""
    rt = _runtime(deep, True)
    rt.setdefault(scope, {})[name] = value
    rt.setdefault("loaded", {})[scope + "." + name] = bool(loaded)
    return value


def _resolve(deep, name, scope="globals"):
    rt = _runtime(deep)
    if rt.get("loaded", {}).get(scope + "." + name) is False:
        return UNDEFINED, "runtimeEvents." + scope + "." + name
    bucket = rt.get(scope)
    if isinstance(bucket, dict) and name in bucket:
        value = bucket[name]
        return (UNDEFINED if value is None else value), "runtimeEvents." + scope + "." + name
    if scope == "globals":
        for key in ("G_Global", "globalData"):
            bucket = deep.get(key)
            if isinstance(bucket, dict) and name in bucket:
                value = bucket[name]
                return (UNDEFINED if value is None else value), key + "." + name
    if name in deep:
        value = deep[name]
        return (UNDEFINED if value is None else value), name
    return UNDEFINED, "runtimeEvents." + scope + "." + name


def _result(op, value=None, status="ok", **extra):
    return {"handled": True, "opcode": op, "value": value, "status": status, **extra}


def _missing(op, *keys):
    return _result(op, status="not_loaded", missing=list(keys))


def _attr(obj, key, hooks=None):
    getter = (hooks or {}).get("get_attr")
    if getter:
        return getter(obj, key)
    if isinstance(key, str) and "#" in key:
        for part in key.split("#"):
            obj = _get(obj, part)
            if obj is UNDEFINED:
                break
        return obj
    return _get(obj, key)


def _and_chain(obj, chain, hooks=None):
    # JS permits numeric scalar t: t.length is undefined, so the loop is skipped.
    # Preserve that behavior for T261's flat row rather than silently normalizing it.
    if not isinstance(chain, (list, tuple, str)):
        return True
    if not chain:
        return True
    for i in range(0, len(chain), 3):
        key, target, code = (_get(chain, i + k) for k in range(3))
        if not js_compare(_attr(obj, key, hooks), target, code):
            return False
    return True


def _or_chains(obj, chains, hooks=None):
    if not chains:
        return True
    return any(_and_chain(obj, chain, hooks) for chain in chains)


def _split(value):
    if isinstance(value, (list, tuple)):
        return list(value)
    out = []
    for s in str(value).split("#"):
        try:
            x = float(s)
            out.append(int(x) if x.is_integer() else x)
        except ValueError:
            out.append(s)
    return out


def _rows(value):
    if isinstance(value, dict):
        return [x for x in value.values() if isinstance(x, dict)]
    return [x for x in value if isinstance(x, dict)] if isinstance(value, (list, tuple)) else []


def _roles(deep):
    if "roles" in deep:
        return _rows(deep["roles"])
    manager = deep.get("roleManagr") or {}
    return _rows(manager.get("dataMap", []))


def _cities(deep):
    if "cityMap" in deep:
        return _rows(deep["cityMap"])
    manager, _ = _resolve(deep, "MapManager", "managers")
    return _rows(_get(manager, "cities", []))


def _countries(deep):
    for key in ("countries", "shiLiMap"):
        if key in deep:
            return _rows(deep[key])
    return []


def _lingdi_country_ids(deep, hooks):
    if "get_lingdi_country_ids" in hooks:
        return hooks["get_lingdi_country_ids"]([0])
    if "cityMap" in deep:
        cities = _cities(deep)
    else:
        manager, _ = _resolve(deep, "MapManager", "managers")
        if _get(manager, "cities") is UNDEFINED:
            return UNDEFINED
        cities = _cities(deep)
    # Preserve first appearance order, as the source's country-map keys do.
    result = []
    for city in cities:
        country = _get(city, "guishu")
        if country is UNDEFINED:
            return UNDEFINED
        if not _eq(country, 0) and not any(_eq(country, x) for x in result):
            result.append(country)
    return result


def _successor_candidates(deep, hooks):
    if "get_successor_candidates" in hooks:
        value = hooks["get_successor_candidates"]()
        return UNDEFINED if value is UNDEFINED or value is None else _rows(value)
    manager = deep.get("roleManagr")
    if "roles" not in deep and (not isinstance(manager, dict) or "dataMap" not in manager):
        return UNDEFINED
    return [r for r in _roles(deep) if r.get("type") in (3, 7) and _number(r.get("age")) > 15
            and _number(r.get("shouming")) > 0 and r.get("state") != 1]


def _id(row):
    return row.get("idTrue", row.get("id"))


def _members(deep, faction, hooks):
    if "get_members" in hooks:
        return _rows(hooks["get_members"](faction))
    manager, path = _resolve(deep, "ShiLiManager", "managers")
    members = _get(manager, "members")
    if members is UNDEFINED:
        return UNDEFINED
    if isinstance(members, dict):
        direct = _get(members, faction)
        if direct is not UNDEFINED:
            return _rows(direct)
    return [r for r in _rows(members) if _eq(r.get("paixi"), faction)]


def _effect_power(deep, faction, hooks):
    if "get_effect_power" in hooks:
        return hooks["get_effect_power"](faction)
    manager, _ = _resolve(deep, "ShiLiManager", "managers")
    effects = _get(manager, "effects")
    val = _get(effects, faction)
    if val is not UNDEFINED:
        return val
    members = _members(deep, faction, hooks)
    basic = _get(_get(manager, "paixiEffectPower_basic"), faction)
    if members is UNDEFINED or basic is UNDEFINED:
        return UNDEFINED
    extra = _get((deep.get("UserInfoManager") or {}).get("otherPowerAdd", {}), faction, 0)
    return sum(_number(_attr(r, "effectPower", hooks)) for r in members) + _number(basic) + _number(extra)


def inspect_trigger(row, deep, ctx=None, hooks=None):
    """Return value plus evidence status. Pure: never adds missing runtime containers."""
    hooks = hooks or {}
    if not isinstance(row, (list, tuple)) or not row or row[0] not in TRIGGER_OPS:
        return {"handled": False, "value": None, "status": "unhandled"}
    op = row[0]
    if op in (86, 230):
        if len(row) == 1:
            return _result(op, True)
        name = "daJiData" if op == 86 else "globaData"
        blob, path = _resolve(deep, name, "managers")
        if blob is UNDEFINED and op == 86 and _runtime(deep).get("loaded", {}).get("managers.daJiData") is not False:
            raw = _get(_get(_get(deep, "storageData"), "saveData"), 6)
            raw = next((r for r in _rows(raw)), UNDEFINED)
            if raw is not UNDEFINED:
                blob = {name: raw[field] for name, field in _DAJI_FIELDS.items() if field in raw}
                path = "storageData.saveData.6"
        if blob is UNDEFINED:
            return _missing(op, path)
        if op == 86 and "get_attr" not in hooks:
            hooks = dict(hooks, get_attr=lambda obj, key: _daji_attr(deep, obj, key))
        return _result(op, _and_chain(blob, row[1:], hooks), source=path)
    if op in (258, 266) and len(row) == 1:
        return _result(op, True)
    global_names = {258: "useTianMingIds", 260: "zydd_num", 266: "cp_chapterUnlock",
                    269: "zlzz_data", 270: "jdtt_data", 271: "sfcy_attrs", 272: "lhzt_data", 275: "sqlz_data"}
    if op in global_names:
        name = global_names[op]
        blob, path = _resolve(deep, name)
        if op == 258 and "is_tianming_selected" in hooks:
            selected = hooks["is_tianming_selected"]
        elif blob is UNDEFINED:
            return _missing(op, path)
        else:
            selected = lambda item: any(_eq(item, x) for x in blob) if isinstance(blob, (list, tuple)) else _truthy(_get(blob, item))
        if op == 266:
            return _result(op, all(_truthy(_get(blob, item)) for item in row[1:]), source=path)
        if op == 258:
            # Original !find callback result, not every(); missing id=0 is falsy.
            first = next((item for item in row[1:] if not selected(item)), UNDEFINED)
            return _result(op, not _truthy(first), source=path)
        if len(row) < 4:
            return _result(op, status="invalid_input", text="运行时比较条件需要四项")
        actual = _get(blob, row[1])
        status = "ok"
        if op in (260, 272, 275):
            if not _truthy(actual):
                actual, status = 0, "default_zero"
        elif op in (269, 270):
            if not _truthy(actual):
                actual, status = 0, "default_zero"
            elif op == 269:
                actual = _get(actual, "target")
            else:
                ids = _get(actual, "ids")
                if not isinstance(ids, (list, tuple, str)):
                    return _result(op, status="invalid_state", text="jdtt_data记录缺少ids数组", source=path)
                actual = len(ids)
        return _result(op, js_compare(actual, row[2], row[3]), status, actual=actual, source=path)
    if op == 232:
        if len(row) < 4:
            return _result(op, status="invalid_state", text="原版国家国力求和要求至少一国")
        countries = _countries(deep)
        getter = hooks.get("get_country_guoli")
        vals = []
        for cid in row[3:]:
            found = next((c for c in countries if _eq(_id(c), cid)), None)
            val = getter(cid) if getter else _get(found, "guoli")
            if val is UNDEFINED:
                return _missing(op, "country[%s].guoli" % cid)
            vals.append(val)
        actual = sum(_number(x) for x in vals)
        return _result(op, js_compare(actual, row[1], row[2]), actual=actual)
    if op == 235:
        if len(row) < 5:
            return _result(op, status="invalid_input", text="派系比例条件需要五项")
        sums = []
        for ids in (_split(row[1]), _split(row[2])):
            powers = [_effect_power(deep, pid, hooks) for pid in ids]
            if any(x is UNDEFINED for x in powers):
                return _missing(op, "ShiLiManager.effects/members/paixiEffectPower_basic")
            sums.append(sum(_number(x) for x in powers))
        a, b = sums
        actual = a / b if b else (math.nan if a == 0 else math.copysign(math.inf, a))
        return _result(op, js_compare(actual, row[3], row[4]), actual=actual)
    if op == 242:
        manager, path = _resolve(deep, "JiHuManager", "managers")
        data = _get(manager, "gyzb_datas")
        if data is UNDEFINED:
            return _missing(op, path + ".gyzb_datas")
        actual = int(any("mingrenId" in r and _eq(r["mingrenId"], row[1]) for r in _rows(data)))
        return _result(op, js_compare(actual, row[2], row[3]), actual=actual)
    if op == 250:
        members = _members(deep, row[1], hooks)
        if members is UNDEFINED:
            return _missing(op, "ShiLiManager.members")
        if any(not isinstance(_get(r, "baBings"), (list, tuple)) for r in members):
            return _result(op, status="not_loaded", missing=["members.baBings"])
        actual = sum(len(r["baBings"]) for r in members)
        return _result(op, js_compare(actual, row[2], row[3]), actual=actual)
    if op == 261:
        manager, path = _resolve(deep, "Card2025ZnqMgr", "managers")
        data = _get(manager, "wupin_datas")
        if data is UNDEFINED:
            return _missing(op, path + ".wupin_datas")
        actual = sum(_or_chains(r, row[3:], hooks) for r in _rows(data))
        return _result(op, js_compare(actual, row[1], row[2]), actual=actual)
    return _result(op, status="invalid_input", text="运行时条件参数有缺项")


def evaluate_trigger(row, deep, ctx=None, hooks=None):
    """True/False for evaluated conditions; None for unhandled/unloaded/invalid state."""
    return inspect_trigger(row, deep, ctx, hooks).get("value")


def _reply(op, status="completed", ok=True, **extra):
    return {"handled": True, "opcode": op, "ok": ok, "status": status,
            "deltas": [], **extra}


def _pending(deep, op, kind, payload, *, stage="select", required=()):
    rt = _runtime(deep, True)
    num = rt.setdefault("nextId", 1)
    rt["nextId"] = num + 1
    record = {"id": "runtime-%s" % num, "opcode": op, "kind": kind,
              "status": "pending", "stage": stage, "payload": copy.deepcopy(payload),
              "completedSteps": []}
    rt.setdefault("pending", []).append(record)
    return _reply(op, "pending", pending=record, required_hooks=list(required))


def _find_pending(deep, pending_id):
    return next((p for p in _runtime(deep).get("pending", []) if p.get("id") == pending_id), None)


def _complete(record, result=None):
    record["status"] = "completed"
    if result is not None:
        record["result"] = copy.deepcopy(result)
    return _reply(record["opcode"], pending=record, result=result)


def _needs(record, *names):
    return _reply(record["opcode"], "needs_hooks", False, pending=record, required_hooks=list(names),
                  text="该状态链仍有待接入的管理器操作")


def _table(name):
    if name not in _TABLES:
        path = Path(__file__).resolve().parent / "tables" / (name + ".json")
        try:
            _TABLES[name] = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            _TABLES[name] = {}
    return _TABLES[name]


def _constant(name, hooks):
    if "get_constant" in hooks:
        return hooks["get_constant"](name)
    for row in _table("cd_tiaozhan__cfg").values():
        if row.get("flag") == name:
            val = row.get("value")
            try:
                return int(val)
            except (ValueError, TypeError):
                return val
    return UNDEFINED


_DAJI_FIELDS = {"zhanbu_attrs": "1", "zhanbu_huihe": "2", "state": "3", "xx_lv": "4",
                "ly_lv": "5", "sw_task": "7", "sw_accept_task": "8", "sw_task_huihe": "9",
                "yh_huihe": "10", "yh_num": "11", "js_city": "12", "mx_city": "13",
                "ceka_state": "14", "huihe": "15"}


def _daji_singleton(deep):
    target, _ = _resolve(deep, "daJiData", "managers")
    storage = deep.setdefault("storageData", {})
    typed = storage.setdefault("saveData", {}).setdefault("6", {})
    raw = next((v for v in typed.values() if isinstance(v, dict)), None)
    if raw is None:
        ids = storage.setdefault("uidData", {})
        uid = int(_get(ids, 6, 0)) + 1
        ids["6"] = uid
        raw = {"uid": uid}
        typed[str(uid)] = raw
    if target is UNDEFINED:
        target = {name: raw[field] for name, field in _DAJI_FIELDS.items() if field in raw}
        target["uid"] = raw["uid"]
        set_runtime_state(deep, "daJiData", target, scope="managers")
    return target, raw


def _daji_attr(deep, target, key):
    if key == "update_state":
        return UNDEFINED  # setter-only property in the original class
    if key == "user_huihe":
        return _get(deep.get("UserInfoManager"), "huihe")
    if key == "tianchen":
        return _get(deep.get("UserInfoManager"), "tianchen")
    value = _get(target, key)
    if value is not UNDEFINED:
        return value
    if key == "sw_accept_task":
        return -1
    if key in ("zhanbu_attrs", "js_city", "mx_city"):
        return {}
    return 0 if key in _DAJI_FIELDS and key != "sw_task" else UNDEFINED


def _daji_setter(deep, target, raw, key, amount, is_add):
    old = _daji_attr(deep, target, key)
    value = (_number(old if _truthy(old) else 0) + _number(amount)) if is_add else amount
    if key == "update_state":
        target["state"], target["huihe"] = value, 0
        raw["3"], raw["15"] = value, 0
        deep["UserInfoManager"]["tianchen"] = 10000
        _runtime(deep, True).setdefault("uiEffects", []).append({"kind": "updateDaJiLiHui"})
    elif key not in ("user_huihe", "tianchen"):
        target[key] = value
        if key in _DAJI_FIELDS:
            raw[_DAJI_FIELDS[key]] = value


def _attribute_add(op, target, chain, *, setter=None, getter=None):
    if len(chain) % 4:
        return _reply(op, "invalid_input", False, text="卡牌参数个数配置错误，赶紧排查")
    if not isinstance(target, dict):
        return _reply(op, "not_loaded", False, missing=["target"])
    if any(not isinstance(chain[i], str) for i in range(0, len(chain), 4)):
        return _reply(op, "invalid_input", False, text="对象属性名需要字符串")
    changes = []
    for i in range(0, len(chain), 4):
        key, val, mode, is_add = chain[i:i + 4]
        old = getter(key) if getter else _get(target, key)
        if mode == 1:
            old_num = _number(old)
            amount = math.floor(old_num * _number(val) * .01) if _truthy(old) and math.isfinite(old_num) else 0
        else:
            amount = val
        if setter:
            outcome = setter(target, key, amount, is_add == 1)
            if outcome is False or (isinstance(outcome, dict) and outcome.get("ok") is False):
                return _reply(op, "blocked", False, result=outcome, deltas=changes, text="属性更新尚未完成")
        else:
            base = old if _truthy(old) else 0
            if is_add == 1 and isinstance(base, str):
                target[key] = base + str(amount)
            else:
                target[key] = _number(base) + _number(amount) if is_add == 1 else amount
        changes.append({"attr": key, "from": None if old is UNDEFINED else old, "to": target.get(key)})
    return _reply(op, deltas=changes)


def _pending_missing(deep, op, kind, payload, *keys):
    out = _pending(deep, op, kind, payload, stage="load_state")
    out["missing"] = list(keys)
    return out


def _yujia_gate(deep, hooks, pending=None):
    user = deep.get("UserInfoManager")
    extra = {"pending": pending} if pending is not None else {}
    if not isinstance(user, dict):
        return _reply(170, "not_loaded", False, missing=["UserInfoManager"], **extra)
    if _number(user.get("jundui", 0)) <= 0:
        return _reply(170, "blocked", False, text="在京士兵数量为0", **extra)
    if _eq(user.get("yuJiaQinZheng", user.get("yujia_qinzheng", 0)), 1):
        return _reply(170, "blocked", False, text="皇上已经在御驾亲征了", **extra)
    manager, _ = _resolve(deep, "ShangChaoAIManager", "managers")
    returning = hooks["is_yujia_returning"]() if "is_yujia_returning" in hooks else _get(manager, "isYuJiaQinZhengHuiJingState", False)
    if _truthy(returning):
        return _reply(170, "blocked", False, text="皇上正在回京的路上", **extra)
    return None


def _yujia(deep, row, hooks):
    user = deep.get("UserInfoManager")
    if not isinstance(user, dict):
        return _pending_missing(deep, 170, "yujia_qinzheng", {"soldier_type": row[1]}, "UserInfoManager")
    if _number(user.get("jundui", 0)) <= 0:
        return _reply(170, "blocked", False, text="在京士兵数量为0")
    if _eq(user.get("yuJiaQinZheng", user.get("yujia_qinzheng", 0)), 1):
        return _reply(170, "blocked", False, text="皇上已经在御驾亲征了")
    manager, _ = _resolve(deep, "ShangChaoAIManager", "managers")
    returning = _get(manager, "isYuJiaQinZhengHuiJingState", False)
    if "is_yujia_returning" in hooks:
        returning = hooks["is_yujia_returning"]()
    if _truthy(returning):
        return _reply(170, "blocked", False, text="皇上正在回京的路上")
    spec = {"soldier_type": row[1], "soldiers": user.get("jundui"), "create_type": 22}
    effect = hooks.get("card_value", lambda n: UNDEFINED)(2144)
    if effect is UNDEFINED:
        # Unloaded card state is not proof that the Tzgz selection should be skipped.
        return _pending(deep, 170, "yujia_qinzheng", spec, stage="resolve_tzgz", required=("card_value", "create_yujia_army"))
    if _truthy(effect):
        return _pending(deep, 170, "yujia_qinzheng", spec, stage="select_tzgz")
    if "create_yujia_army" not in hooks:
        return _pending(deep, 170, "yujia_qinzheng", spec, stage="create_army", required=("create_yujia_army",))
    result = hooks["create_yujia_army"](copy.deepcopy(spec))
    if isinstance(result, dict) and result.get("ok") is False:
        return _reply(170, "blocked", False, result=result, text=result.get("text", "军团创建尚未完成"))
    if not isinstance(result, dict) or not result.get("army"):
        return _pending(deep, 170, "yujia_qinzheng", spec, stage="create_army", required=("create_yujia_army",))
    user["yuJiaQinZheng"] = 1
    return _reply(170, army=result["army"], deltas=[{"attr": "yuJiaQinZheng", "to": 1}])


def apply_reward(row, deep, ctx=None, hooks=None, rng=None):
    """Execute exact immediate effects; return persisted pending for interactive/service work."""
    hooks = hooks or {}
    if not isinstance(row, (list, tuple)) or not row or row[0] not in REWARD_OPS:
        return {"handled": False, "ok": False, "status": "unhandled", "deltas": []}
    op = row[0]
    if op in (90, 230):
        chain = row[1:]
        if len(chain) % 4 or any(not isinstance(chain[i], str) for i in range(0, len(chain), 4)):
            return _reply(op, "invalid_input", False, text="卡牌参数个数配置错误，赶紧排查")
        if op == 90:
            if "update_state" in chain[::4] and not isinstance(deep.get("UserInfoManager"), dict) and "object_attr_set" not in hooks:
                return _reply(op, "not_loaded", False, missing=["UserInfoManager"])
            target, raw = _daji_singleton(deep)
            setter = hooks.get("object_attr_set") or (lambda obj, key, amount, add: _daji_setter(deep, obj, raw, key, amount, add))
            return _attribute_add(op, target, chain, setter=setter, getter=lambda key: _daji_attr(deep, target, key))
        target = deep.get("UserInfoManager", UNDEFINED)
        if target is UNDEFINED:
            return _reply(op, "not_loaded", False, missing=["UserInfoManager"])
        return _attribute_add(op, target, chain, setter=hooks.get("object_attr_set"))
    if op == 194:
        return _reply(op, "no_op")
    if op == 170:
        if len(row) < 2:
            return _reply(op, "invalid_input", False, text="御驾亲征缺少兵种配置")
        return _yujia(deep, row, hooks)
    if op == 220:
        record, path = _resolve(deep, "city_record")
        if record is UNDEFINED:
            return _reply(op, "not_loaded", False, missing=[path])
        if not isinstance(record, list):
            return _reply(op, "invalid_state", False, text="city_record需要数组")
        if not record:
            return _reply(op, "no_op")
        city_ids = list(record)
        # Source assigns a new array; existing aliases retain the old contents.
        # Consumption happens even when <=3 countries remain.
        if path.startswith("runtimeEvents."):
            _runtime(deep)["globals"]["city_record"] = []
        elif "." in path:
            bucket, key = path.split(".", 1)
            deep[bucket][key] = []
        else:
            deep[path] = []
        country_ids = _lingdi_country_ids(deep, hooks)
        if country_ids is UNDEFINED or country_ids is None:
            return _pending(deep, op, "auction_city", {"cityIds": city_ids}, stage="load_countries", required=("get_lingdi_country_ids",))
        if len(country_ids) <= 3:
            return _reply(op, "no_op", deltas=[{"attr": path, "to": []}])
        return _pending(deep, op, "auction_city", {"cityIds": city_ids, "countryIds": list(country_ids)})
    if op == 208:
        out = _pending(deep, op, "initialize_nongjia_mitan", {}, stage="initialize", required=("init_nongjia", "init_mitan"))
        if "init_nongjia" in hooks or "init_mitan" in hooks:
            return _confirm_initializers(deep, out["pending"], hooks)
        return out
    if op == 153:
        if len(row) < 2:
            return _reply(op, "invalid_input", False, text="大都护府弃城缺少目标国家")
        return _dajufashu(deep, row[1], hooks)
    if op == 182:
        candidates = _successor_candidates(deep, hooks)
        if candidates is UNDEFINED:
            return _pending(deep, op, "select_next_emperor", {}, stage="load_candidates", required=("get_successor_candidates",))
        if not candidates:
            out = _pending(deep, op, "end_emperor", {}, stage="end", required=("end_emperor",))
            return confirm_pending(deep, out["pending"]["id"], hooks=hooks) if "end_emperor" in hooks else out
        return _pending(deep, op, "select_next_emperor", {"candidateIds": [r.get("id") for r in candidates]}, stage="select_heir")
    if op == 235:
        return _pending(deep, op, "select_culture", {}, stage="select_culture")
    return _reply(op, "invalid_input", False, text="奖励参数有缺项")


def _city_role(deep, city, key):
    role = city.get("_" + key, city.get(key))
    if isinstance(role, dict):
        return role
    return next((r for r in _roles(deep) if _eq(r.get("id"), role)), None)


def _prepare_dajufashu(deep, pending, hooks):
    capitals = (deep.get("FightManager") or {}).get("capitalIdMap")
    if capitals is None:
        capitals = (deep.get("MapManager") or {}).get("capitalIdMap")
    capital = _get(capitals, 1)
    if capital is UNDEFINED:
        capital = (deep.get("UserInfoManager") or {}).get("my_capital", UNDEFINED)
    six, six_path = _resolve(deep, "role_six_attrs")
    missing = []
    if capital is UNDEFINED:
        missing.append("capitalIdMap[1]")
    if six is UNDEFINED and "set_liu_wei_attrs" not in hooks:
        missing.append(six_path)
    if "cityMap" not in deep and _resolve(deep, "MapManager", "managers")[0] is UNDEFINED:
        missing.append("cityMap")
    if missing:
        return _reply(153, "not_loaded", False, pending=pending, missing=missing)
    cities = [c for c in _cities(deep) if _eq(c.get("guishu"), 1) and not _eq(c.get("id"), capital)]
    pending["payload"]["cityIds"] = [c["id"] for c in cities]
    pending["stage"] = "lose_cities"
    return None


def _dajufashu(deep, target_country, hooks):
    out = _pending(deep, 153, "dajufashu", {"countryId": target_country}, stage="load_state")
    pending = out["pending"]
    ready = _prepare_dajufashu(deep, pending, hooks)
    if ready:
        out["missing"] = ready.get("missing", [])
        return out
    if "lose_city" not in hooks:
        out["required_hooks"] = ["lose_city"]
        return out
    return _confirm_dajufashu(deep, pending, hooks)


def _failed(value):
    return value is False or (isinstance(value, dict) and value.get("ok") is False)


def _confirm_initializers(deep, pending, hooks):
    results = pending.setdefault("stepResults", {})
    for name in ("init_nongjia", "init_mitan"):
        if name in pending["completedSteps"]:
            continue
        if name not in hooks:
            return _needs(pending, name)
        out = hooks[name](deep)
        if _failed(out):
            return _reply(208, "blocked", False, pending=pending, result=out)
        results[name] = copy.deepcopy(out)
        pending["completedSteps"].append(name)
    return _complete(pending, results)


def _confirm_dajufashu(deep, pending, hooks):
    if pending.get("stage") == "load_state":
        waiting = _prepare_dajufashu(deep, pending, hooks)
        if waiting:
            return waiting
    if "lose_city" not in hooks:
        return _needs(pending, "lose_city")
    six, _ = _resolve(deep, "role_six_attrs")
    if six is UNDEFINED and "set_liu_wei_attrs" not in hooks:
        return _needs(pending, "set_liu_wei_attrs")
    cities = _cities(deep)
    saved = pending["payload"].setdefault("operations", {})
    operations = []
    for cid in pending["payload"].get("cityIds", []):
        if "city:%s" % cid in pending["completedSteps"]:
            continue
        city = next((c for c in cities if _eq(c.get("id"), cid)), None)
        if city is None:
            return _reply(153, "not_loaded", False, pending=pending, missing=["city[%s]" % cid])
        spec = saved.get(str(cid))
        if spec:
            roles = [next((r for r in _roles(deep) if _eq(r.get("id"), rid)), None) for rid in spec["oldRoleIds"]]
        else:
            roles = [_city_role(deep, city, k) for k in ("zhifu", "zongbing")]
        if any(r is None or "zhongcheng" not in r for r in roles):
            return _reply(153, "not_loaded", False, pending=pending, missing=["city[%s].officers.zhongcheng" % cid])
        if not spec:
            avg = math.floor(sum(_number(_attr(r, "zhongcheng", hooks)) for r in roles) / len(roles))
            spec = {"loyal": avg >= 85, "oldRoleIds": [r.get("id") for r in roles]}
            saved[str(cid)] = spec
        if spec["loyal"] and not isinstance(deep.get("UserInfoManager"), dict):
            return _reply(153, "not_loaded", False, pending=pending, missing=["UserInfoManager"])
        operations.append((city, roles, spec))
    for city, old_roles, spec in operations:
        cid = city["id"]
        loss_step = "loss:%s" % cid
        if loss_step not in pending["completedSteps"]:
            result = hooks["lose_city"](cid, pending["payload"]["countryId"], not spec["loyal"])
            if _failed(result):
                return _reply(153, "blocked", False, pending=pending, result=result)
            pending["completedSteps"].append(loss_step)
            # The original uses post-loss officers for its famous-role multiplier.
            now = [_city_role(deep, city, k) for k in ("zhifu", "zongbing")]
            spec["multiplier"] = 2 if any(r and _number(r.get("mingrenId", -1)) >= 0 for r in now) else 1
        if spec["loyal"]:
            mult = spec["multiplier"]
            soldier_step = "soldiers:%s" % cid
            if soldier_step not in pending["completedSteps"]:
                user = deep["UserInfoManager"]
                user["jundui"] = _number(user.get("jundui", 0)) + 100000 * mult
                pending["completedSteps"].append(soldier_step)
            attr_step = "attrs:%s" % cid
            if attr_step not in pending["completedSteps"]:
                if "set_liu_wei_attrs" in hooks:
                    result = hooks["set_liu_wei_attrs"](old_roles, 3 * mult)
                    if _failed(result):
                        return _reply(153, "blocked", False, pending=pending, result=result)
                else:
                    for role in old_roles:
                        for attr in six:
                            role[attr] = _number(role.get(attr, 0)) + 3 * mult
                pending["completedSteps"].append(attr_step)
        pending["completedSteps"].append("city:%s" % cid)
    return _complete(pending)


def confirm_pending(deep, pending_id, selection=None, hooks=None, rng=None):
    """Apply an explicit selection. Completed/cancelled requests never replay effects."""
    hooks = hooks or {}
    pending = _find_pending(deep, pending_id)
    if pending is None:
        return {"handled": False, "ok": False, "status": "not_found", "text": "没有此待处理请求"}
    op = pending["opcode"]
    if pending.get("status") in ("completed", "cancelled"):
        return _reply(op, "already_" + pending["status"], pending=pending)
    kind = pending["kind"]
    if kind == "auction_city":
        payload = pending["payload"]
        if pending.get("stage") == "load_countries":
            countries = _lingdi_country_ids(deep, hooks)
            if countries is UNDEFINED or countries is None:
                return _needs(pending, "get_lingdi_country_ids")
            payload["countryIds"] = list(countries)
            if len(countries) <= 3:
                return _complete(pending, [])
            pending["stage"] = "select"
        if selection is None:
            selection = payload.get("selection")
            if selection is None:
                return _reply(op, "pending", pending=pending)
        if not isinstance(selection, list) or any(not isinstance(r, dict) or "cityId" not in r or "countryId" not in r for r in selection):
            return _reply(op, "invalid_input", False, pending=pending, text="竞拍结果需要cityId/countryId数组")
        allowed = payload["cityIds"]
        if any(not any(_eq(r["cityId"], cid) for cid in allowed) for r in selection):
            return _reply(op, "invalid_input", False, pending=pending, text="竞拍结果包含非本次城市")
        if len({str(r["cityId"]) for r in selection}) != len(selection):
            return _reply(op, "invalid_input", False, pending=pending, text="竞拍结果城市重复")
        if "selection" in payload and payload["selection"] != selection:
            return _reply(op, "invalid_input", False, pending=pending, text="竞拍确认结果已固定")
        payload["selection"] = copy.deepcopy(selection)
        remaining = [r for r in selection if "city:%s" % r["cityId"] not in pending["completedSteps"]]
        if any(not _eq(r["countryId"], 1) for r in remaining) and "lose_city" not in hooks:
            return _needs(pending, "lose_city")
        switch = _constant("chengchi", hooks)
        if any(_eq(r["countryId"], 1) for r in remaining) and switch is UNDEFINED:
            return _needs(pending, "get_constant")
        for row in remaining:
            step = "city:%s" % row["cityId"]
            if _eq(row["countryId"], 1):
                if "set_trigger_switch" in hooks:
                    out = hooks["set_trigger_switch"](switch, 1, True)
                    if _failed(out):
                        return _reply(op, "blocked", False, pending=pending, result=out)
                else:
                    switches = deep.setdefault("triggerKaiGuan", {})
                    switches[str(switch)] = _number(_get(switches, switch, 0)) + 1
            else:
                out = hooks["lose_city"](row["cityId"], row["countryId"], False)
                if _failed(out):
                    return _reply(op, "blocked", False, pending=pending, result=out)
            pending["completedSteps"].append(step)
        return _complete(pending, selection)
    if kind == "initialize_nongjia_mitan":
        return _confirm_initializers(deep, pending, hooks)
    if kind == "yujia_qinzheng":
        gate = _yujia_gate(deep, hooks, pending)
        if gate:
            return gate
        if pending.get("stage") == "load_state":
            effect = hooks.get("card_value", lambda _: UNDEFINED)(2144)
            pending["stage"] = "resolve_tzgz" if effect is UNDEFINED else ("select_tzgz" if _truthy(effect) else "create_army")
        if "create_yujia_army" not in hooks:
            return _needs(pending, "create_yujia_army")
        # An explicit type=0 means the user chose the ordinary route. It is not
        # inferred from a missing card state or a cancelled dialog.
        if pending.get("stage") in ("resolve_tzgz", "select_tzgz"):
            if not isinstance(selection, dict) or "type" not in selection:
                return _reply(op, "invalid_input", False, pending=pending, text="请选择天子躬征选项")
            if _number(selection["type"]) > 0:
                if "apply_tzgz_choice" not in hooks:
                    return _needs(pending, "apply_tzgz_choice")
                if "tzgz" not in pending["completedSteps"]:
                    out = hooks["apply_tzgz_choice"](selection, pending["payload"])
                    if _failed(out):
                        return _reply(op, "blocked", False, pending=pending, result=out)
                    pending["completedSteps"].append("tzgz")
            pending["stage"] = "create_army"
        user = deep.get("UserInfoManager")
        if not isinstance(user, dict):
            return _reply(op, "not_loaded", False, pending=pending, missing=["UserInfoManager"])
        if _number(user.get("jundui", 0)) <= 0:
            return _reply(op, "blocked", False, pending=pending, text="在京士兵数量为0")
        spec = dict(pending["payload"], soldiers=user.get("jundui"), create_type=22)
        out = hooks["create_yujia_army"](spec)
        if not isinstance(out, dict) or not out.get("army") or out.get("ok") is False:
            return _reply(op, "blocked", False, pending=pending, result=out, text="军团创建尚未完成")
        user["yuJiaQinZheng"] = 1
        return _complete(pending, {"armyId": out["army"].get("id")})
    if kind == "dajufashu":
        return _confirm_dajufashu(deep, pending, hooks)
    if kind == "select_next_emperor":
        supplied = selection if isinstance(selection, dict) else {}
        payload = pending["payload"]
        if pending.get("stage") == "load_candidates":
            candidates = _successor_candidates(deep, hooks)
            if candidates is UNDEFINED:
                return _needs(pending, "get_successor_candidates")
            if not candidates:
                pending["kind"], pending["stage"] = "end_emperor", "end"
                return confirm_pending(deep, pending_id, hooks=hooks, rng=rng)
            payload["candidateIds"] = [r.get("id") for r in candidates]
            pending["stage"] = "select_heir"
        if pending.get("stage") == "select_heir":
            if selection is None:
                return _reply(op, "pending", pending=pending)
            role_id = supplied.get("role_id")
            if not any(_eq(role_id, rid) for rid in payload["candidateIds"]):
                return _reply(op, "invalid_input", False, pending=pending, text="请选择本次候选继承人")
            payload["selection"] = {"role_id": role_id}
            pending["stage"] = "confirm_heir"
        chosen = payload.setdefault("selection", {})
        if "role_id" in supplied and not _eq(chosen.get("role_id"), supplied["role_id"]):
            return _reply(op, "invalid_input", False, pending=pending, text="确认阶段的继承人已固定")
        if pending.get("stage") == "confirm_heir":
            if supplied.get("confirmed") is False:
                return cancel_pending(deep, pending_id, hooks)
            if supplied.get("confirmed") is not True:
                return _reply(op, "pending", pending=pending)
            chosen["confirmed"] = True
            pending["stage"] = "set_nianhao"
        if "nianhao" not in supplied:
            return _reply(op, "pending", pending=pending)
        if not isinstance(supplied["nianhao"], str) or not supplied["nianhao"].strip():
            return _reply(op, "invalid_input", False, pending=pending, text="请输入年号")
        chosen["nianhao"] = supplied["nianhao"]
        role_id = chosen["role_id"]
        role = next((r for r in _roles(deep) if _eq(r.get("id"), role_id)), None)
        if role is None:
            return _reply(op, "not_loaded", False, pending=pending, missing=["role[%s]" % role_id])
        if "select_next_emperor" not in hooks:
            return _needs(pending, "select_next_emperor")
        out = hooks["select_next_emperor"](role, copy.deepcopy(chosen))
        if _failed(out):
            return _reply(op, "blocked", False, pending=pending, result=out)
        return _complete(pending, {"roleId": role_id})
    if kind == "end_emperor":
        if "end_emperor" not in hooks:
            return _needs(pending, "end_emperor")
        out = hooks["end_emperor"]()
        if _failed(out):
            return _reply(op, "blocked", False, pending=pending, result=out)
        return _complete(pending, out)
    if kind == "select_culture":
        if not isinstance(selection, dict) or _number(selection.get("culture_id", -1)) < 0:
            return _reply(op, "invalid_input", False, pending=pending, text="请选择社会形态")
        if "select_culture" not in hooks:
            return _needs(pending, "select_culture")
        out = hooks["select_culture"](selection)
        if _failed(out):
            return _reply(op, "blocked", False, pending=pending, result=out)
        return _complete(pending, selection)
    return _reply(op, "invalid_state", False, pending=pending, text="未知待处理状态链")


def cancel_pending(deep, pending_id, hooks=None):
    hooks = hooks or {}
    pending = _find_pending(deep, pending_id)
    if pending is None:
        return {"handled": False, "ok": False, "status": "not_found", "text": "没有此待处理请求"}
    if pending.get("status") in ("completed", "cancelled"):
        return _reply(pending["opcode"], "already_" + pending["status"], pending=pending)
    if pending["kind"] == "select_next_emperor":
        # SettingNianHaoUI.cancelFunc is empty in the original. Retain the
        # request at this stage so the user may reopen and confirm a year name.
        if pending.get("stage") == "set_nianhao":
            return _reply(pending["opcode"], "pending", pending=pending)
        if pending.get("stage") == "confirm_heir":
            if "emperor_die" not in hooks:
                return _needs(pending, "emperor_die")
            out = hooks["emperor_die"]()
            if _failed(out):
                return _reply(pending["opcode"], "blocked", False, pending=pending, result=out)
    elif pending["kind"] in ("initialize_nongjia_mitan", "dajufashu"):
        return _reply(pending["opcode"], "not_cancellable", False, pending=pending,
                      text="该请求是已触发的管理器状态链")
    pending["status"] = "cancelled"
    return _reply(pending["opcode"], "cancelled", pending=pending)
