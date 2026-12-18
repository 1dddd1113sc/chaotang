# -*- coding: utf-8 -*-
"""Bounded Python world queries; original JavaScript is verification evidence only.

Only the supplied in-memory state/providers are used. Country UIDs and persistence
are owned by create_country_save_data; this module never invents record IDs.
Evidence: tmp/full-replica-cardfx/estate-country-evidence.json.
"""
from __future__ import annotations

from collections.abc import Mapping, MutableMapping
import math

RAW_SHA256 = "fadf4fc88aedc9015d5ea7351a3d416bd8aab222cdde303630f9ed4293401980"
SOURCE_OFFSETS = {
    "getAllCity": 12117835,
    "getCountryCitys": 12119566,
    "findCountryData": 2945957,
    "createCountrySaveData": 2945643,
    "getAllCountryLingDi": 12119672,
    "getCountryLingDiById": 12119467,
    "Dictionary": 1932037,
    "CountryDataBase.id": 1444253,
    "getHuangZhuangData": 11933746,
    "setHuangZhuangData": 11933824,
    "huangZhuangAttrLimitAdd": 11938738,
}


class UnsupportedWorldDependency(NotImplementedError):
    """A partial archive/provider does not establish an original world operation."""


class _Undefined:
    def __repr__(self):
        return "JS_UNDEFINED"


UNDEFINED = _Undefined()


def _truth(value):
    if value is UNDEFINED or value is None or value is False:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not math.isnan(value)
    return not (isinstance(value, str) and value == "")


def _number(value):
    if value is UNDEFINED:
        return math.nan
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (list, tuple, Mapping)):
        return _number(_string(value))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            if text.startswith(("0x", "0X", "0b", "0B", "0o", "0O")):
                return int(text, 0)
            return float(text)
        except ValueError:
            return math.nan
    return math.nan


def _string(value):
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (list, tuple)):
        return ",".join("" if x is None or x is UNDEFINED else _string(x) for x in value)
    if isinstance(value, Mapping):
        return "[object Object]"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        if value == 0:
            return "0"
        if value.is_integer():
            return str(int(value))
    return str(value)


def _is_object(value):
    return isinstance(value, (Mapping, list, tuple))


def strict_equal(a, b):
    """JS === / Array.indexOf equality for JSON values and object identity."""
    if a is UNDEFINED or b is UNDEFINED:
        return a is b
    if _is_object(a) or _is_object(b):
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b  # NaN intentionally does not match itself.
    return type(a) is type(b) and a == b


def loose_equal(a, b):
    """JS == for decoded scalar IDs plus ordinary JSON ToPrimitive values."""
    if (a is UNDEFINED or a is None) and (b is UNDEFINED or b is None):
        return True
    if a is UNDEFINED or a is None or b is UNDEFINED or b is None:
        return False
    if _is_object(a) and _is_object(b):
        return a is b
    if _is_object(a):
        return loose_equal(_string(a), b)
    if _is_object(b):
        return loose_equal(a, _string(b))
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, (int, float, bool)) or isinstance(b, (int, float, bool)):
        return _number(a) == _number(b)
    return strict_equal(a, b)


def _add(a, b):
    if _is_object(a):
        a = _string(a)
    if _is_object(b):
        b = _string(b)
    if isinstance(a, str) or isinstance(b, str):
        return _string(a) + _string(b)
    return _number(a) + _number(b)


def _field(obj, key):
    if key in obj:
        return obj[key]
    text = str(key)
    if text in obj:
        return obj[text]
    return UNDEFINED


def _js_values(value, label):
    if isinstance(value, Mapping):
        # JS own-property enumeration: canonical uint32 keys first, then strings.
        numeric = []
        others = []
        for pos, (key, row) in enumerate(value.items()):
            text = _string(key)
            try:
                number = int(text)
                integer_key = str(number) == text and 0 <= number < 4294967295
            except (TypeError, ValueError):
                integer_key = False
            if integer_key:
                numeric.append((number, pos, row))
            else:
                others.append(row)
        return [x[2] for x in sorted(numeric)] + others
    if isinstance(value, (list, tuple)):
        return list(value)
    raise UnsupportedWorldDependency(f"{label} requires an ordered sequence or mapping")


