# -*- coding: utf-8 -*-
"""Source-pinned dynamic card values, evaluated by bounded Python behaviors.

No JavaScript runtime, bundle evaluation, subprocess, disk save or live-state I/O.
The generated specs are expression data. External manager-derived values require
an explicit ctx provider; unsupported source functions raise with their offset.
"""
from __future__ import annotations
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
RAW_SHA = "fadf4fc88aedc9015d5ea7351a3d416bd8aab222cdde303630f9ed4293401980"
MAX_VALUE = sys.float_info.max


class UnsupportedDynamicDependency(NotImplementedError):
    def __init__(self, ident, dependency):
        self.ident, self.dependency = ident, dependency
        spec = manifest().get("specs", {}).get(str(ident), manifest().get("source_index", {}).get(str(ident), {}))
        super().__init__(f"Dynamic value {ident}; offset={spec.get('offset')}; dependency={dependency}")


class InvalidDynamicArguments(ValueError):
    pass


class _Undefined:
    def __repr__(self): return "undefined"


UNDEFINED = _Undefined()


@lru_cache(None)
def manifest():
    return json.loads((ROOT / "card_dynamic_specs.json").read_text(encoding="utf-8"))


@lru_cache(None)
def _table(name):
    path = ROOT / "tables" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _tables(ctx, name):
    return (ctx or {}).get("tables", {}).get(name, _table(name))


def _row(ctx, name, key):
    table = _tables(ctx, name)
    return _get(table, key, {}) or {}


def _rows(blob):
    if isinstance(blob, dict): return [value for value in blob.values() if isinstance(value, dict)]
    if isinstance(blob, list): return [value for value in blob if isinstance(value, dict)]
    return []


def _get(obj, key, default=UNDEFINED):
    if isinstance(obj, dict):
        try: return obj.get(key, obj.get(str(key), default))
        except TypeError: return default
    if isinstance(obj, (list, str)):
        if key == "length": return len(obj)
        try:
            index = int(key)
            if str(index) != str(key) and not isinstance(key, int): return default
            return obj[index] if 0 <= index < len(obj) else default
        except (TypeError, ValueError): return default
    return default


def _truth(value):
    return value is not UNDEFINED and not (value is None or value is False or isinstance(value, (float, int)) and (value == 0 or math.isnan(value)) or isinstance(value, str) and not value)


def _number(value):
    if value is UNDEFINED: return math.nan
    if value is None: return 0
    if isinstance(value, bool): return int(value)
    if isinstance(value, (float, int)): return value
    if isinstance(value, list): return _number(_string(value))
    if isinstance(value, str):
        text = value.strip()
        if not text: return 0
        try:
            if text.lower().startswith(('0x', '0b', '0o')): return int(text, 0)
            return float(text)
        except ValueError: return math.nan
    return math.nan


def _string(value):
    if value is UNDEFINED: return "undefined"
    if value is None: return "null"
    if value is True: return "true"
    if value is False: return "false"
    if isinstance(value, list): return ",".join("" if item is None or item is UNDEFINED else _string(item) for item in value)
    if isinstance(value, dict): return "[object Object]"
    if isinstance(value, float):
        if math.isnan(value): return "NaN"
        if math.isinf(value): return "Infinity" if value > 0 else "-Infinity"
        if value.is_integer(): return str(int(value))
    return str(value)


def _equal(left, right, strict=False):
    if strict:
        if isinstance(left, (dict, list)) or isinstance(right, (dict, list)): return left is right
        if isinstance(left, bool) != isinstance(right, bool): return False
        if isinstance(left, (int, float)) and isinstance(right, (int, float)): return left == right
        return type(left) is type(right) and left == right
    if left is UNDEFINED or left is None or right is UNDEFINED or right is None:
        return (left is UNDEFINED or left is None) and (right is UNDEFINED or right is None)
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        if isinstance(left, (dict, list)) and isinstance(right, (dict, list)): return left is right
        return _equal(_string(left) if isinstance(left, (dict, list)) else left, _string(right) if isinstance(right, (dict, list)) else right)
    if isinstance(left, str) and isinstance(right, str): return left == right
    return _number(left) == _number(right)


def _add(left, right):
    if isinstance(left, (dict, list)): left = _string(left)
    if isinstance(right, (dict, list)): right = _string(right)
    return _string(left) + _string(right) if isinstance(left, str) or isinstance(right, str) else _number(left) + _number(right)


def _floor(value):
    value = _number(value)
    return math.floor(value) if math.isfinite(value) else value


def _ceil(value):
    value = _number(value)
    return math.ceil(value) if math.isfinite(value) else value


def _round(value):
    value = _number(value)
    return math.floor(value + .5) if math.isfinite(value) else value


def _div(left, right):
    left, right = _number(left), _number(right)
    if math.isnan(left) or math.isnan(right): return math.nan
    if right == 0: return math.nan if left == 0 else math.copysign(math.inf, left * math.copysign(1, right))
    return left / right


def _min(*values):
    values = [_number(value) for value in values]
    return math.nan if any(math.isnan(value) for value in values) else min(values, default=math.inf)


def _max(*values):
    values = [_number(value) for value in values]
    return math.nan if any(math.isnan(value) for value in values) else max(values, default=-math.inf)


def _clamp(value, limit):
    return _min(_max(value, -abs(_number(limit))), abs(_number(limit)))


