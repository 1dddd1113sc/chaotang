# -*- coding: utf-8 -*-
"""Bounded inventory managers rebuilt in Python from pinned original evidence.

No file I/O or core executor import. A caller owns in-memory archive serialization
and should reuse ctx['inventory_state'] for a continuous runtime lifecycle.
"""
from __future__ import annotations
from collections.abc import Mapping, MutableMapping
import math

RAW_SHA256 = 'fadf4fc88aedc9015d5ea7351a3d416bd8aab222cdde303630f9ed4293401980'
TYPES = frozenset((18, 76, 145, 610, 759))
REMAINING = {2: 'JianZhuMoudle.setBuildFinish@5143462: workers, slave losses, build rewards, Wscq, officer/events and five card hooks require full managers'}
SOURCE_OFFSETS = {2: 3536151, 18: 3538001, 76: 3545332, 145: 3557198, 610: 3647190, 759: 3675091}


class UnsupportedInventoryDependency(NotImplementedError):
    pass


class _Undefined:
    def __repr__(self):
        return 'JS_UNDEFINED'


UNDEFINED = _Undefined()


def _truth(value):
    if value is UNDEFINED or value is None or value is False:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not math.isnan(value)
    return not (isinstance(value, str) and value == '')


def _string(value):
    if value is UNDEFINED: return 'undefined'
    if value is None: return 'null'
    if value is True: return 'true'
    if value is False: return 'false'
    if isinstance(value, Mapping): return '[object Object]'
    if isinstance(value, (list, tuple)):
        return ','.join('' if v is None or v is UNDEFINED else _string(v) for v in value)
    if isinstance(value, float):
        if math.isnan(value): return 'NaN'
        if math.isinf(value): return 'Infinity' if value > 0 else '-Infinity'
        if value == 0: return '0'
        if value.is_integer(): return str(int(value))
    return str(value)


def _number(value):
    if value is UNDEFINED: return math.nan
    if value is None: return 0
    if isinstance(value, bool): return int(value)
    if isinstance(value, (int, float)): return value
    if isinstance(value, (list, tuple, Mapping)): return _number(_string(value))
    if isinstance(value, str):
        text = value.strip()
        if not text: return 0
        try:
            if text.startswith(('0x', '0X', '0b', '0B', '0o', '0O')): return int(text, 0)
            return float(text)
        except ValueError: return math.nan
    return math.nan


def _actual_key(obj, key):
    text = _string(key)
    if text in obj: return text
    for old in obj:
        if _string(old) == text: return old
    return text


def _get(obj, key):
    return obj.get(_actual_key(obj, key), UNDEFINED)


def _put(obj, key, value):
    obj[_actual_key(obj, key)] = value


def _mutable(value, label):
    if not isinstance(value, MutableMapping):
        raise UnsupportedInventoryDependency(label + ' requires a mutable mapping')
    return value


def _ordered_items(obj):
    numeric = []; other = []
    for pos, (key, value) in enumerate(obj.items()):
        text = _string(key)
        try:
            n = int(text); is_index = str(n) == text and 0 <= n < 4294967295
        except ValueError:
            is_index = False
        if is_index: numeric.append((n, pos, key, value))
        else: other.append((key, value))
    return [(key, value) for _, _, key, value in sorted(numeric)] + other


def _provider(ctx, name, deep):
    if name not in ctx: return UNDEFINED
    value = ctx[name]
    return value(deep, ctx) if callable(value) else value


def _path_mapping(deep, root, field=None, create=False):
    _mutable(deep, 'deep')
    value = deep.get(root, UNDEFINED)
    if value is not UNDEFINED: _mutable(value, root)
    if field is not None and value is not UNDEFINED:
        child = value.get(field, UNDEFINED)
        if child is not UNDEFINED: _mutable(child, root + '.' + field)
    else:
        child = UNDEFINED
    if not create: return value if field is None else child
    if value is UNDEFINED: value = {}; deep[root] = value
    if field is None: return value
    if child is UNDEFINED: child = {}; value[field] = child
    return child


def _storage(deep, create=False):
    storage = _path_mapping(deep, 'storageData')
    if storage is not UNDEFINED:
        for name in ('saveData', 'uidData'):
            if name in storage: _mutable(storage[name], 'storageData.' + name)
    if not create:
        return storage
    storage = _path_mapping(deep, 'storageData', create=True)
    storage.setdefault('saveData', {}); storage.setdefault('uidData', {})
    return storage


