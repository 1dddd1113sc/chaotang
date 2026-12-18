# -*- coding: utf-8 -*-
"""Production wiring: cardfx value/world getters backed by real save state.

Each getter is a faithful port of its original helper (evidence: game_raw/main.min.js,
SHA256 fadf4fc8...). Card chains route through card_effects._apply_card so nested
ctype evaluation re-enters the same ctx. Unsupported state surfaces as
UnsupportedValueDependency so plotevent records it in mechanism_reports.
"""
from __future__ import annotations
import math

import card_effects as fx
import card_effects_world as world
from card_effects_values import UNDEFINED as U, UnsupportedValueDependency, equal, number, truth, get, string


GROWTH = ('chengzhen', 'nongye', 'shangye', 'kuangye')
COMPARE_EQ, COMPARE_NE = 0, 2


def _dep(reason):
    raise UnsupportedValueDependency(reason)


def _user_info(deep):
    return deep.get('UserInfoManager') or {}


def _storage(deep):
    return (deep.get('storageData') or {}).get('saveData') or {}


def _uid_next(deep, kind):
    storage = deep.setdefault('storageData', {})
    saves = storage.setdefault('saveData', {})
    uiddata = storage.setdefault('uidData', {})
    raw = saves.get(str(kind)) if str(kind) in saves else saves.get(kind)
    slot = raw if isinstance(raw, dict) else None
    current = uiddata.get(str(kind), 0)
    try:
        current = int(number(current))
    except Exception:
        current = 0
    nxt = current + 1
    uiddata[str(kind)] = nxt
    return nxt, slot


def _create_country_save_data(deep, cid, ctx=None):
    """createCountrySaveData: fresh COUNTRY28 record with the next save uid."""
    slot = _storage(deep).setdefault('28', {})
    uid, _ = _uid_next(deep, 28)
    record = {'1': cid, 'uid': uid}
    slot[str(uid)] = record
    return record


def _cities(deep):
    return fx.cities(deep)


def _city_data(deep, cid):
    return next((c for c in _cities(deep) if equal((c or {}).get('id'), cid)), None)


def _city_table(deep):
    city_type = (_user_info(deep).get('cityType')) or 'normal'
    try:
        rows = fx._table('cd_card_city__' + str(city_type))
    except Exception:
        return []
    return [r for r in fx._rows(rows) if truth(r)]


def _city_table_item(deep, cid):
    return next((r for r in _city_table(deep) if equal((r or {}).get('id'), cid)), None)


def _country_by_id(deep, cid, ctx):
    return world.find_country_data(deep, cid, ctx)


def _transform_object_direct_value(obj, path, sep='#'):
    if obj is None or obj is U:
        return U
    parts = str(path).split(sep)
    cur = obj
    for part in parts:
        if cur is None or cur is U:
            return U
        cur = get(cur, part)
        if cur is U:
            return U
    return cur