def _user(deep): return deep.get("UserInfoManager") or deep.get("userInfo") or {}
def _roles(deep, ctx): return _rows(ctx.get("roles", (deep.get("roleManagr") or {}).get("dataMap", deep.get("roles", []))))
def _cities(deep, ctx): return _rows(ctx.get("cities", deep.get("cityMap", (deep.get("world") or {}).get("cities", []))))
def _countries(deep, ctx): return _rows(ctx.get("countries", deep.get("shiLiMap", (deep.get("world") or {}).get("countries", []))))
def _find(rows, ident): return next((row for row in rows if _equal(_get(row, "id"), ident)), None)


def _global(deep):
    storage = _get((deep.get("storageData") or {}).get("saveData", {}), 29, {})
    rows = _rows(storage)
    if rows: return rows[0]
    return deep.get("globalData") or deep.get("GlobalData") or deep.get("G_Global") or {}


def _global_value(deep, key, ctx, ident):
    glob = _global(deep)
    value = _get(glob, key)
    if value is not UNDEFINED: return value
    spec = manifest().get("global_fields", {}).get(key)
    if spec:
        value = _get(glob, spec["key"])
        if value is not UNDEFINED: return value
        if spec.get("default") is not None:
            return spec["default"].copy() if isinstance(spec["default"], (dict, list)) else spec["default"]
    raise UnsupportedDynamicDependency(ident, "G.G_Global." + str(key))


def _owned_cities(deep, ctx, owner=1):
    return [city for city in _cities(deep, ctx) if _equal(_get(city, "guishu"), owner)]


def _country(deep, ctx, owner=1):
    return _find(_countries(deep, ctx), owner)


def _city_attr(deep, obj, key, ctx, ident):
    callback = ctx.get("city_attr")
    if callback: return callback(deep, obj, key, ctx)
    if not isinstance(obj, dict): obj = _find(_cities(deep, ctx), obj)
    if obj is None: raise UnsupportedDynamicDependency(ident, f"city_attr({obj!r},{key!r})")
    from card_effects import transform_attr
    return transform_attr(deep, obj, key, ctx)


def _role_attr(deep, obj, key, ctx, ident, computed=False):
    callback = ctx.get("role_attr")
    if callback: return callback(deep, obj, key, computed, ctx)
    from card_effects import role_attr
    return role_attr(deep, obj, key, computed, ctx)


def _user_value(deep, key, ctx, ident, computed=False):
    values = ctx.get("user_values", {}) if computed else {}
    if key in values: return values[key]
    user = _user(deep)
    direct = _get(user, key)
    if computed and direct is not UNDEFINED:
        from card_effects_attributes import user_read
        return user_read(deep, key, ctx)
    if direct is not UNDEFINED: return direct
    if key == "my_country":
        country = _country(deep, ctx)
        if country is None: raise UnsupportedDynamicDependency(ident, "G.G_User.my_country")
        return country
    if key in ("my_capital", "my_capital_city"):
        country = _country(deep, ctx)
        capital = _get(country, "capital", _get(user, "city_id", UNDEFINED))
        if capital is not UNDEFINED:
            return _find(_cities(deep, ctx), capital) if key == "my_capital_city" else capital
    raise UnsupportedDynamicDependency(ident, "G.G_User" + ("Val" if computed else "") + "." + str(key))


def _api_value(deep, key, ctx, ident):
    source = ctx.get("common_api", deep.get("ComonApiManager", {}))
    value = _get(source, key)
    if value is not UNDEFINED: return value
    cities = _owned_cities(deep, ctx)
    if key in ("minxin", "shangye", "nongye", "zhian"):
        values = [_number(_city_attr(deep, city, key, ctx, ident)) for city in cities]
        return _floor(_div(sum(values), len(values))) if values else 0
    if key in ("renkou", "zhuangding", "allrenkou"):
        keys = ("renkou", "zhuangding") if key == "allrenkou" else (key,)
        return sum(_number(_city_attr(deep, city, field, ctx, ident)) for city in cities for field in keys)
    raise UnsupportedDynamicDependency(ident, "cdr1.ComonApiManager." + str(key))


class _Namespace:
    def __init__(self, path): self.path = path


def _path(node):
    if node[0] == "name": return node[1]
    if node[0] == "get" and node[2][0] == "literal" and isinstance(node[2][1], str):
        prefix = _path(node[1])
        return prefix + "." + node[2][1] if prefix else None
    return None


def _member(deep, obj, key, ctx, ident):
    if isinstance(obj, _Namespace):
        path = obj.path
        complete = path + "." + str(key)
        overrides = ctx.get("dynamic_globals", {})
        if complete in overrides: return overrides[complete]
        if path in ("G.G_User", "G.G_UserVal"): return _user_value(deep, key, ctx, ident, path.endswith("Val"))
        if path == "G.G_Global": return _global_value(deep, key, ctx, ident)
        if path == "cdr1.ComonApiManager": return _api_value(deep, key, ctx, ident)
        if complete == "cdr1.cdr2.userInfo": return _user(deep)
        if complete == "Number.MAX_VALUE": return MAX_VALUE
        if complete == "Math.PI": return math.pi
        if complete == "Math.E": return math.e
        if complete in ("G.G_User", "G.G_UserVal", "G.G_Global", "G.G_City", "G.G_Role", "cdr1.cdr2", "cdr1.ComonApiManager"):
            return _Namespace(complete)
        raise UnsupportedDynamicDependency(ident, complete)
    if obj is UNDEFINED or obj is None:
        raise InvalidDynamicArguments(f"Dynamic {ident} reads {key!r} from {_string(obj)}")
    return _get(obj, key)