def _slot(deep, kind, create=False):
    storage = _storage(deep)
    saves = storage.get('saveData', {}) if storage is not UNDEFINED else {}
    value = _get(saves, kind)
    if value is not UNDEFINED: _mutable(value, 'storageData.saveData.' + str(kind))
    if not create: return value
    storage = _storage(deep, True); saves = storage['saveData']
    if value is UNDEFINED: value = {}; _put(saves, kind, value)
    return value


def _state(ctx):
    state = ctx.setdefault('inventory_state', {})
    _mutable(state, 'ctx.inventory_state')
    registries = state.setdefault('registries', {})
    return _mutable(registries, 'ctx.inventory_state.registries')


def _registry(deep, kind, ctx, validate=None):
    registries = _state(ctx); key = str(kind)
    if key not in registries:
        slot = _slot(deep, kind)
        records = []; staged = {}
        if slot is not UNDEFINED:
            # SaveData.readData creates each class(false), then assigns uid=+key.
            # The setter writes to the numeric destination, which can alias '01'.
            for original_uid, _ in _ordered_items(slot):
                uid = _number(original_uid)
                if isinstance(uid, float) and math.isfinite(uid) and uid.is_integer(): uid = int(uid)
                destination = _string(uid)
                if destination not in staged:
                    record = _get(slot, uid)
                    if _truth(record): _mutable(record, 'native ' + key + ' record ' + destination)
                    else: record = {}
                    staged[destination] = (uid, record)
                records.append(staged[destination][1])
            if validate is not None: validate(records)
            for uid, record in staged.values():
                _put(slot, uid, record); _put(record, 'uid', uid)
        registries[key] = records
    result = registries[key]
    if not isinstance(result, list):
        raise UnsupportedInventoryDependency('runtime registry must be a list')
    return result


def _allocate(deep, kind, ctx):
    # Validate existing structures before reproducing SaveDataBase constructor.
    registry = _registry(deep, kind, ctx)
    storage = _storage(deep)
    uiddata = storage.get('uidData', {}) if storage is not UNDEFINED else {}
    old = _get(uiddata, kind); current = old if _truth(old) else 0
    uid = _number(current) + 1
    if isinstance(uid, float) and math.isfinite(uid) and uid.is_integer(): uid = int(uid)
    slot = _slot(deep, kind)
    record = _get(slot, uid) if slot is not UNDEFINED else UNDEFINED
    if _truth(record): _mutable(record, 'allocated native record')
    storage = _storage(deep, True); _put(storage['uidData'], kind, uid)
    slot = _slot(deep, kind, True)
    if not _truth(record): record = {}; _put(slot, uid, record)
    _put(record, 'uid', uid)
    registry.append(record)
    return record


def temporary_cards(deep, ctx=None):
    """Runtime TEMP_CARD56 records, preserving duplicate constructor registration."""
    ctx = ctx if ctx is not None else {}
    return list(_registry(deep, 56, ctx))


def append_temporary_card(deep, card_id, type_id=UNDEFINED, ctx=None):
    ctx = ctx if ctx is not None else {}
    record = _allocate(deep, 56, ctx)
    _put(record, '1', card_id); _put(record, '2', type_id)
    return None


def set_palace_name(deep, key, value=UNDEFINED, ctx=None):
    ctx = ctx if ctx is not None else {}
    def validate(records):
        if records:
            current = _get(records[0], '101')
            if _truth(current): _mutable(current, 'GLOBAL29.palace_enter_name')
    registry = _registry(deep, 29, ctx, validate)
    if registry:
        record = registry[0]; names = _get(record, '101')
        if _truth(names): _mutable(names, 'GLOBAL29.palace_enter_name')
    else:
        record = None; names = UNDEFINED
    if record is None: record = _allocate(deep, 29, ctx)
    if not _truth(names): names = {}; _put(record, '101', names)
    _put(names, key, value)
    return None


def _pills(deep, ctx):
    result = _provider(ctx, 'dan_yao_map', deep)
    if result is UNDEFINED:
        manager = deep.get('ItemManager', UNDEFINED)
        if isinstance(manager, Mapping): result = manager.get('danYaoMap', UNDEFINED)
    if not isinstance(result, list):
        raise UnsupportedInventoryDependency('danYaoMap requires known ItemManager lifecycle or ctx.dan_yao_map')
    return result


