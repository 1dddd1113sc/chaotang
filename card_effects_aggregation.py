# -*- coding: utf-8 -*-
"""Original card-effect collection/combine/enhancement, without effect executors.

Evidence: game_raw/main.min.js SHA256
fadf4fc88aedc9015d5ea7351a3d416bd8aab222cdde303630f9ed4293401980.
Offsets and supported dependencies are recorded in the accompanying contract.
Only the supplied in-memory deep/ctx objects may change; no save I/O occurs.
"""
from __future__ import annotations

import copy
import functools
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
_UNDEFINED = object()
CARD_FIELDS = {"id": "1", "type": "2", "limit_type": "3", "start": "4",
               "end": "5", "times": "6", "pos": "7", "huihe": "8",
               "delay_huihe": "9", "end_flag": "10", "begin": "11",
               "init_start_flag": "12", "hide_pos": "13", "reset_num": "14",
               "extra_use_num": "15", "lian_xie": "16", "xct_num": "17"}
SKILL_FIELDS = {"table_id": "1", "role_id": "2", "level": "3", "dress": "4",
                "tianfu_num": "5", "dress0": "6"}


class UnsupportedAggregationDependency(NotImplementedError):
    """An original runtime dependency needs an explicit implementation/context."""


def _truth(value):
    if value is _UNDEFINED or value is None or value is False:
        return False
    if isinstance(value, (int, float)):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    return value != "" if isinstance(value, str) else True


def _number(value):
    if value is _UNDEFINED:
        return float("nan")
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return _number(_string(value))
    try:
        text = str(value).strip()
        if not text:
            return 0
        return int(text, 0) if re.match(r"^[+-]?0[xXbBoO]", text) else float(text)
    except (ValueError, TypeError):
        return float("nan")