def _call(deep, name, args, ctx, ident):
    callback = ctx.get("dynamic_calls", {}).get(name)
    if callback: return callback(deep, *args)
    math_calls = {"Math.floor": _floor, "Math.ceil": _ceil, "Math.round": _round,
                  "Math.min": _min, "Math.max": _max, "Math.abs": lambda value: abs(_number(value)),
                  "Math.pow": lambda left, right: math.pow(_number(left), _number(right)),
                  "Number": _number, "MathUtils.clampSymmetric": _clamp}
    if name in math_calls: return math_calls[name](*args)
    if name == "cdr1.cdr2.getUserInfo": return _user_value(deep, args[0], ctx, ident, True)
    if name == "cdr1.cdr2.getAttrLimit":
        if "user_attr_limit" in ctx: return ctx["user_attr_limit"](deep, *args)
        from card_effects import _field_bounds
        return _field_bounds(deep, _user(deep), args[0], "user", ctx)[1]
    if name == "cdr1.cdr3.getRoleDataByType": return _role_attr(deep, args[0], args[1], ctx, ident, bool(args[2]) if len(args) > 2 else False)
    if name == "cdr1.cdr3.getRoleAttrMaxByType":
        from card_effects import _field_bounds
        return _field_bounds(deep, args[1], args[0], "role", ctx)[1]
    if name == "cdr1.MapManager.getCityAttrValue": return _city_attr(deep, args[0], args[1], ctx, ident)
    if name == "cdr1.JunTuanManager.getJunTuanAttrValue":
        if "army_attr" not in ctx: raise UnsupportedDynamicDependency(ident, "ctx['army_attr']: card-adjusted army attribute")
        return ctx["army_attr"](deep, args[0], args[1], ctx)
    if name == "this.getCityAttrLimit":
        if "city_attr_limit_add" not in ctx: raise UnsupportedDynamicDependency(ident, "ctx['city_attr_limit_add']: card-dependent city limit delta")
        return ctx["city_attr_limit_add"](deep, *args)
    if name and name.startswith("G.G_City."): return _city_attr(deep, args[0], name.rsplit(".", 1)[1], ctx, ident)
    if name and name.startswith("G.G_Role."): return _role_attr(deep, args[0], name.rsplit(".", 1)[1], ctx, ident)
    raise UnsupportedDynamicDependency(ident, "call " + str(name))


def _evaluate(node, env, deep, ctx, ident):
    kind = node[0]
    if kind == "literal": return node[1]
    if kind == "undefined": return UNDEFINED
    if kind == "name": return env.get(node[1], _Namespace(node[1]))
    if kind == "get": return _member(deep, _evaluate(node[1], env, deep, ctx, ident), _evaluate(node[2], env, deep, ctx, ident), ctx, ident)
    if kind == "array": return [_evaluate(item, env, deep, ctx, ident) for item in node[1]]
    if kind == "call": return _call(deep, _path(node[1]), [_evaluate(item, env, deep, ctx, ident) for item in node[2]], ctx, ident)
    if kind == "unary":
        value = _evaluate(node[2], env, deep, ctx, ident)
        return not _truth(value) if node[1] == "!" else UNDEFINED if node[1] == "void" else -_number(value) if node[1] == "-" else _number(value)
    if kind == "conditional": return _evaluate(node[2] if _truth(_evaluate(node[1], env, deep, ctx, ident)) else node[3], env, deep, ctx, ident)
    if kind == "binary":
        op = node[1]; left = _evaluate(node[2], env, deep, ctx, ident)
        if op == "&&": return _evaluate(node[3], env, deep, ctx, ident) if _truth(left) else left
        if op == "||": return left if _truth(left) else _evaluate(node[3], env, deep, ctx, ident)
        right = _evaluate(node[3], env, deep, ctx, ident)
        if op in ("==", "!=", "===", "!=="):
            result = _equal(left, right, len(op) == 3)
            return not result if op.startswith("!") else result
        if op == "+": return _add(left, right)
        if op == "-": return _number(left) - _number(right)
        if op == "*": return _number(left) * _number(right)
        if op == "/": return _div(left, right)
        if op == "%":
            left, right = _number(left), _number(right)
            return math.nan if not math.isfinite(left) or right == 0 or math.isnan(right) else left if math.isinf(right) else math.fmod(left, right)
        if not (isinstance(left, str) and isinstance(right, str)): left, right = _number(left), _number(right)
        if op == "<": return left < right
        if op == ">": return left > right
        if op == "<=": return left <= right
        if op == ">=": return left >= right
    raise InvalidDynamicArguments("Invalid generated dynamic AST: " + str(kind))


def _formula(deep, ident, row, factor, args, ctx, spec):
    env = {"e": row, "t": factor, "a": args}
    for statement in spec["program"]:
        if statement[0] == "set": env[statement[1]] = _evaluate(statement[2], env, deep, ctx, ident)
        elif statement[0] == "guard":
            if _truth(_evaluate(statement[1], env, deep, ctx, ident)): return _evaluate(statement[2], env, deep, ctx, ident)
        else: return _evaluate(statement[1], env, deep, ctx, ident)
    return UNDEFINED


def _enum(name, key, ident):
    value = manifest().get("enums", {}).get(name, {}).get(key, UNDEFINED)
    if value is UNDEFINED: raise UnsupportedDynamicDependency(ident, name + "." + key)
    return value