def load_dan_yao_map(deep, source, table):
    """Archive import branch: keep only IDs with a truthy table row, preserving order."""
    if not _truth(source): return None
    if not isinstance(source, list) or not isinstance(table, (Mapping, list, tuple)):
        raise UnsupportedInventoryDependency('danYaoMap load requires list and table')
    manager = _path_mapping(deep, 'ItemManager')
    result = []
    for ident in source:
        if isinstance(table, Mapping): row = _get(table, ident)
        else:
            key = _string(ident)
            try: index = int(key); row = table[index] if str(index) == key and 0 <= index < len(table) else UNDEFINED
            except (ValueError, TypeError): row = UNDEFINED
        if _truth(row): result.append(ident)
    manager = _path_mapping(deep, 'ItemManager', create=True)
    manager['danYaoMap'] = result
    return result


def _weifen(deep, ctx, create=True):
    result = _provider(ctx, 'define_wei_fen', deep)
    if result is not UNDEFINED: return _mutable(result, 'ctx.define_wei_fen')
    return _path_mapping(deep, 'roleManagr', 'defineWeiFen', create)


def load_define_wei_fen(deep, source):
    """Original legacy array import and direct-object aliasing, without a clone."""
    if not _truth(source): return None
    if isinstance(source, list): result = {str(i): {'name': value} for i, value in enumerate(source)}
    else: result = _mutable(source, 'defineWeiFen load')
    manager = _path_mapping(deep, 'roleManagr', create=True)
    manager['defineWeiFen'] = result
    return result


def wei_fen_num(deep, key, ctx=None):
    ctx = ctx if ctx is not None else {}
    values = _weifen(deep, ctx, False)
    if values is UNDEFINED: return 0
    row = _get(values, key)
    number = _get(row, 'num') if isinstance(row, Mapping) else UNDEFINED
    return number if _truth(number) else 0


def _family_location(role):
    role = _mutable(role, 'family target role')
    if 'role_data' in role:
        return _mutable(role['role_data'], 'role.role_data'), '177'
    if _truth(_get(role, '-1')):
        return role, '177'
    return role, 'zuPu'


def ensure_family_id(deep, role, ctx=None):
    ctx = ctx if ctx is not None else {}
    if role is None or role is UNDEFINED: return 0
    container, key = _family_location(role)
    family = _get(container, key); initialize = not _truth(family)
    if initialize: family = {'id': -1, 'relationId': -1}
    _mutable(family, 'role.zuPu')
    allocate = _number(_get(family, 'id')) < 0
    lock = UNDEFINED
    if allocate:
        lock = _provider(ctx, 'event_lock_map', deep)
        if lock is not UNDEFINED: _mutable(lock, 'ctx.event_lock_map')
        else: lock = _path_mapping(deep, 'EventLockMap')
    if initialize: _put(container, key, family)
    if allocate:
        if lock is UNDEFINED: lock = _path_mapping(deep, 'EventLockMap', create=True)
        old = _get(lock, 'zuPuId')
        # LOCK_DATA construction supplies 0 when the archive omitted this field.
        if old is UNDEFINED: old = 0
        next_value = _number(old) + 1
        if isinstance(next_value, float) and math.isfinite(next_value) and next_value.is_integer(): next_value = int(next_value)
        _put(lock, 'zuPuId', next_value)
        _put(family, 'id', old)
    return None


def execute(deep, ctype, values, params=None, factor=None, ctx=None):
    """Execute selected effects only; no delegate-only completion routes."""
    try: kind = int(ctype)
    except (TypeError, ValueError): raise UnsupportedInventoryDependency('invalid inventory effect type: ' + str(ctype))
    if kind not in TYPES:
        detail = REMAINING.get(kind, 'outside selected inventory family')
        raise UnsupportedInventoryDependency(str(kind) + ': ' + detail)
    if not isinstance(values, (list, tuple)):
        raise UnsupportedInventoryDependency('inventory effect values require an ordered sequence')
    ctx = ctx if ctx is not None else {}
    if kind == 759: return ensure_family_id(deep, params, ctx)
    if not values: return None
    at = lambda i: values[i] if i < len(values) else UNDEFINED
    if kind == 18:
        _pills(deep, ctx).extend(values)
    elif kind == 76:
        for i in range(0, len(values), 2): set_palace_name(deep, at(i), at(i + 1), ctx)
    elif kind == 145:
        for i in range(0, len(values), 2): append_temporary_card(deep, at(i), at(i + 1), ctx)
    elif kind == 610:
        entries = _weifen(deep, ctx)
        for i in range(0, len(values), 2): _put(entries, at(i), {'name': at(i + 1), 'num': 0})
    return None