def _records(value, label):
    result = []
    for row in _js_values(value, label):
        if not _truth(row):
            continue
        if not isinstance(row, Mapping):
            raise UnsupportedWorldDependency(f"{label} contains a non-record truthy row")
        result.append(row)
    return result


def _provider(ctx, names, deep):
    for name in names:
        if name in ctx:
            value = ctx[name]
            return value(deep, ctx) if callable(value) else value
    return UNDEFINED


def _cities(deep, ctx):
    source = _provider(ctx, ("cities",), deep)
    if source is UNDEFINED:
        source = deep.get("cityMap", UNDEFINED)
    if source is UNDEFINED:
        raise UnsupportedWorldDependency("world cities require deep.cityMap or ctx.cities")
    return _records(source, "cities")


def _saved_countries(deep, ctx):
    source = _provider(ctx, ("country_save_datas",), deep)
    if source is not UNDEFINED:
        return [(row, _field(row, "id")) for row in _records(source, "country_save_datas")]
    storage = deep.get("storageData", UNDEFINED)
    if not isinstance(storage, Mapping) or "saveData" not in storage:
        raise UnsupportedWorldDependency("country registry requires storageData.saveData or ctx.country_save_datas")
    saves = storage["saveData"]
    if not isinstance(saves, Mapping):
        raise UnsupportedWorldDependency("storageData.saveData requires a mapping")
    # SaveData.getSaveDataClazz(COUNTRY) returns [] when the type has no records.
    source = saves.get("28", saves.get(28, {}))
    return [(row, _field(row, "1")) for row in _records(source, "COUNTRY28")]


def _map_countries(deep, ctx):
    source = _provider(ctx, ("map_countries", "countries"), deep)
    if source is UNDEFINED:
        source = deep.get("shiLiMap", UNDEFINED)
    if source is UNDEFINED:
        raise UnsupportedWorldDependency("map countries require deep.shiLiMap or ctx.map_countries")
    return _records(source, "map countries")


def _first_saved(records, cid):
    for row, ident in records:
        if loose_equal(ident, cid):
            return row
    return UNDEFINED


def _plan_resolutions(deep, cids, ctx):
    """Resolve all dependencies/shape checks before any create callback is called.

    Provisional IDs emulate records registered earlier in the original traversal.
    Each result is (saved row, None) or (UNDEFINED, planned creation index), or
    (UNDEFINED, None) for an orphan. A loose equality alias reuses its first plan.
    """
    if not cids:
        return [], []
    saved = _saved_countries(deep, ctx)
    maps = None
    pending = []
    resolutions = []
    for cid in cids:
        row = _first_saved(saved, cid)
        if row is not UNDEFINED:
            resolutions.append((row, None))
            continue
        # A previous new CountryData already has exactly its original first cid.
        prior = next((i for i, ident in enumerate(pending) if loose_equal(ident, cid)), None)
        if prior is not None:
            resolutions.append((UNDEFINED, prior))
            continue
        if maps is None:
            maps = _map_countries(deep, ctx)
        match = next((row for row in maps if loose_equal(_field(row, "id"), cid)), UNDEFINED)
        if match is UNDEFINED:
            resolutions.append((UNDEFINED, None))
        else:
            pending.append(cid)
            resolutions.append((UNDEFINED, len(pending) - 1))
    if pending:
        if not callable(ctx.get("create_country_save_data")):
            raise UnsupportedWorldDependency(
                "map-only country requires ctx.create_country_save_data(deep,cid,ctx); source offset=2945643")
        preflight = ctx.get("preflight_country_creations")
        if preflight is not None and not callable(preflight):
            raise UnsupportedWorldDependency("ctx.preflight_country_creations must be callable")
        if preflight is not None:
            preflight(deep, list(pending), ctx)
    return resolutions, pending


def _materialize(deep, pending, ctx):
    created = []
    for cid in pending:
        row = ctx["create_country_save_data"](deep, cid, ctx)
        if not _truth(row) or not isinstance(row, Mapping):
            raise UnsupportedWorldDependency("create_country_save_data must return a truthy country record")
        ident = _field(row, "id")
        if ident is UNDEFINED:
            ident = _field(row, "1")
        if not strict_equal(ident, cid):
            raise UnsupportedWorldDependency("created country record must preserve the original cid value/type")
        created.append(row)
    return created