def _condition(deep, obj, values, ctx=None):
    from card_effects import is_attr_condition
    return is_attr_condition(deep, obj, values, ctx=ctx)


def _living_roles(deep, ctx):
    dead=manifest().get("enums",{}).get("ROLE_STATE",{}).get("DIE")
    return [role for role in _roles(deep,ctx) if _number(_get(role,"shouming"))>0 and not _equal(_get(role,"state"),dead)]


def _active_countries(deep,ctx):
    return [country for country in _countries(deep,ctx) if _truth(_get(country,"_lingdi",_get(country,"citys",[]))) and len(_get(country,"_lingdi",_get(country,"citys",[])))>0]


def _filter_roles(deep, ctx, values):
    return [role for role in _living_roles(deep, ctx) if _condition(deep, role, values, ctx)]


def _buildings(deep, ctx, ident):
    if "finished_buildings" in ctx: return _rows(ctx["finished_buildings"])
    if "finished_buildings" in deep: return _rows(deep["finished_buildings"])
    raise UnsupportedDynamicDependency(ident, "ctx['finished_buildings']: getFinishJianZhu() objects")


def _global_method(deep, ctx, ident, name, *args):
    callback = ctx.get("global_methods", {}).get(name)
    if callback: return callback(deep, *args)
    raise UnsupportedDynamicDependency(ident, "G.G_Global." + name)


# Only implemented handlers belong here. Build imports this set for real counts.
MANUAL_IDS = frozenset({7,16,18,19,21,28,30,32,34,35,36,37,60,61,66,72,74,77,82,86,
    90,91,97,111,121,124,125,126,138,139,145,147,148,149,154,160,163,165,170,171,
    175,176,179,183,189,190,192,193,195,196,201,207,210,212,217,224,228,229,235,
    240,241,242,250,251,253,255,256,257,258,260,264,267,269,273,274,278,281,282,
    289,290,307,311,313,314,316,322,327,328,330,334,342,344,345,349,353,355,363,
    366,368,369,370,371,372,376,377,380})