def _string(value):
    if value is _UNDEFINED:
        return "undefined"
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, list):
        return ",".join("" if x is None or x is _UNDEFINED else _string(x) for x in value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        if value.is_integer():
            return str(int(value))
    return str(value)


def _eq(left, right):
    if left is None or left is _UNDEFINED:
        return right is None or right is _UNDEFINED
    if right is None or right is _UNDEFINED:
        return False
    if type(left) is type(right):
        return left == right
    if isinstance(left, (str, int, float, bool)) and isinstance(right, (str, int, float, bool)):
        return _number(left) == _number(right)
    return left is right


def _plus(left, right):
    if isinstance(left, str) or isinstance(right, str):
        return _string(left) + _string(right)
    return _number(left) + _number(right)


def _round(value):
    return math.floor(value + 0.5) if math.isfinite(value) else value


def _get(mapping, key, default=None):
    if not isinstance(mapping, dict):
        return default
    return mapping.get(str(key), mapping.get(key, default))


def _items(mapping):
    """Object enumeration: canonical array-index keys first, then insertion order."""
    if isinstance(mapping, list):
        return list(enumerate(mapping))
    if not isinstance(mapping, dict):
        return []
    def index(key):
        text = str(key)
        return int(text) if text.isdigit() and str(int(text)) == text and int(text) < 4294967295 else None
    numeric = sorted(((index(k), k, v) for k, v in mapping.items() if index(k) is not None))
    return [(k, v) for _, k, v in numeric] + [(k, v) for k, v in mapping.items() if index(k) is None]


@functools.lru_cache(maxsize=None)
def _load(name):
    with (ROOT / "tables" / (name + ".json")).open(encoding="utf-8") as stream:
        return json.load(stream)


def _table(name, ctx):
    overrides = (ctx or {}).get("tables", {})
    return overrides[name] if name in overrides else _load(name)


def _rows(table):
    return [row for _, row in _items(table) if isinstance(row, dict)]


def _row(name, key, ctx):
    table = _table(name, ctx)
    direct = _get(table, key)
    if isinstance(direct, dict) and _eq(direct.get("id", key), key):
        return direct
    return next((r for r in _rows(table) if _eq(r.get("id"), key)), None)


def _user(deep):
    return deep.get("UserInfoManager") or deep.get("InfoManager") or {}


def _storage(deep, kind):
    return _get((deep.get("storageData") or {}).get("saveData"), kind, {})


def _global(deep):
    records = [v for _, v in _items(_storage(deep, 29)) if isinstance(v, dict)]
    return records[0] if records else deep.get("globalData", {})


def _normalize(record, fields, uid=None):
    result = dict(record)
    for name, key in fields.items():
        if name not in result and key in record:
            result[name] = record[key]
    if uid is not None:
        result.setdefault("uid", _number(uid))
    return result


def card_records(deep, ctx=None):
    """Decoded SaveDataType.CARD (59), with optional explicit fixture carddatas."""
    if ctx is not None and "carddatas" in ctx:
        source = ctx["carddatas"]
    elif "carddatas" in (deep.get("cardManager") or {}):
        source = deep["cardManager"]["carddatas"]
    else:
        source = _storage(deep, 59)
    return [_normalize(v, CARD_FIELDS, k) for k, v in _items(source) if isinstance(v, dict)]


def card_table(deep, card, ctx=None):
    if isinstance(card.get("table"), dict):
        return card["table"]
    row = None
    for table_name in ("cd_card__zdyz", "cd_card__srzx", "cd_card__zglc", "cd_card__define"):
        row = next((r for r in _rows(_table(table_name, ctx))
                    if _eq(r.get("id"), card.get("id")) and _eq(r.get("type"), card.get("type"))), None)
        if row is not None:
            break
    if row is None:
        raise UnsupportedAggregationDependency(f"card table missing: {card.get('id')}/{card.get('type')}")
    if _eq(card.get("type"), 3):
        glob = _global(deep)
        ids = (ctx or {}).get("tianming_skill_ids", glob.get("18", glob.get("cardTianMingIds", [])))
        if ids:
            row = copy.deepcopy(row)
            for skill_id in ids:
                skill = _row("cd_defineModel__skill", skill_id, ctx)
                if skill is None:
                    raise UnsupportedAggregationDependency(f"TianMing skill table missing: {skill_id}")
                for field in ("otherAttr", "fightAttr", "itemAttr", "roles"):
                    row[field] = row.get(field, []) + skill.get(field, [])
    return row


def _using(card, now):
    if "isUsingCard" in card:
        return _truth(card["isUsingCard"])
    return _number(card.get("huihe") or -1) > _number(now)


def _active(card, now):
    if "isActiveCard" in card:
        return _truth(card["isActiveCard"])
    if _truth(card.get("start")):
        return _number(now) >= _number(card["start"]) and _number(card.get("end", _UNDEFINED)) > _number(now)
    return _using(card, now)


def using_cards(deep, card_types=None, ctx=None):
    types = [0, 1, 2, 3] if card_types is None else card_types
    cards = card_records(deep, ctx)
    if (ctx or {}).get("init_cards"):
        return [c for c in cards if _truth(c.get("start_flag", c.get("init_start_flag"))) or _truth(c.get("end_flag"))]
    return [c for c in cards if _active(c, _user(deep).get("huihe", 0)) and c.get("type") in types]


def _check888(deep, entry):
    if not entry:
        return None
    if _eq(entry[0], 888):
        return list(entry[2:]) if len(entry) > 1 and _eq(_user(deep).get("jubenId"), entry[1]) else None
    return list(entry)


def _adapt(ctype, entry):
    return bool(entry) and (ctype is None or _eq(ctype, entry[0]) or (_eq(entry[0], 888) and len(entry) > 2 and _eq(ctype, entry[2])))


def common_buff_entries(deep, ctype, ctx=None):
    result = []
    sources = (deep.get("zhuZuoData") or {}).get("commonBuffs") or {}
    for _, records in _items(sources):
        for record in records or []:
            delay, turns = record.get("delay"), record.get("huihe")
            if (delay is not None and not _eq(delay, 0)) or (turns is not None and not _number(turns) > 0):
                continue
            buff = _row("cd_tanfang__buff", record.get("id"), ctx)
            if buff:
                for entry in buff.get("effect", []):
                    if _adapt(ctype, entry):
                        checked = _check888(deep, entry)
                        if checked is not None:
                            result.append({"id": buff["id"], "type": "buff", "data": checked})
    return result


def model_buff_ids(deep, ctx=None):
    if ctx is not None and "model_buff_ids" in ctx:
        return list(ctx["model_buff_ids"])
    zhu = deep.get("zhuZuoData") or {}
    result = [r.get("skill") for r in (deep.get("tanFangMingRen") or {}).get("mingRenBuffData", [])]
    result += list((zhu.get("wuZiQiData") or {}).get("buffIds") or [])
    for _, record in _items(zhu.get("anShenBuNaoData") or {}):
        result += list(record.get("buffIds") or [])
    for table_id in (zhu.get("lianLianKanData") or {}).get("buffIds", []):
        row = _row("cd_zhuzuo__lianliankan", table_id, ctx)
        if row:
            result.append(row["buffId"])
    result += [r.get("buffId") for r in (zhu.get("qiDaoData") or {}).get("buffList", [])]
    result += list((deep.get("lilian") or {}).get("buffs") or [])
    for record in (zhu.get("fuShuiLiaoBingData") or {}).get("effect", []):
        row = _row("cd_zhuzuo__lingfu", record.get("id"), ctx)
        if row and _eq(row.get("type"), 1):
            delays, turns = record.get("buffDelay") or [], record.get("buffHuihe") or []
            for index, buff_id in enumerate(row.get("relation", [])):
                if index < len(delays) and _number(delays[index]) <= 0 and index < len(turns) and _number(turns[index]) > 0:
                    result.append(buff_id)
    result += list((deep.get("fightData") or {}).get("buff") or [])
    return result


def _armies(deep, ctx):
    if ctx is not None and "juntuan_list" in ctx:
        return ctx["juntuan_list"]
    user = deep.get("userjunTuan") or []
    country = user[1] if isinstance(user, list) and len(user) > 1 else _get(user, 1, {})
    return [r["data"] for _, r in _items((country or {}).get("junTuanMap")) if isinstance(r, dict) and isinstance(r.get("data"), dict)]


def _find_role(deep, role_id, ctx):
    callback = (ctx or {}).get("find_role")
    if callback:
        return callback(deep, role_id, ctx)
    roles = [r for _, r in _items((deep.get("roleManagr") or {}).get("dataMap")) if isinstance(r, dict)]
    roles += [r for _, r in _items(_user(deep).get("suicong")) if isinstance(r, dict)]
    return next((r for r in roles if _eq(r.get("id"), role_id)), None)


def _skill_sort(role):
    if "skill_sort" in role:
        return role["skill_sort"]
    fields = ("initzhili", "initzhengzhi", "initdaode", "initwuli", "inittongyu", "initmeili")
    if not all(field in role for field in fields):
        raise UnsupportedAggregationDependency("role.skill_sort requires original six init attributes or ctx['find_role']")
    values = [_number(role[field]) for field in fields]
    return 0 if sum(values[:3]) >= sum(values[3:]) else 1


def _execute(deep, ctype, values, params, factor, ctx):
    callback = (ctx or {}).get("execute")
    if callback is None:
        try:
            import card_effects
            callback = card_effects.execute
        except (ImportError, AttributeError) as exc:
            raise UnsupportedAggregationDependency(f"effect executor required: {ctype}, params={params!r}") from exc
    return callback(deep, ctype, list(values), params, factor, ctx)


def _value(deep, ctype, params=None, factor=None, ctx=None):
    if not _truth(_user(deep).get("uid")) or _row("cd_card__cfg", ctype, ctx) is None:
        return 0
    rows = collect_entries(deep, ctype, factor=factor, ctx=ctx)
    combined = combine_entries(deep, ctype, rows, params=params, factor=factor, ctx=ctx)
    return _execute(deep, ctype, combined[1:], params, factor, ctx) if combined and len(combined) > 1 else 0


def junshi_buff_entries(deep, ctype, ctx=None):
    all_tables = _rows(_table("cd_junshi__skill", ctx))
    if not any(_eq(ctype, row[0]) for table in all_tables for row in table.get("buff", []) if row):
        return []
    skills = [_normalize(record, SKILL_FIELDS, uid) for uid, record in _items(_storage(deep, 49)) if isinstance(record, dict)]
    if ctx is not None and "junshi_role_skills" in ctx:
        skills = ctx["junshi_role_skills"]
    result = []
    for army in _armies(deep, ctx):
        for slot, role_id in enumerate(army.get("roles", [])):
            role = _find_role(deep, role_id, ctx)
            for skill in skills:
                table = _row("cd_junshi__skill", skill.get("table_id"), ctx)
                if not table or not _eq(skill.get("role_id"), role_id) or (role and not _eq(table.get("sort"), _skill_sort(role))):
                    continue
                if not (_eq(table.get("type2"), 1) and _eq(table.get("sort"), slot) and _truth(skill.get("dress0" if slot == 0 else "dress"))):
                    continue
                level = skill.get("skill_lv")
                if level is None:
                    add = 0
                    if role:
                        skill_army = next((a for a in _armies(deep, ctx) if any(_eq(r, role_id) for r in a.get("roles", []))), None)
                        if skill_army is not None:
                            leader = skill_army.get("jiangling") or _find_role(deep, (skill_army.get("roles") or [None])[0], ctx)
                            attr_sign = next((i for i, r in enumerate(skill_army.get("roles", [])) if _eq(r, role_id)), -1)
                            add = _value(deep, 1729, factor={"role": leader, "role1": role, "attrSign": attr_sign, "chenziskill": {"id": table["id"]}}, ctx=ctx)
                    level = min(_number(skill.get("level") or 1) + _number(add), 20)
                if _eq(table.get("type"), 3):
                    values = skill.get("tianfu_num")
                else:
                    selected = next((r for r in table.get("effect", []) if _eq(r[0], level)), None)
                    if selected is None:
                        raise UnsupportedAggregationDependency(f"junshi skill effect missing: {table['id']} level {level}")
                    values = [selected[1]]
                if not isinstance(values, list):
                    raise UnsupportedAggregationDependency(f"junshi tianfu_num missing: {table['id']}")
                for entry in table.get("buff", []):
                    text = ";".join(_string(x) for x in entry)
                    for index, value in enumerate(values):
                        text = text.replace("{" + str(index) + "}", _string(value))
                    converted = []
                    for part in text.split(";"):
                        number = _number(part)
                        converted.append(part if math.isnan(number) else number)
                    result.append(converted)
    runtime = (ctx or {}).get("junshi_fight_buffs", (deep.get("cardRuntime") or {}).get("junshi_fight_buffs", []))
    result.extend(copy.deepcopy(runtime))
    return result


def _capital_buff(deep, ctx):
    if ctx is not None and "capital_buff" in ctx:
        return ctx["capital_buff"]
    capital = next((r for r in reversed(_user(deep).get("city_line") or []) if _eq(r.get("state"), 2)), None)
    if capital is None:
        return []
    city_map = deep.get("cityMap") or {}
    city = _get(city_map, capital.get("id"))
    if city is None:
        city = next((r for r in city_map if isinstance(r, dict) and _eq(r.get("id"), capital.get("id"))), None) if isinstance(city_map, list) else None
    if city is None:
        return []
    config = next((r for r in _rows(_table("cd_chunqiucard__cfg", ctx)) if r.get("flag") == "capital_name"), None)
    if config is None:
        raise UnsupportedAggregationDependency("capital_name constant missing")
    name = city.get("name")
    if name is None:
        raise UnsupportedAggregationDependency("capital city derived name requires ctx['capital_buff']")
    return [426, config.get("value", config.get("val")), name]


def other_buff_entries(deep, ctype, ctx=None):
    """Model -> JunShi -> capital -> zwlz -> GM; matching 888 header stays."""
    result = []
    for buff_id in model_buff_ids(deep, ctx):
        row = _row("cd_tanfang__buff", buff_id, ctx)
        if row:
            result.extend(list(entry) for entry in row.get("effect", []) if _adapt(ctype, entry))
    result.extend(list(entry) for entry in junshi_buff_entries(deep, ctype, ctx) if _adapt(ctype, entry))
    capital = _capital_buff(deep, ctx)
    if _adapt(ctype, capital):
        result.append(list(capital))
    if _eq(ctype, 398):
        result.extend([398, value] for value in _global(deep).get("353", _global(deep).get("zwlz_ids", [])))
    gm = (ctx or {}).get("gm_buffs", (deep.get("cardRuntime") or {}).get("gm_buffs", []))
    result.extend(list(entry) for entry in gm if _adapt(ctype, entry))
    return [entry for entry in result if not _eq(entry[0], 888) or (len(entry) > 1 and _eq(entry[1], _user(deep).get("jubenId")))]


def _long_entries(deep, ctype, card_types):
    result = []
    for entry in _get(deep.get("longTimeCardTypeData"), ctype, []):
        if (_eq(entry.get("id"), 211) and _eq(entry.get("type"), 2) and _eq(ctype, 198)) or (_eq(entry.get("id"), 122) and _eq(entry.get("type"), 2) and _eq(ctype, 160)):
            continue
        data = entry.get("data") or []
        if entry.get("type") in card_types and data and _eq(data[0], ctype):
            result.append(entry)
    return result


def _condition_context(factor, ctx):
    return (ctx or {}).get("condition_context", factor)


def _ce_amplify(deep, ctype, entry, factor, ctx):
    nested = dict(ctx or {})
    nested["condition_context"] = [0]  # Original isCeCardFuMianAdd's second argument.
    rows = collect_entries(deep, 193, factor=factor, ctx=nested)
    combined = combine_entries(deep, 193, rows, factor=factor, ctx=nested)
    if combined:
        percent = 0.01 * _number(combined[1] if len(combined) > 1 else _UNDEFINED)
        reverse = (_row("cd_card__cfg", ctype, ctx) or {}).get("reverseType")
        if _eq(reverse, 1):
            for index, value in enumerate(entry):
                if _number(value) < 0:
                    entry[index] = _round(_number(value) * (1 + percent))
        elif _eq(reverse, 2):
            selected = enhance_entry(deep, entry, factor=factor, ctx=ctx)
            if selected and len(selected) > 1 and _number(selected[1]) > 0:
                entry[1] = _round(_number(selected[1]) * (1 + percent))
    return entry


def collect_entries(deep, ctype, factor=None, ctx=None, card_types=None):
    """Return raw arrays in original order. Registration may extend longTimeCardTypeData.

    ctx['aggregation_state'] preserves the original ctype-only cache across calls;
    set its 'isCardCache' True after the original card_refresh invalidation event.
    ctx['init_cards'] selects start/end-flag cards and ignores card_types, as JS does.
    """
    types = [0, 1, 2, 3] if card_types is None else card_types
    state = (ctx or {}).get("aggregation_state")
    if state is not None and state.get("isCardCache"):
        state["isCardCache"] = False
        state["cardTypeObj"], state["card_log"] = {}, {}
    cache = state.setdefault("cardTypeObj", {}) if state is not None else {}
    base = _get(cache, ctype, _UNDEFINED)
    if base is _UNDEFINED:
        logged = []
        for card in using_cards(deep, types, ctx):
            table = card_table(deep, card, ctx)
            for raw in table.get("otherAttr", []):
                entry = _check888(deep, raw)
                if not entry or not _eq(entry[0], ctype):
                    continue
                if _eq(card.get("type"), 2):
                    entry = _ce_amplify(deep, ctype, entry, factor, ctx)
                record = {"id": card.get("id"), "type": card.get("type"), "data": entry}
                if ctype not in table.get("longTimeType", []):
                    logged.append(record)
                else:
                    saved = deep.setdefault("longTimeCardTypeData", {}).setdefault(str(ctype), [])
                    if not any(_eq(r.get("id"), table.get("id")) and _eq(r.get("type"), table.get("type")) for r in saved):
                        saved.append({"id": table.get("id"), "type": table.get("type"), "data": entry})
        logged.extend(common_buff_entries(deep, ctype, ctx))
        logged.extend(_long_entries(deep, ctype, types))
        base = [r["data"] for r in logged]
        if state is not None:
            cache[str(ctype)] = base
            state.setdefault("card_log", {})[str(ctype)] = logged
    return list(base) + other_buff_entries(deep, ctype, ctx)


def _is_used(deep, card, ctx):
    if "isUsedCard" in card:
        return _truth(card["isUsedCard"])
    if not _number(card.get("huihe") or -1) <= _number(_user(deep).get("huihe", 0)):
        return False
    use_times = card.get("use_times", _UNDEFINED)
    if use_times is _UNDEFINED:
        effect = _value(deep, 292, params=card.get("id"), factor={"cardTb": card}, ctx=ctx)
        use_times = _number(effect) + 1 - _number(card.get("times") or 0)
    return _number(use_times) <= 0


def _find_card(deep, card_id, card_type, ctx):
    return next((c for c in card_records(deep, ctx) if _eq(c.get("id"), card_id) and _eq(c.get("type"), card_type)), None)


def card_is_used(deep, cid, type, mode="now", ctx=None):
    """Original distinct card predicates; no implicit ownership-from-active inference.

    now: isNowUseCard / isUsingCard (not delayed isActiveCard).
    ever: isUseCard / isUsedCard, i.e. ended AND use_times <= 0.
    any: isUseCard OR isNowUseCard, used by the 999 enhancement condition.
    owned: ChouKaManager.myCardList OR persisted TEMP_CARD=56.
    """
    if mode == "owned":
        temporary = [_normalize(r, {"cardId": "1", "typeId": "2"})
                     for _, r in _items(_storage(deep, 56)) if isinstance(r, dict)]
        if any(_eq(r.get("cardId"), cid) and _eq(r.get("typeId"), type) for r in temporary):
            return True
        if ctx is not None and "myCardList" in ctx:
            source = ctx["myCardList"]
        else:
            runtime = deep.get("ChouKaManager") or deep.get("cardRuntime") or {}
            if "myCardList" not in runtime:
                raise UnsupportedAggregationDependency("owned-card predicate requires ctx['myCardList']; account inventory comes from S_CardBag, not deep carddatas")
            source = runtime["myCardList"]
        return any(_eq(r.get("cardId"), cid) and _eq(r.get("typeId"), type)
                   for _, r in _items(source) if isinstance(r, dict))
    card = _find_card(deep, cid, type, ctx)
    if mode not in ("now", "ever", "any", "active"):
        raise ValueError(f"unknown card predicate mode: {mode}")
    if card is None:
        return False
    if mode == "now":
        return _using(card, _user(deep).get("huihe", 0))
    if mode == "ever":
        return _is_used(deep, card, ctx)
    if mode == "active":
        return _active(card, _user(deep).get("huihe", 0))
    return _is_used(deep, card, ctx) or _using(card, _user(deep).get("huihe", 0))


def _target_use(deep, values, ctx):
    for index in range(0, len(values), 2):
        card = _find_card(deep, values[index], values[index + 1] if index + 1 < len(values) else None, ctx)
        if not card or not (_is_used(deep, card, ctx) or _using(card, _user(deep).get("huihe", 0))):
            return False
    return True


def _point_attr(deep, card_id, card_type, ctype, factor, ctx):
    card = _find_card(deep, card_id, card_type, ctx)
    if not card or not _using(card, _user(deep).get("huihe", 0)):
        return 0
    entries = list(card_table(deep, card, ctx).get("otherAttr", [])) + other_buff_entries(deep, ctype, ctx)
    for raw in entries:
        entry = _check888(deep, raw)
        if entry and _eq(entry[0], ctype):
            # isTargetCardTypeUse passes no 5th argument to getPointCardAttr.
            dynamic_ctx = dict(ctx or {})
            dynamic_ctx["dynamic_context"] = None
            selected = enhance_entry(deep, entry, factor=factor, ctx=dynamic_ctx)
            return _execute(deep, ctype, selected[1:], "cardFlag", _condition_context(factor, ctx), ctx) if selected else 0
    return 0


def _target_type(deep, values, factor, ctx):
    return any(_truth(_point_attr(deep, values[i], values[i + 1], values[i + 2], factor, ctx)) for i in range(0, len(values), 3))


def _target_long(deep, values, factor, ctx):
    for index in range(0, len(values), 3):
        card_id, card_type, ctype = values[index:index + 3]
        for entry in _get(deep.get("longTimeCardTypeData"), ctype, []):
            data = entry.get("data") or []
            if _eq(card_id, entry.get("id")) and _eq(card_type, entry.get("type")) and data and _eq(ctype, data[0]):
                return _execute(deep, ctype, data[1:], "cardFlag", _condition_context(factor, ctx), ctx)
    return False


def _active_type(deep, values, factor, ctx):
    ctype = values[0]
    length = int(_number(values[1]))
    return _execute(deep, ctype, values[2:length + 2], "cardFlag", _condition_context(factor, ctx), ctx)


def _counter_map(deep):
    record = _global(deep)
    counter = record.get("4", record.get("card_times_count"))
    return counter if isinstance(counter, dict) else {}


def dynamic_values(deep, entry, factor=None, ctx=None):
    """Use the shared original wrapper; keep aggregation's copied-entry contract."""
    import card_effects_dynamic as dynamic
    selected_factor = (ctx or {}).get("dynamic_context", factor)
    try:
        return dynamic.dynamic_values(deep, list(entry), selected_factor, ctx)
    except dynamic.UnsupportedDynamicDependency as exc:
        raise UnsupportedAggregationDependency(str(exc)) from exc


def enhance_entry(deep, entry, params=None, factor=None, ctx=None):
    """getZengQiangCardResult. params is API-compatible and not used as factor.

    Marker precedence and shared destructive split are deliberate original behavior.
    Use ctx['condition_context'] only for the original separate t argument;
    ctx['dynamic_context'] separately models the original a argument.
    """
    original = copy.deepcopy(list(entry))
    remaining = list(original)
    def split(marker):
        nonlocal remaining
        chunks = []
        while marker in remaining:
            position = remaining.index(marker)
            chunks.append(remaining[:position])
            remaining = remaining[position + 1:]
        chunks.append(remaining)
        return chunks
    families = [(marker, split(marker)) for marker in (999, 997, 996, 99500, 993)]
    output = remaining[1:]
    for marker, chunks in families:
        if len(chunks) <= 1:
            continue
        output = chunks[0][1:]
        for option in chunks[1:]:
            end = 0
            if marker == 999:
                end = 2 * int(_number(option[0])) + 1
                matched = _target_use(deep, option[1:end], ctx)
            elif marker in (997, 99500):
                end = 3 * int(_number(option[0])) + 1
                test = _target_type if marker == 997 else _target_long
                matched = test(deep, option[1:end], factor, ctx)
            elif marker == 996:
                end = int(_number(option[1])) + 2
                matched = _active_type(deep, option[:end], factor, ctx)
            else:
                matched, start = True, 1
                for _ in range(int(_number(option[0]))):
                    end = start + int(_number(option[start + 1])) + 2
                    values = dynamic_values(deep, option[start:end], factor=factor, ctx=ctx)
                    matched = _active_type(deep, values, factor, ctx)
                    if not _truth(matched):
                        break
                    start = end
            if _truth(matched):
                output = option[end:]
                break
        break
    output = [original[0] if original else None] + output
    if "*" in output:
        return None
    return dynamic_values(deep, output, factor=factor, ctx=ctx)


def combine_entries(deep, ctype, entries, params=None, factor=None, ctx=None):
    """Enhance in order, discard '*' rows, combine mode 1=add / 2=link.

    Empty combine selects the first row. Addition keeps JS coercion and NaN for
    overlong later rows, rather than silently truncating to the shorter array.
    """
    rows = []
    for entry in entries:
        data = entry.get("data") if isinstance(entry, dict) else entry
        selected = enhance_entry(deep, data, params=params, factor=factor, ctx=ctx)
        if selected is not None:
            rows.append(selected)
    cfg = _row("cd_card__cfg", ctype, ctx)
    if cfg is None:
        raise UnsupportedAggregationDependency(f"card cfg missing: {ctype}")
    rule = cfg.get("combine") or []
    result = rows[0] if rows else None
    if rule and len(rows) > 1:
        result = list(rows[0])
        mode = rule[0]
        start = rule[1] if len(rule) > 1 else 1
        if _eq(mode, 1):
            for row in rows[1:]:
                for index, value in enumerate(row):
                    if index >= _number(start):
                        while index >= len(result):
                            result.append(_UNDEFINED)
                        result[index] = _plus(result[index], _number(value))
        elif _eq(mode, 2):
            position = int(_number(start))
            for row in rows[1:]:
                result += row[position:]
    state = (ctx or {}).get("aggregation_state")
    if _eq(ctype, 895) and state is not None and _get(state.get("card_log"), 546, []):
        return []
    return result