def attach_production_ctx(deep, ctx):
    """Inject production getters into ctx (setdefault) and return ctx."""
    ctx = fx.context_of(ctx)

    def _call_card(ctx, ctype, params=None, factor=None):
        """cardToOtherAttrUpdate entry: route through the shared ctx callback."""
        return fx._apply_card(deep, ctype, params, factor, ctx)
    ctx.setdefault('create_country_save_data',
                   lambda d, cid, c: _create_country_save_data(d, cid, c))

    def get_city_data(cid):
        return _city_data(deep, cid)

    def get_city_table_item(cid):
        return _city_table_item(deep, cid)

    def get_country_by_id(cid):
        # 原版 MapManager.getCountryById：读地图势力行（capital/initCity/_wenhua
        # 在 shiLiMap 行上），区别于 CountryManager.findCountryData 的存档优先。
        return next((r for r in (deep.get('shiLiMap') or [])
                     if truth(r) and equal((r or {}).get('id'), cid)), None)

    def get_country_lingdi_by_id(cid):
        try:
            return world.get_country_land_cities(deep, cid, ctx)
        except world.UnsupportedWorldDependency:
            return []

    def get_all_country():
        return [r for r in (deep.get('shiLiMap') or []) if truth(r)]

    def get_zouzhe_by_id(zid):
        slot = _storage(deep).get('44') or {}
        rows = [r for r in slot.values() if isinstance(r, dict)]
        return next((r for r in rows if equal(get(r, '1'), zid)), None)

    # City 原型 getter 族：存档落 `_minxin`/`_zhian` 等下划线原名，读取入口用
    # 无前缀名（原版 City.prototype.minxin get → this._minxin）。buildCityAttrAdd
    # 与 cityDataUpdate 写入时同样走原型 setter 落到 _ 前缀，离线镜像已带 _ 原名。
    _CITY_GETTER_ALIAS = {
        'minxin': '_minxin', 'zhian': '_zhian', 'wending': '_wending',
        'jundui': '_jundui', 'zhuangding': '_zhuangding', 'renkou': '_renkou',
        'nongye': '_nongye', 'shangye': '_shangye', 'kuangye': '_kuangye',
        'chengzhen': '_chengzhen',
    }

    def get_city_attr_value(city_or_id, attr):
        import card_effects_attributes as attributes
        city = _city_data(deep, city_or_id) if isinstance(city_or_id, (int, float)) and not isinstance(city_or_id, bool) else city_or_id
        if not isinstance(city, dict):
            return U
        if get(city, 'id') is U:
            return get(city, attr)
        target = attr
        if isinstance(attr, str) and '#' not in attr:
            alias = _CITY_GETTER_ALIAS.get(attr)
            if alias and get(city, attr) is U and get(city, alias) is not U:
                target = alias
        return attributes.city_read(deep, city, target, ctx)

    def _juntuan_rows():
        ujt = deep.get('userjunTuan') or []
        entry = ujt[1] if len(ujt) > 1 and isinstance(ujt[1], dict) else {}
        result = []
        for item in entry.get('junTuanMap') or []:
            data = (item or {}).get('data')
            if isinstance(data, dict):
                result.append(data)
        return result

    def get_juntuan_data(jid):
        return next((j for j in _juntuan_rows() if equal(get(j, 'id'), jid)), None)

    def _juntuan_attr_limit(jt, attr):
        try:
            rows = fx._table('cd_juntuan_field__field')
        except Exception:
            return -999999999, 1.7976931348623157e308
        row = next((r for r in fx._rows(rows) if r.get('attr') == attr), None)
        if not row:
            return -999999999, 1.7976931348623157e308
        extra = 0
        if attr != 'xunlian':
            value = _call_card(ctx, 160, factor={'juntuan': jt, 'attr': attr})
            if truth(value):
                extra = fx.js_add(extra, value)
        value = _call_card(ctx, 1747, factor={'juntuan': jt, 'attr': attr})
        if truth(value):
            extra = fx.js_add(extra, value)
        high = row.get('max')
        r_attr = row.get('r_attr')
        if r_attr and isinstance(jt, dict):
            high = get(jt, r_attr)
        value = _call_card(ctx, 2321, factor={'juntuan': jt, 'attr': attr})
        low = fx.number(row.get('min')) + fx.number(value if value not in (None, U) else 0)
        return low, high if high is not None else 1.7976931348623157e308

    def get_juntuan_attr_value(jt_or_id, attr):
        jt = get_juntuan_data(jt_or_id) if isinstance(jt_or_id, (int, float)) and not isinstance(jt_or_id, bool) else jt_or_id
        if not isinstance(jt, dict):
            return U
        if not isinstance(attr, str):
            return U
        if '#' in attr:
            return _transform_object_direct_value(jt, attr)
        raw = get(jt, attr)
        if not fx._is_num(raw):
            return raw
        factor = {'juntuan': jt, 'role': get(jt, 'jiangling'), 'attr': attr}
        for ctype, params in ((741, attr), (1226, attr), (1746, {'attr': attr, 'juntuan': jt}),
                              (1742, None), (2264, get(jt, 'jiangling'))):
            value = _call_card(ctx, ctype, params, factor)
            if truth(value):
                return get(value, 0) if ctype == 1226 else value
        low, high = _juntuan_attr_limit(jt, attr)
        import card_effects_attributes as attributes
        return attributes.clamp(get(jt, attr) or 0, low, high)

    def get_frontline_army():
        total = 0
        for j in _juntuan_rows():
            total = fx.js_add(total, get(j, 'jundui'))
        return total

    def get_country_attr_value(country_or_id, attr):
        country = _country_by_id(deep, country_or_id, ctx) if isinstance(country_or_id, (int, float)) and not isinstance(country_or_id, bool) else country_or_id
        if not truth(country):
            return 0
        saved = _country_by_id(deep, get(country, 'id'), ctx)
        init_key = 'init_c_' + str(attr)
        if saved is not None and isinstance(saved, dict):
            if get(saved, init_key) is not U and get(saved, init_key) is not None:
                return get(saved, attr)
        value = _transform_object_direct_value(country, attr)
        return 0 if value is U else value

    def _role_canonical(role):
        rid = get(role, 'id')
        return next((r for r in fx.roles(deep) if equal(get(r, 'id'), rid)), None)

    def get_role_data_by_type(role, attr, a=None):
        if role is None:
            return U
        import card_effects_attributes as attributes
        is_suicong = equal(get(role, 'type'), 8, strict=True)
        if not a and not is_suicong:
            if role.get('__isProxy'):
                return get(role, attr)
            canonical = _role_canonical(role)
            return get(canonical if canonical is not None else role, attr)
        if isinstance(attr, str) and '#' in attr:
            return _transform_object_direct_value(role, attr)
        raw = get(role, attr)
        if not fx._is_num(raw):
            return raw
        if not is_suicong:
            value = _call_card(ctx, 1182, factor={'role': role, 'attr': attr})
            if value is not None and value is not U and not equal(value, 0, True):
                return get(value, 0)
        bounds = attributes.role_bounds(deep, role, attr, ctx)
        return attributes.clamp(raw, *bounds)

    def find_role_by_guanzhi(guanzhi, role_type=1):
        rows = [r for r in fx.roles(deep) if truth(r) and not truth(get(r, 'isDead'))
                and equal(get(r, 'guanzhi'), guanzhi) and equal(get(r, 'type'), role_type, strict=True)]
        return rows[0] if rows else None

    def get_role_list_by_type_and_state(role_type, state=None, params=None):
        import card_effects_roles as roles_mod
        return roles_mod.get_role_list_by_type_and_state(deep, role_type, state, params, ctx)

    def get_roles_by_type_and_state(role_types=None, states=None):
        import card_effects_roles as roles_mod
        return roles_mod.get_roles_by_type_and_state(deep, role_types, states, ctx)

    def get_mingchen_by_id(ident, role_type=1, strict_type=False):
        import card_effects_roles as roles_mod
        return roles_mod.get_mingchen_by_id(deep, ident, role_type, strict_type, ctx)

    def _is_role_attr_and_compare(obj, conditions, flag=False):
        if not conditions or len(conditions) <= 0:
            return True
        for i in range(0, len(conditions), 3):
            if not _get_factor_to_result(conditions[i], conditions[i + 1], conditions[i + 2], obj, flag):
                return False
        return True

    def _get_factor_to_result(left_expr, right_expr, ctype, obj=None, both=False):
        if obj is not None and obj is not U:
            left = _transform_object_attr(obj, left_expr)
            right = _transform_object_attr(obj, right_expr) if both else right_expr
        else:
            left, right = left_expr, right_expr
        from card_effects_values import js_gt, js_lt
        if equal(ctype, COMPARE_EQ):
            return equal(left, right)
        if equal(ctype, COMPARE_NE):
            return not equal(left, right)
        if equal(ctype, -1):
            return js_lt(left, right) if isinstance(left, str) and isinstance(right, str) else js_lt(number(left), number(right))
        if equal(ctype, 1):
            return js_gt(left, right) if isinstance(left, str) and isinstance(right, str) else js_gt(number(left), number(right))
        if equal(ctype, 3):
            return not (js_lt(number(left), number(right)) if not (isinstance(left, str) and isinstance(right, str)) else js_lt(left, right))
        if equal(ctype, 4):
            return not (js_gt(number(left), number(right)) if not (isinstance(left, str) and isinstance(right, str)) else js_gt(left, right))
        return False

    def _transform_object_attr(obj, expr):
        if obj is _user_info(deep):
            import card_effects_attributes as attributes
            return attributes.user_read(deep, expr, ctx)
        if isinstance(obj, dict) and 'jundui' in obj and 'chengshi_id' in obj:
            return get_juntuan_attr_value(obj, expr)
        if isinstance(obj, dict) and isinstance(get(obj, 'id'), (int, float)) \
                and isinstance(get(obj, 'guishu'), (int, float)) and 'neighbor' not in obj and 'name' in obj:
            return get_city_attr_value(obj, expr)
        if isinstance(obj, dict) and ('_wenhua' in obj or 'capital' in obj) and 'id' in obj and 'name' not in obj:
            return get_country_attr_value(obj, expr)
        if isinstance(obj, dict) and 'type' in obj and 'id' in obj:
            return get_role_data_by_type(obj, expr)
        if isinstance(expr, str) and '#' in expr:
            return _transform_object_direct_value(obj, expr)
        return get(obj, expr) if isinstance(obj, dict) else U

    def is_relation_attr_role(source, target, conditions):
        for i in range(0, len(conditions), 2):
            left = _transform_object_attr(target, conditions[i])
            right = _transform_object_attr(source, conditions[i])
            if not _get_factor_to_result(left, right, conditions[i + 1]):
                return False
        return True

    def is_cun_dang_trigger(card_id):
        rows = (deep.get('cardEvent') or {}).get('triggerHuiHe') or {}
        row = rows.get(str(card_id))
        if not row:
            return None
        return row.get('isTrigger')

    def get_avg_by_shili_id(attr, shili_id, conditions=None):
        cities = get_country_lingdi_by_id(shili_id)
        if not cities:
            return 0
        total = 0
        for city in cities:
            if _is_role_attr_and_compare(city, conditions or []):
                total = fx.js_add(total, get_city_attr_value(city, attr))
        return math.floor(number(total) / len(cities))

    def mingfei_probability():
        rate = 0
        value = _call_card(ctx, 73)
        if truth(value):
            rate = fx.js_add(rate, value)
        value = _call_card(ctx, 254, 'mingfei')
        if truth(value):
            rate = fx.js_add(rate, value)
        country = get_country_by_id(1) or {}
        value = _call_card(ctx, 277, get(country, '_wenhua'))
        if truth(value):
            rate = fx.js_add(rate, get(value, 1))
        value = _call_card(ctx, 1272)
        if truth(value):
            rate = fx.js_add(rate, value)
        if equal((_user_info(deep).get('juben')), 'hougong'):
            rate = fx.js_add(rate, 30)
        return rate

    def get_limit_zhenbao_ids(exclude=None, conditions=None, from_id=0):
        datas = deep.get('zhenbao_datas')
        if not isinstance(datas, list):
            _dep('ZhenBaoManager.zhenbao_datas runtime cache is not persisted')
        merged = list(exclude or []) + list(conditions or ['_chuxian', 0, 0])
        rows = [z for z in datas if truth(z) and number(get(z, 'num')) > 0
                and (equal(from_id, -1) or equal(get(z, 'from'), from_id))
                and _is_role_attr_and_compare(z, merged)]
        ids = []
        for row in rows:
            for _ in range(int(number(get(row, 'num')))):
                ids.append(get(row, 'id'))
        return ids

    def _move_city_by_step(cid, steps):
        frontier = [[cid]]
        seen = []
        for _ in range(steps):
            if not frontier[-1]:
                break
            nxt = []
            for node in frontier[-1]:
                row = _city_table_item(deep, node)
                if not row:
                    continue
                for nb in row.get('neighbor') or []:
                    if nb not in seen:
                        seen.append(nb)
                        nxt.append(nb)
            frontier.append(nxt)
        result = list(seen)
        for chain in (_user_info(deep).get('caoyun_city') or []):
            if not isinstance(chain, list):
                continue
            try:
                idx = chain.index(cid)
            except ValueError:
                continue
            for r in range(1, steps + 1):
                if idx + r < len(chain):
                    result.append(chain[idx + r])
                if idx - r >= 0:
                    result.append(chain[idx - r])
        unique = []
        for item in result:
            if item not in unique:
                unique.append(item)
        return [c for c in unique if c != cid and _city_data(deep, c) is not None]

    def get_city_distance_other_citys(ids, steps):
        found = []
        for cid in ids:
            for c in _move_city_by_step(cid, number(steps)):
                if c not in found:
                    found.append(c)
        return [_city_data(deep, c) for c in found]

    def get_near_countrys():
        country1 = next((r for r in (deep.get('shiLiMap') or []) if truth(r) and equal((r or {}).get('id'), 1)), None)
        capital = get(country1, 'capital') if country1 else None
        my_cities = [c for c in _cities(deep) if isinstance(c, dict) and equal(get(c, 'guishu'), 1)]
        ncapitals = [c for c in my_cities if not truth(get(c, 'capital'))]
        if capital is None or len(ncapitals) <= 1:
            targets = ncapitals
        else:
            targets = []
            ring = 1
            while ring < 32:
                ring_cities = [c for c in get_city_distance_other_citys([capital], ring)
                               if isinstance(c, dict) and equal(get(c, 'guishu'), 1)]
                if len(ring_cities) >= 1:
                    targets = ring_cities
                    break
                ring += 1
        result = []
        for city in targets:
            g = get(city, 'guishu')
            if g is not U and not any(equal(x, g, strict=True) for x in result):
                result.append(g)
        return result

    def get_soldier_atk_distance(jt):
        zb = (((deep.get('zhuZuoData') or {}).get('daJiData') or {}).get('zhanbu_attrs') or [0] * 6)
        zb_juli = number(zb[5]) if len(zb) > 5 else 0
        if not isinstance(jt, dict):
            return 1 + zb_juli + math.nan
        city = _city_data(deep, get(jt, 'chengshi_id'))
        soldiers = fx._table('cd_soldiers__cfg')
        factor = {'juntuan': jt, 'city': city, 'role': get(jt, 'jiangling'),
                  'soilder': get(soldiers, string(get(jt, 'bingzhong')))}
        value = _call_card(ctx, 1147, factor=factor)
        if truth(value):
            return value
        value = _call_card(ctx, 508, factor=factor)
        if truth(value):
            zb_juli = fx.js_add(zb_juli, value)
        return 1 + zb_juli + number(get(jt, 'distance'))

    def is_now_use_card(cid, ctype):
        import card_effects_aggregation as aggregation
        return aggregation.card_is_used(deep, cid, ctype, 'now', ctx)

    def is_use_card(cid, ctype):
        import card_effects_aggregation as aggregation
        return aggregation.card_is_used(deep, cid, ctype, 'ever', ctx)

    def calcu_attr_result(values, t):
        return fx.calcu_attr_result(deep, values, t, ctx)

    providers = {
        'get_zouzhe_by_id': get_zouzhe_by_id,
        'get_country_lingdi_by_id': get_country_lingdi_by_id,
        'get_country_by_id': get_country_by_id,
        'get_all_country': get_all_country,
        'get_city_data': get_city_data,
        'get_city_table_item': get_city_table_item,
        'get_city_attr_value': get_city_attr_value,
        'get_city_distance_other_citys': get_city_distance_other_citys,
        'get_near_countrys': get_near_countrys,
        'get_juntuan_attr_value': get_juntuan_attr_value,
        'get_frontline_army': get_frontline_army,
        'get_country_attr_value': get_country_attr_value,
        'get_role_data_by_type': get_role_data_by_type,
        'find_role_by_guanzhi': find_role_by_guanzhi,
        'get_role_list_by_type_and_state': get_role_list_by_type_and_state,
        'get_roles_by_type_and_state': get_roles_by_type_and_state,
        'get_mingchen_by_id': get_mingchen_by_id,
        'get_avg_by_shili_id': get_avg_by_shili_id,
        'mingfei_probability': mingfei_probability,
        'get_limit_zhenbao_ids': get_limit_zhenbao_ids,
        'is_cun_dang_trigger': is_cun_dang_trigger,
        'is_relation_attr_role': is_relation_attr_role,
        'get_soldier_atk_distance': get_soldier_atk_distance,
        'is_now_use_card': is_now_use_card,
        'is_use_card': is_use_card,
        'calcu_attr_result': calcu_attr_result,
    }
    for key, fn in providers.items():
        ctx.setdefault(key, fn)
    return ctx