def _manual(deep, ident, e, t, a, ctx):
    val, maximum = _number(e.get("val")), _number(e.get("max"))
    arg = lambda index, default=UNDEFINED: _get(a, index, default)
    factor = lambda key: _get(t, key, None)
    city = factor("city"); role = factor("role"); army = factor("juntuan")
    owned = lambda: _owned_cities(deep, ctx)
    others = lambda: [country for country in _active_countries(deep, ctx) if _number(_get(country, "id")) > 1]
    vassals = lambda: [country for country in others() if _truth(_get(country, "isChenShu"))]
    role_count = lambda conditions: len(_filter_roles(deep, ctx, conditions))
    role_type = lambda name: _enum("ROLE_TYPE", name, ident)
    glob = lambda name: _global_value(deep, name, ctx, ident)
    if ident == 7:
        if "init_city_ids" not in ctx: raise UnsupportedDynamicDependency(ident, "ctx['init_city_ids']: FightManager.mapModule.initCitys")
        ids = ctx["init_city_ids"]
        count = sum(1 for cid in ids if _equal(_get(_find(_cities(deep, ctx), cid), "guishu"), 1))
        return _floor(_div(len(ids)-count, val)*_number(e.get("add")))
    if ident == 16:
        count = sum(1 for c in owned() if _truth(_get(c, "liangcang")))
        limit = _number(_row(ctx, "cd_user_field__field", 2).get("max"))
        return _floor(limit * .01 * _min(maximum, 10*count))
    if ident in (18,19,21,242):
        return role_count(["type",role_type("CHENG_ZI"),0,"xing","杨" if ident == 242 else "萧",0])*val
    if ident == 28:
        if not role: return 0
        values = [_number(_get(role, key)) for key in ("wuli","tongyu","zhili","zhengzhi","daode","meili","yexin")]
        # JS stable comparator treats NaN as equality; preserve first element ties.
        from functools import cmp_to_key
        def order(left,right):
            delta=left-right
            return -1 if delta<0 else 1 if delta>0 else 0
        return sorted(values,key=cmp_to_key(order))[0]
    if ident in (30,74):
        avg = _api_value(deep, "shangye", ctx, ident)
        return _floor(_number(avg)*val) if ident==30 else _floor(_div(avg,val))
    if ident in (32,34,35):
        conditions = ["wenhua",_enum("CULTURAL","Wild",ident),0] if ident==32 else ["guishu",1,0,"simiao",1,0]
        return sum(1 for c in _cities(deep,ctx) if _condition(deep,c,conditions,ctx))*val
    if ident in (36,37):
        if not city: return 0
        sex = _enum("SEX_TYPE","TAI_JIAN",ident)
        governor=_get(city,"zhifu",None); general=_get(city,"zongbing",None)
        selected=governor if _equal(_get(governor,"sex"),sex) else general if _equal(_get(general,"sex"),sex) else None
        return _floor(_div(_role_attr(deep,selected,"zhongcheng" if ident==36 else "yexin",ctx,ident),val)) if selected else 0
    if ident == 60:
        count=sum(1 for c in _cities(deep,ctx) if _condition(deep,c,["guishu",1,0,"junXian",1,0,arg(0),e.get("max"),3],ctx))
        return _min(val*count,arg(1))
    if ident == 61:
        country=factor("country") or _country(deep,ctx)
        return _number(_get(country,"lingdiNum"))*val
    if ident in (66,72,82,97,196,207,212,229,255,257,258,260,269,328):
        conditions={66:lambda:["type",role_type("CHENG_ZI"),0,"wenhua",_user_value(deep,"my_culture",ctx,ident),2],72:lambda:["type",1,0,"junziying",1,0],82:lambda:["type",role_type("CHENG_ZI"),0,"jinChen",1,0],97:lambda:["type",role_type("CHENG_ZI"),0,"daode",90,1,"jinChen",1,3],196:lambda:["xing",arg(0),0,"mingrenId",0,3],207:lambda:["sex",_enum("SEX_TYPE","TAI_JIAN",ident),0],212:lambda:["jds",1,0],229:lambda:["type",role_type("CHENG_ZI"),0],255:lambda:["type",role_type("CHENG_ZI"),0,"you_flag",1,0],257:lambda:["type",role_type("CHENG_ZI"),0,"daode",50,-1],258:lambda:["isCentralOfficials",1,0],260:lambda:["huan",1,0],269:lambda:["type",role_type("CHENG_ZI"),0,"chou",1,0],328:lambda:["type",role_type("CHENG_ZI"),0,"daode",val,3,"mingrenId",0,3]}[ident]()
        selected=_filter_roles(deep,ctx,conditions)
        if ident==207: return sum(1 for r in selected if _equal(_role_attr(deep,r,"yexin",ctx,ident),0))
        if ident==229: return sum(1 for r in selected if _truth(_get(r,"bnt")))
        if ident==258: selected=[r for r in selected if _equal(_get(_get(r,"xingge_tb"),"sort"),2)]
        count=len(selected)
        if ident==66:return _min(count*val,maximum)-40
        if ident in (72,):return _min(count*val,maximum)
        if ident==212:return _min(count*_number(arg(0)),arg(1))
        if ident==257:return count*_number(arg(0))
        if ident==328:return _min(count,maximum)*_number(arg(0))
        return count*val
    if ident in (77,86,148,175,179,183,189,224,251,256,370):
        conditions={77:lambda:["isFriend",1,0],86:lambda:["id",1,2,"isChenShu",1,0],148:lambda:["id",1,1],175:lambda:["id",1,1],179:lambda:["id",1,1],183:lambda:["id",1,1],189:lambda:["id",1,1],224:lambda:["hanshi",arg(0),0],251:lambda:["hanshi",_get(_country(deep,ctx),"hanshi"),0,"id",1,1],256:lambda:["id",0,0],370:lambda:a[2:]}[ident]()
        selected=[c for c in _active_countries(deep,ctx) if _condition(deep,c,conditions,ctx)]
        if ident==148:selected=[c for c in selected if _truth(_get(c,"init_c_lszs_huihe"))]
        if ident in (175,179,183,189):selected=[c for c in selected if _truth(_get(c,"isChenShu"))]
        count=len(selected)
        if ident==179:return _min(count,arg(0))*_number(arg(1))
        if ident==183:return _min(count*val,maximum)
        if ident==189:return _min(count,maximum)*_number(arg(0))
        if ident==224:return count*_number(arg(1))
        if ident==370:return _min(_floor(count*_number(arg(0))),arg(1) if _truth(arg(1)) else MAX_VALUE)
        return count*val
    if ident==90:
        fsb=_row(ctx,"cd_xiashang__fsb",arg(0))
        rows=[r for r in _rows(_tables(ctx,"cd_xiashang__fsb")) if _equal(_get(r,"type"),arg(0))]
        records=_get(_user(deep),"fengShenBangMap",{})
        return sum(1 for r in rows if isinstance(_get(records,r["id"]),(int,float)) and not isinstance(_get(records,r["id"]),bool) and _get(records,r["id"])>0)*_number(arg(1))
    if ident==91:
        selected=[r for r in _roles(deep,ctx) if not _truth(_get(r,"isDead")) and _equal(_get(r,"type"),1) and _number(_get(r,"qinmi"))>=100 and _number(_get(r,"mingren_id"))>=0]
        return 200*_floor(_div(_min(len(selected),maximum),val))
    if ident==111:
        if not army:return 0
        if "country_distance_cities" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['country_distance_cities'](1,2,0)")
        return len(ctx["country_distance_cities"](deep,1,2,0))*val
    if ident in (121,125,126,138,145,163,250):
        if ident in (125,126) and not a:return 0
        rows=owned()
        if ident in (121,125,126):
            culture=_enum("CULTURAL","Asia" if ident==125 else "Wild",ident)
            count=sum(1 for c in rows if _equal(_get(c,"wenhua"),culture))
            return _max(_floor(_div(count,val))*_number(e.get("add")),maximum) if ident==121 else count*_number(arg(0))
        if ident==138:return _min(maximum,sum(1 for c in rows if _equal(_get(c,"type"),_enum("CityType","HAIGANG",ident))))*_number(arg(0))
        key={145:"shuidao",163:"ma_yuan",250:"tiedao"}[ident]
        count=sum(1 for c in rows if _truth(_get(c,key)))
        return 5*count+10*_number(glob("yuma_lv")) if ident==163 else count*val
    if ident==124:
        if not a:return 0
        selected=_filter_roles(deep,ctx,["type",role_type("CHENG_ZI"),0,"jinChen",1,0])
        return sum(_div(_get(r,"zhangkongli"),arg(1)) if _equal(arg(0),1) else _number(arg(1)) for r in selected)
    if ident==139:return sum(len(_get(c,"citys",[]))*val for c in _countries(deep,ctx) if _truth(_get(c,"isChenShu")))
    if ident==147:return _number(_call(deep,"cdr1.cdr2.getAttrLimit",["huangwei"],ctx,ident))*_number(arg(0))*.01 // 1
    if ident==149:
        if not city:return 0
        # The source calls cdr2.getRoleListByParams, not cdr3. Require that distinct provider.
        if "user_role_list" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['user_role_list']: cdr2.getRoleListByParams")
        rows=ctx["user_role_list"](deep,["state",_enum("ROLE_STATE","MU_FU",ident),0,"wenhua",_get(city,"wenhua"),0])
        return sum(1 for r in rows if _number(_get(r,"nengli"))>70)*val
    if ident in (154,176,192,228,267,278,372):
        buildings=_buildings(deep,ctx,ident)
        if ident in (154,192):count=sum(1 for b in buildings if _equal(_get(_get(b,"jianzhu"),"endScoreType"),arg(0)))
        elif ident==176:count=sum(1 for b in buildings if _truth(_get(b,"yz_kaiguan")))
        elif ident==267:count=sum(1 for b in buildings if any(_equal(_get(b,"id"),i,True) for i in a[1:]))
        elif ident==278:count=sum(1 for b in buildings if _equal(_get(_get(b,"jianzhu"),"type"),arg(0)))
        elif ident==372:
            if a[2:]:count=sum(1 for i in a[2:] if any(_equal(_get(b,"id"),_number(i)) for b in buildings))
            else:
                if "build_num_1" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['build_num_1']: getBuildNum(1)")
                count=len(ctx["build_num_1"])
        else:count=len(buildings)
        if ident==372:return _min(_floor(count*_number(arg(0))),arg(1) if _truth(arg(1)) else MAX_VALUE)
        return count*_number(arg(1)) if ident in (154,278) else count*_number(arg(0)) if ident==267 else count*val
    if ident==160:
        own=_country(deep,ctx)
        return _min(sum(1 for c in others() if _number(_get(own,"guoli"))>_number(_get(c,"guoli")) or _number(_get(own,"influence"))>_number(_get(c,"influence"))),maximum)
    if ident==165:return sum(1 for time in _get(city,"wuer_effect",[]) if _number(time)>_number(_get(_user(deep),"huihe")))*val if city else 0
    if ident==170:return _add(arg(1),len(_owned_cities(deep,ctx,arg(0)))*_number(arg(2)))
    if ident==171:
        types=[role_type(name) for name in ("ZHIZI","HeQin","NULI","SU_WEI")]
        return sum(1 for r in _living_roles(deep,ctx) if any(_equal(_get(r,"type"),typ) for typ in types))
    if ident==190:
        capital=ctx.get("sp_capital")
        if capital is None:raise UnsupportedDynamicDependency(ident,"ctx['sp_capital']: SPCardMgr.getCaptialCity()")
        return _get(capital,"name")
    if ident==193:return _get(_row(ctx,"cd_spcard__zhuanjing",_get(city,"zhuanjing")),"limit") if city else 0
    if ident==195:return _min(len(_owned_cities(deep,ctx,0))*val,maximum)
    if ident==201:
        selected=_filter_roles(deep,ctx,["type",1,0,"isCenterOfficer",1,0])
        average=_div(sum(_number(_get(r,"qinmi")) for r in selected),len(selected)) if selected else 0
        return _floor(_div(average,val))*_number(e.get("add"))
    if ident==210:
        return sum(1 for r in _living_roles(deep,ctx) if _equal(_get(r,"type"),role_type("FEI_ZI")) and _number(_get(r,"zhenxin"))>val)*_number(e.get("add"))
    if ident==217:return _min(maximum,_number(_global_method(deep,ctx,ident,"getJiansheRecord",_enum("BuildCityEnum","ZHI_NENG_BUILD",ident)))*val)
    if ident in (235,345):
        rng=ctx.get("rng")
        if rng is None:raise UnsupportedDynamicDependency(ident,"ctx['rng']: reproducible random provider")
        if ident==235:return rng.randint(int(_number(arg(0))),int(_number(arg(1))))
        return a[rng.randrange(len(a))] if a else UNDEFINED
    if ident in (240,241):
        count=sum(1 for r in _rows(_get(_user(deep),"suicong",[])) if _equal(_get(r,"zhiye"),arg(0)))
        result=count*_number(arg(1))
        return result*_number(_get(_country(deep,ctx),"lingdiNum")) if ident==241 else result
    if ident in (253,282):
        if "trigger_flag" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['trigger_flag']: getTriggerKaiGuan")
        value=_number(ctx["trigger_flag"](deep,arg(0)))*_number(arg(1))
        return _min(value,arg(2) if ident==282 or _truth(arg(2)) else MAX_VALUE)
    if ident==264:
        if "neige_roles" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['neige_roles']")
        return sum(1 for r in _rows(ctx["neige_roles"]) if _number(_get(r,"yuwang"))>80)*val
    if ident==273:
        if not army:return 0
        return sum(1 for r in list(_get(army,"fu_roles",[]))+[_get(army,"jiangling")] if _number(_get(r,"chengzhi"))>0)*val
    if ident==274:
        country=factor("country")
        if not country:return 0
        count=sum(1 for c in _get(country,"citys",[]) if _equal(_get(c,"zhenchafinish"),1))
        return count*_number(_user_value(deep,"wenxue",ctx,ident,True))*.01
    if ident in (281,342):
        rows=_rows(_tables(ctx,"cd_skill"))
        return [_get(r,"id") for r in rows if _equal(_get(r,"type"),arg(0))] if ident==281 else [_get(r,"id") for r in rows if _condition(deep,r,a,ctx)]
    if ident in (289,290):
        typ=_number(_get(_row(ctx,"cd_card2025gq__gjtx",glob("gjtx")),"type"))
        return (typ-1 if ident==289 else typ)*val
    if ident==307:
        types=[role_type("CHENG_ZI"),role_type("HUANG_ZI")]
        return sum(1 for r in _living_roles(deep,ctx) if any(_equal(_get(r,"type"),typ) for typ in types) and _number(_get(r,"fuyu_xingdou"))>=0)
    if ident==311:
        count=sum(1 for r in _living_roles(deep,ctx) if _equal(_get(r,"type"),arg(0)) and _equal(_get(r,"xingge_sort"),arg(1)))
        return _min(count*_number(arg(2)),arg(3))
    if ident==313:
        if "myCardList" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['myCardList']: account S_CardBag inventory")
        return _floor(sum(1 for r in _rows(ctx["myCardList"]) if _equal(_get(r,"typeId"),0))*_number(arg(0)))
    if ident==314:return len(glob("chuanshuo"))*_number(arg(0))
    if ident in (316,330):
        data=glob("hljt_data" if ident==316 else "sdzw_data");values=list(data.values()) if isinstance(data,dict) else data
        result=0
        for value in values:result=_add(result,value)
        return _number(result)*val if ident==316 else result
    if ident==322:return sum(1 for i in glob("shouce_data") if _equal(_get(_row(ctx,"cd_card2026cj__shouce",i),"xiaolei"),arg(0)))*_number(arg(1))
    if ident==327:return _number(_get(glob("qishilu_data"),arg(0),0))*_number(_get(_row(ctx,"cd_card2026cj__chuanxin",arg(0)),"num"))
    if ident==334:
        if "out_armies" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['out_armies']: outJunTuans")
        distinct=[]
        for army in _rows(ctx["out_armies"]):
            value=_get(army,"bingzhong")
            if not any(_equal(value,old,True) for old in distinct):distinct.append(value)
        return len(distinct)*_number(arg(0))
    if ident==344:
        if not army:return 0
        if not ctx.get("is_juntuan",lambda obj:obj.get("_is_juntuan",False))(army):return 0
        value=_call(deep,"cdr1.JunTuanManager.getJunTuanAttrValue",[army,arg(0)],ctx,ident)
        return _min(_floor(_number(value)*_number(arg(1) if _truth(arg(1)) else 1)),arg(2) if _truth(arg(2)) else MAX_VALUE)
    if ident in (349,355,371):
        conditions=split_content(arg(0),"$") if ident in (349,355) else a[2:]
        rows=_living_roles(deep,ctx) if ident==355 else owned() if ident==349 else _cities(deep,ctx)
        count=sum(1 for r in rows if _condition(deep,r,conditions,ctx))
        if ident==355:return _clamp(_floor(_div(count,arg(2) if _truth(arg(2)) else 1))*_number(arg(1)),arg(3))
        return _min(_floor(count*_number(arg(1) if _truth(arg(1)) else 1)),arg(2) if _truth(arg(2)) else MAX_VALUE) if ident==349 else _min(_floor(count*_number(arg(0))),arg(1) if _truth(arg(1)) else MAX_VALUE)
    if ident==353:return -1 if all(_equal(_get(glob("jijing_data"),i),1) for i in a) else 0
    if ident==363:
        other=factor("role1")
        return 1 if role and other and any(_equal(_get(r,"id"),_get(other,"id")) for r in _get(role,"lianqiao_datas",[])) else 0
    if ident==366:return _number(_get(_row(ctx,"cd_card2026Wy__starmap",_get(glob("jiexu_data"),arg(0))),"level",1))*_number(arg(1))
    if ident==368:return _global_method(deep,ctx,ident,"getJiaoFangTimes",arg(0))
    if ident==369:
        if "role_by_guanzhi" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['role_by_guanzhi']: OGuanZhiManager.findRoleByGuanZhi")
        selected=ctx["role_by_guanzhi"](deep,arg(0))
        if not selected:return 0
        value=_get(selected,arg(1))
        return _min(_floor(_number(value)*_number(arg(2) if _truth(arg(2)) else 1)),arg(3) if _truth(arg(3)) else MAX_VALUE) if _truth(value) else 0
    if ident==376:
        if "out_armies" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['out_armies']: outJunTuans")
        count=sum(1 for army in _rows(ctx["out_armies"]) if _condition(deep,army,a[2:],ctx))
        return _clamp(_floor(count*_number(arg(0))),arg(1))
    if ident==377:
        if "limit_zhenbaos" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['limit_zhenbaos']: getLimitMyZhenBaos")
        rows=ctx["limit_zhenbaos"](deep,a[2:]);total=sum(_number(_get(r,"num")) for r in rows)
        return _min(_floor(total*_number(arg(0))),arg(1) if _truth(arg(1)) else MAX_VALUE)
    if ident==380:
        attr=factor("attr")
        if not attr:return 0
        if "hj_zhifu" not in ctx:raise UnsupportedDynamicDependency(ident,"ctx['hj_zhifu']: CeCardMgr.getHjZhiFu")
        selected=ctx["hj_zhifu"]
        return _floor(_number(_city_attr(deep,selected,attr,ctx,ident))*_number(arg(0))) if selected else 0
    raise UnsupportedDynamicDependency(ident,"no exact Python handler")