def find_country_data(deep, cid, ctx=None):
    """Find-first COUNTRY28 raw1 == cid, else map-row id == cid and create."""
    ctx = {} if ctx is None else ctx
    resolutions, pending = _plan_resolutions(deep, [cid], ctx)
    created = _materialize(deep, pending, ctx)
    row, index = resolutions[0]
    return created[index] if index is not None else None if row is UNDEFINED else row


def get_country_cities(deep, cid, ctx=None):
    """MapManager.getCountryCitys: loose owner comparison, no country gate."""
    ctx = {} if ctx is None else ctx
    return [row for row in _cities(deep, ctx) if loose_equal(_field(row, "guishu"), cid)]


def country_land_groups(deep, ctx=None):
    """Ordered (strict original owner key, original city objects) pairs."""
    ctx = {} if ctx is None else ctx
    cities = _cities(deep, ctx)  # Validate every city before any persistence call.
    resolutions, pending = _plan_resolutions(deep, [_field(c, "guishu") for c in cities], ctx)
    created = _materialize(deep, pending, ctx)
    groups = []
    for city, (saved, index) in zip(cities, resolutions):
        country = created[index] if index is not None else saved
        if country is UNDEFINED:
            continue
        key = _field(city, "guishu")
        group = next((item for item in groups if strict_equal(item[0], key)), None)
        if group is None:
            group = (key, [])
            groups.append(group)
        group[1].append(city)
    return groups


def get_country_land_cities(deep, cid, ctx=None):
    """Query the strict Dictionary group; city order and duplicates survive."""
    for key, rows in country_land_groups(deep, ctx):
        if strict_equal(key, cid):
            return list(rows)
    return []


def country_land_ids(deep, cid, ctx=None):
    """MapManager.getCountryLingDiById as IDs, rebuilding all groups per call."""
    return [_field(row, "id") for row in get_country_land_cities(deep, cid, ctx)]


def _estate_record(deep, ctx, write=False):
    explicit = _provider(ctx, ("huangZhuangData",), deep)
    if explicit is not UNDEFINED:
        if not isinstance(explicit, Mapping) or write and not isinstance(explicit, MutableMapping):
            raise UnsupportedWorldDependency("ctx.huangZhuangData requires a mutable object for writes")
        return explicit
    zhu = deep.get("zhuZuoData", UNDEFINED)
    if isinstance(zhu, Mapping) and "huangZhuangData" in zhu:
        record = zhu["huangZhuangData"]
        if _truth(record):
            if not isinstance(record, Mapping) or write and not isinstance(record, MutableMapping):
                raise UnsupportedWorldDependency("canonical huangZhuangData requires an object")
            return record
        # readData's falsy record default wins over any noncanonical alias.
        if not write:
            return {"level": 1, "money": 0}
    elif "huangZhuangData" in deep:
        record = deep["huangZhuangData"]
        if _truth(record):
            if not isinstance(record, Mapping) or write and not isinstance(record, MutableMapping):
                raise UnsupportedWorldDependency("alias huangZhuangData requires an object")
            return record
    if not write:
        return {"level": 1, "money": 0}
    if zhu is UNDEFINED or not _truth(zhu):
        zhu = {}
        deep["zhuZuoData"] = zhu
    if not isinstance(zhu, MutableMapping):
        raise UnsupportedWorldDependency("zhuZuoData requires a mutable object for estate writes")
    record = {"level": 1, "money": 0}
    zhu["huangZhuangData"] = record
    return record


def estate_value(deep, key, ctx=None):
    record = _estate_record(deep, {} if ctx is None else ctx)
    value = _field(record, key)
    return value if _truth(value) else 0


def set_estate_value(deep, key, value, add=True, ctx=None):
    ctx = {} if ctx is None else ctx
    record = _estate_record(deep, ctx, write=True)
    old = _field(record, key)
    old = old if _truth(old) else 0
    record[key] = _add(old, value) if _truth(add) else value


def estate_limit_adjustment(deep, ctx=None):
    # Keep integer-valued JSON outputs compact while preserving JavaScript -0.
    value = _number(estate_value(deep, "qinZhanTimes", ctx))
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return -value
        if value == 0:
            return -0.0
        if value.is_integer():
            return -int(value)
    if value == 0:
        return -0.0
    return -value