def support_status(ident):
    spec=manifest().get("specs",{}).get(str(ident))
    if spec and (spec["kind"]!="manual" or int(ident) in MANUAL_IDS):return spec["kind"]
    return "remaining"


def evaluate(deep, ident, factor=None, args=None, ctx=None, row=None):
    """Evaluate dyCard<ID>Val(row, factor, token_args). ctx is infrastructure only."""
    ctx={} if ctx is None else ctx
    ident=int(ident);spec=manifest().get("specs",{}).get(str(ident))
    supplied=ctx.get("dynamic_handlers",{}).get(ident,ctx.get("dynamic_handlers",{}).get(str(ident)))
    if row is None:row=_row(ctx,"cd_dynamicVal__cfg",ident)
    args=[] if args is None else args
    if supplied:return supplied(deep,row,factor,args,ctx)
    if not spec:raise UnsupportedDynamicDependency(ident,"source body is listed in dynamic-remaining.json or absent from raw")
    if spec["kind"]=="formula":return _formula(deep,ident,row,factor,args,ctx,spec)
    if spec["kind"]=="manual" and ident in MANUAL_IDS:return _manual(deep,ident,row,factor,args,ctx)
    raise UnsupportedDynamicDependency(ident,"no exact Python handler")


def split_content(value, delimiter="#"):
    if isinstance(value,list):return list(value)
    result=[]
    for part in str(value).split(delimiter):
        number=_number(part)
        result.append(part if math.isnan(number) else int(number) if math.isfinite(number) and float(number).is_integer() else number)
    return result


def _counter(deep, row):
    from card_effects import _counter_map
    values=_counter_map(deep,True);key=str(row["id"]);old=_get(values,key,0)
    if not _truth(old):old=0
    if not _equal(row.get("type"),1) and _truth(row.get("add")):
        maximum=row.get("max") if _truth(row.get("max")) else MAX_VALUE
        old=_min(maximum,_add(old,1));values[key]=old
    return _number(old)*_number(row.get("val"))


def _replace_substitution(replacement, match, text):
    """ECMAScript GetSubstitution for a string replacement (not a callback)."""
    result=[]; index=0
    while index<len(replacement):
        if replacement[index]!="$" or index+1==len(replacement):
            result.append(replacement[index]);index+=1;continue
        code=replacement[index+1]
        if code=="$":result.append("$");index+=2
        elif code=="&":result.append(match.group(0));index+=2
        elif code=="`":result.append(text[:match.start()]);index+=2
        elif code=="'":result.append(text[match.end():]);index+=2
        elif code.isdigit() and code!="0":
            number=int(code); consumed=2
            if index+2<len(replacement) and replacement[index+2].isdigit():
                double=int(replacement[index+1:index+3])
                if double<=len(match.groups()):number=double;consumed=3
            if number<=len(match.groups()):result.append(match.group(number) or "");index+=consumed
            else:result.append("$");index+=1
        elif code=="<" and match.re.groupindex and ">" in replacement[index+2:]:
            end=replacement.index(">",index+2);name=replacement[index+2:end]
            result.append(match.groupdict().get(name) or "");index=end+1
        else:result.append("$");index+=1
    return "".join(result)


def dynamic_values(deep, values, factor=None, ctx=None):
    """Original getCardDynamicVal wrapper; mutates values and preserves splice order."""
    ctx={} if ctx is None else ctx
    original_length=len(values)
    for index in range(original_length):
        if index>=len(values):continue
        value=values[index]
        if isinstance(value,(int,float)) and not isinstance(value,bool) or value is None or value is UNDEFINED:continue
        if not isinstance(value,str):raise InvalidDynamicArguments("Original dynamic wrapper requires strings or numbers")
        if "{#" not in value:continue
        match=re.search(r"\{#(.+?)\}",value)
        if not match:continue
        token=match.group(0);content=token[2:-1]
        parts=split_content(content,"#") if "#" in content else [content]
        row=_row(ctx,"cd_dynamicVal__cfg",parts[0])
        if not row:continue
        if row.get("attr"):
            callback=ctx.get("user_value")
            result=callback(row["attr"],deep,ctx) if callback else _user_value(deep,row["attr"],ctx,parts[0],True)
        elif row.get("func"):
            callback=ctx.get("dynamic_value")
            result=callback(row,factor,parts[1:],deep,ctx) if callback else evaluate(deep,row["id"],factor,parts[1:],ctx,row)
        else:result=_counter(deep,row)
        if result is None or result is UNDEFINED:continue
        if isinstance(result,list):values[index:index+1]=result
        elif token!=value:
            # Source constructs RegExp(token,'g'); don't escape its metacharacters.
            try:pattern=re.compile(token)
            except re.error as exc:raise InvalidDynamicArguments("Original dynamic token regexp: "+token) from exc
            replacement=_string(result)
            values[index]=pattern.sub(lambda match:_replace_substitution(replacement,match,value),value)
        else:values[index]=result
    return values


def aggregation_callback(row, factor, args, deep, ctx):
    """Callback ABI used by card_effects_aggregation.dynamic_values.

    The aggregation layer passes ``(row, dynamic_context, token_args, deep, ctx)``;
    ``factor`` is the wrapper's second argument and ``ctx`` carries infrastructure.
    """
    return evaluate(deep,row["id"],factor,args,ctx,row)
