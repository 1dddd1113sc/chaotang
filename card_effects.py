# -*- coding: utf-8 -*-
"""Card effects rebuilt as Python behaviors and exact-body data specifications.

Only mutates the supplied state. Source extraction/Node probes are offline tools;
this module has no original-bundle interpreter, subprocess, clock or save access.
"""
from __future__ import annotations
from functools import lru_cache
import json
import math
from pathlib import Path
import random
from contextvars import ContextVar

_ACTIVE_CONTEXT=ContextVar('card_effect_context',default=None)


def context_of(ctx=None):
    return ctx if ctx is not None else _ACTIVE_CONTEXT.get() if _ACTIVE_CONTEXT.get() is not None else {}


ROOT = Path(__file__).resolve().parent


class UnsupportedCardEffect(NotImplementedError):
    def __init__(self, ctype, dependency=None):
        self.ctype=ctype;self.dependency=dependency
        spec=_specs().get(str(ctype),{})
        super().__init__(f'Card effect {ctype} is unimplemented; offset={spec.get("offset")}; dependency={dependency}')


class InvalidCardEffectArguments(ValueError):
    pass


class ScriptArray(list):
    """Ephemeral JS array retaining named callback properties outside JSON items."""
    def __init__(self):
        super().__init__();self.properties={}

    def get(self,key,default=None):return _get(self,key,default)


@lru_cache(None)
def _table(name):
    p=ROOT/'tables'/(name+'.json')
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}


@lru_cache(None)
def manifest():
    return json.loads((ROOT/'card_effect_specs.json').read_text(encoding='utf-8'))


def _specs():return manifest()['specs']


def support_status(ctype):
    spec=_specs().get(str(ctype))
    if spec:return spec['kind']
    inert=ROOT/'tmp/full-replica-cardfx/source-inert.json'
    if inert.exists() and any(r['type']==ctype for r in json.loads(inert.read_text(encoding='utf-8'))):return 'source-inert'
    return 'remaining'


def truth(v):
    # JS treats empty arrays/objects as true.
    return not (v is None or v is False or isinstance(v,(int,float)) and (v==0 or math.isnan(v)) or isinstance(v,str) and v=='')


def number(v):
    if v is None:return 0
    if isinstance(v,bool):return int(v)
    if isinstance(v,(int,float)):return v
    if isinstance(v,str):
        text=v.strip()
        if not text:return 0
        try:
            if text.startswith(('0x','0X','0b','0B','0o','0O')):return int(text,0)
            return float(text)
        except ValueError:return math.nan
    if isinstance(v,list):return number(','.join('' if x is None else str(x) for x in v))
    return math.nan


def _is_num(v):return isinstance(v,(int,float)) and not isinstance(v,bool)


def js_string(v):
    if v is None:return 'undefined'
    if v is True:return 'true'
    if v is False:return 'false'
    if isinstance(v,list):return ','.join('' if x is None else js_string(x) for x in v)
    if isinstance(v,dict):return '[object Object]'
    if isinstance(v,float):
        if math.isnan(v):return 'NaN'
        if math.isinf(v):return 'Infinity' if v>0 else '-Infinity'
        if v.is_integer():return str(int(v))
    return str(v)


def js_add(a,b):
    if isinstance(a,(dict,list)):a=js_string(a)
    if isinstance(b,(dict,list)):b=js_string(b)
    if isinstance(a,str) or isinstance(b,str):return js_string(a)+js_string(b)
    return number(a)+number(b)


def js_floor(v):
    v=number(v)
    return math.floor(v) if math.isfinite(v) else v


def js_div(a,b):
    a,b=number(a),number(b)
    if b==0:return math.nan if a==0 else math.copysign(math.inf,a*b if b else a)
    return a/b


def js_mod(a,b):
    a,b=number(a),number(b)
    if b==0 or not math.isfinite(a) or math.isnan(b):return math.nan
    if math.isinf(b):return a
    return math.fmod(a,b)


def equal(a,b,strict=False):
    if strict:
        if isinstance(a,(dict,list)) or isinstance(b,(dict,list)):return a is b
        if isinstance(a,bool) != isinstance(b,bool):return False
        if _is_num(a) and _is_num(b):return a==b
        return type(a)==type(b) and a==b
    if a is None or b is None:return a is b
    if isinstance(a,(dict,list)) or isinstance(b,(dict,list)):return a is b
    if isinstance(a,str) and isinstance(b,str):return a==b
    if _is_num(a) or _is_num(b) or isinstance(a,bool) or isinstance(b,bool):return number(a)==number(b)
    return a==b


def compare(actual,cmp,expected):
    if cmp==0:return equal(actual,expected)
    if cmp==2:return not equal(actual,expected)
    if isinstance(actual,str) and isinstance(expected,str):a,b=actual,expected
    else:a,b=number(actual),number(expected)
    if cmp==-1:return a<b
    if cmp==1:return a>b
    if cmp==3:return a>=b
    if cmp==4:return a<=b
    return False


def _get(obj,key,default=None):
    if isinstance(obj,dict):
        try:return obj.get(key,obj.get(str(key),default))
        except TypeError:return default
    if isinstance(obj,list):
        if isinstance(obj,ScriptArray) and key in obj.properties:return obj.properties[key]
        try:
            i=int(key)
            if _is_num(key) and key!=i:return default
            if isinstance(key,str) and str(i)!=key:return default
            return obj[i] if 0<=i<len(obj) else default
        except (ValueError,TypeError):return default
    return default


def _put(obj,key,value):
    if isinstance(obj,dict):obj[key if key in obj else str(key) if not isinstance(key,str) else key]=value
    elif isinstance(obj,list):
        try:
            i=int(key)
            canonical=not isinstance(key,str) or str(i)==key
            if not canonical or _is_num(key) and key!=i:raise ValueError()
        except (ValueError,TypeError):
            if isinstance(obj,ScriptArray):obj.properties[str(key)]=value;return
            raise InvalidCardEffectArguments(f'Invalid list key {key!r}')
        if i<0:raise InvalidCardEffectArguments('Negative array property is not a state slot')
        while len(obj)<=i:obj.append(None)
        obj[i]=value
    else:raise InvalidCardEffectArguments(f'Attribute target is not a state object: {type(obj).__name__}')


def _rows(blob):
    if isinstance(blob,dict):return [r for r in blob.values() if isinstance(r,dict)]
    if isinstance(blob,list):return [r for r in blob if isinstance(r,dict)]
    return []


def roles(deep):return _rows((deep.get('roleManagr') or {}).get('dataMap')) or _rows(deep.get('roles'))
def cities(deep):return _rows(deep.get('cityMap')) or _rows((deep.get('world') or {}).get('cities'))
def countries(deep):return _rows(deep.get('shiLiMap')) or _rows((deep.get('world') or {}).get('countries'))
def armies(deep):return _rows(deep.get('junTuanMap')) or _rows((deep.get('JunTuanManager') or {}).get('junTuanList'))
def country(deep,cid):return next((r for r in countries(deep) if equal(r.get('id'),cid)),None)
def city(deep,cid):return next((r for r in cities(deep) if equal(r.get('id'),cid)),None)
def _user(deep):return deep.setdefault('UserInfoManager',{})


def followers(deep):return _rows(_user(deep).get('suicong'))


def _role_registry(deep):
    result=[];seen=set()
    def add(r):
        if isinstance(r,dict) and id(r) not in seen:seen.add(id(r));result.append(r)
    for r in roles(deep)+followers(deep):add(r)
    for c in cities(deep):
        for key in ('_zongbing','_zhifu','_tongpan'):add(c.get(key))
    for r in result[:]:
        for child in _rows(r.get('nubi')):add(child)
    return result


def role_by_id(deep,rid):return next((r for r in _role_registry(deep) if equal(r.get('id'),rid)),None)


def role_attr(deep,obj,key,computed=False,ctx=None):
    if not isinstance(obj,dict):return None
    sui=equal(obj.get('type'),8) or any(obj is r for r in followers(deep)) or obj.get('type_sui')=='suicong' or obj.get('_card_object_kind')=='follower'
    if not computed and not sui:
        target=obj if obj.get('__isProxy') else role_by_id(deep,obj.get('id')) or obj
        return _get(target,key)
    from card_effects_attributes import role_computed_read
    return role_computed_read(deep,obj,key,sui,context_of(ctx))


def role_update(deep,obj,key,value,add=True,direct=True,follower=False):
    rid=_get(obj,'id') if isinstance(obj,dict) else obj
    if follower:
        target=next((r for r in followers(deep) if equal(r.get('id'),rid,True)),None)
    else:target=role_by_id(deep,rid) or (obj if isinstance(obj,dict) else None)
    if target is None:return None
    if not follower:target['card_flag']=direct
    old=_get(target,key)
    _put(target,key,js_add(old,value) if add and _is_num(old) and (follower or _is_num(value)) else value)
    return target


def global_record(deep,create=False):
    native=_get((deep.get('storageData') or {}).get('saveData') or {},29,{})
    rows=_rows(native)
    if rows:return rows[0]
    for key in ('globalData','GlobalData','G_Global'):
        if isinstance(deep.get(key),dict):return deep[key]
    return deep.setdefault('globalData',{}) if create else {}


def _counter_map(deep,create=False):
    glob=global_record(deep,create);native=_get((deep.get('storageData') or {}).get('saveData') or {},29,{})
    key='4' if _rows(native) else 'card_times_count'
    if create:return glob.setdefault(key,{})
    return glob.get(key) or {}


def _kind(deep,obj):
    if obj is deep.get('UserInfoManager'):return 'user'
    for kind,rs in [('role',roles(deep)+followers(deep)),('city',cities(deep)),('country',countries(deep)),('army',armies(deep))]:
        if any(obj is r for r in rs):return kind
    return obj.get('_card_object_kind','generic') if isinstance(obj,dict) else 'generic'


def _raw_attr(obj,key):
    n=obj
    for part in str(key).split('#'):
        n=_get(n,part)
        if n is None:return None
    return n


def _field_bounds(deep,obj,key,kind,ctx=None):
    import card_effects_attributes as typed
    ctx=context_of(ctx)
    if kind=='user':return typed.user_bounds(deep,key,ctx)
    if kind=='city':return typed.city_bounds(deep,obj,key,ctx)
    if kind=='role':return typed.role_bounds(deep,obj,key,ctx)
    return -math.inf,math.inf


def transform_attr(deep,obj,key,ctx=None):
    if obj is None:return None
    import card_effects_attributes as typed
    ctx=context_of(ctx);kind=_kind(deep,obj)
    if kind=='user':return typed.user_read(deep,key,ctx)
    if kind=='city':return typed.city_read(deep,obj,key,ctx)
    if kind=='role':
        # transformObjectAttr treats follower Role differently from cdr3 getter.
        if any(obj is r for r in followers(deep)) or equal(obj.get('type'),8):return _raw_attr(obj,key)
        return role_attr(deep,obj,key,ctx=ctx)
    return _raw_attr(obj,key)


def is_attr_condition(deep,obj,values,transform_rhs=False,ctx=None):
    if not values:return True
    if len(values)%3:raise InvalidCardEffectArguments('Attribute conditions require key/value/comparison triples')
    for i in range(0,len(values),3):
        a=transform_attr(deep,obj,values[i],ctx);b=transform_attr(deep,obj,values[i+1],ctx) if transform_rhs else values[i+1]
        if not compare(a,values[i+2],b):return False
    return True


def _assign_attr(deep,obj,key,value,add=True,ctx=None):
    ctx=context_of(ctx);kind=_kind(deep,obj)
    # Read expressions split '#'; original direct setters use the key literally.
    old=_get(obj,key)
    if kind=='user':
        if value is None or _is_num(value) and math.isnan(value):return
        if add and _is_num(value):
            if key in ('wenxue','wuli','caiyi','daode','tineng','kuaile','huangwei') and number(_get(obj,'attrBeiShu',1))>1:value*=number(obj['attrBeiShu'])
            value=js_add(old if truth(old) else 0,value)
        _put(obj,key,value)
        if _is_num(value):
            from card_effects_attributes import clamp_user
            clamp_user(deep,key,ctx)
    elif kind=='role':role_update(deep,obj,key,value,add,True,equal(obj.get('type'),8) or any(obj is r for r in followers(deep)))
    elif kind=='city':
        if '#' in str(key):return transform_attr_add(obj,key,value,add)
        lo,hi=_field_bounds(deep,obj,key,kind,ctx)
        growth=key in ('nongye','shangye','kuangye','chengzhen')
        if growth and not isinstance(old,list):raise InvalidCardEffectArguments(f'City growth {key} is not an array')
        target=old if growth else obj;actual=_get(old,0) if growth else old
        updated=js_add(math.nan if growth and actual is None else actual if truth(actual) else 0,value) if add else value
        from card_effects_attributes import clamp
        _put(target,0 if growth else key,clamp(updated if truth(updated) else 0,lo,hi))
    else:_put(obj,key,js_add(old if truth(old) else 0,value) if add else value)


def calcu_attr_result(deep,values,obj,ctx=None):
    if len(values)<3:raise InvalidCardEffectArguments('Attribute calculation requires key/value/ratio')
    if equal(values[2],1):
        v=transform_attr(deep,obj,values[0],ctx)
        return math.floor(number(v)*number(values[1])*.01) if truth(v) else 0
    return values[1]


def object_attr_add(deep,obj,values,stride=4,factor_obj=None,ctx=None):
    if not isinstance(obj,(dict,list)):raise InvalidCardEffectArguments('Missing attribute target')
    if stride not in (2,3,4) or len(values)%stride:raise InvalidCardEffectArguments(f'Attribute argument count {len(values)} not divisible by {stride}')
    for i in range(0,len(values),stride):
        value=calcu_attr_result(deep,values[i:i+3],factor_obj if truth(factor_obj) else obj,ctx) if stride>2 else values[i+1]
        _assign_attr(deep,obj,values[i],value,equal(values[i+3],1) if stride>3 else True,ctx)


def get_card_huihe(deep,ctype):
    v=_get((_user(deep).get('cardHuiHeKeyType') or {}),ctype)
    return v if truth(v) else 0


def set_card_huihe(deep,ctype,value=1,is_add=True):
    slots=_user(deep).setdefault('cardHuiHeKeyType',{})
    old=_get(slots,ctype);v=js_add(old,value) if is_add and truth(old) else value
    _put(slots,ctype,v);return v


def _request(deep,kind,ctype,**payload):
    requests=deep.setdefault('_card_effects',{}).setdefault('requests',[])
    req={'id':f'cardfx-{len(requests)+1}','type':ctype,'kind':kind,'status':'pending',**payload}
    requests.append(req);return req


def _get_request(deep,rid):
    req=next((r for r in (deep.get('_card_effects') or {}).get('requests',[]) if r['id']==rid),None)
    if req is None or req['status']!='pending':raise InvalidCardEffectArguments('Request is absent or no longer pending: '+str(rid))
    return req


def cancel_request(deep,rid):
    req=_get_request(deep,rid);req['status']='cancelled';return req


def confirm_request(deep,rid,selection=None):
    req=_get_request(deep,rid)
    # These requests are presentation/selection receipts only. Domain-specific
    # callbacks require a separately implemented and validated request handler.
    req['status']='confirmed';req['selection']=selection;return req


def _index(values,value):
    return next((i for i,x in enumerate(values) if equal(x,value,True)),-1)


def _lookup(e,t,scale=1,wildcard=False,field=None,total=False):
    key=_get(t,field) if field else t;result=0
    for i in range(0,len(e)-1,2):
        if equal(e[i],key) or wildcard and equal(e[i],-1):
            if not total:return number(e[i+1])*scale if scale!=1 else e[i+1]
            result=js_add(result,e[i+1])
    return number(result)*scale if scale!=1 else result


def _rng(ctx):return (ctx or {}).get('rng') or random

def _pick(values,ctx):return _rng(ctx).choice(values) if values else None


def _guard(spec,t):
    return spec.get('guard')=='defined' and t is None or spec.get('guard')=='truthy' and not truth(t)


def execute(deep,ctype,values,params=None,factor=None,ctx=None):
    """Execute a single effect with invocation-local manager context."""
    ctx=context_of(ctx);token=_ACTIVE_CONTEXT.set(ctx)
    try:return _execute(deep,ctype,values,params,factor,ctx)
    finally:_ACTIVE_CONTEXT.reset(token)


def _execute(deep,ctype,values,params=None,factor=None,ctx=None):
    spec=_specs().get(str(ctype))
    if spec is None:
        try:
            from card_effects_inventory import TYPES as _INV_TYPES, execute as _inv_execute
            if int(ctype) in _INV_TYPES:
                return _inv_execute(deep,int(ctype),values,params,factor,context_of(ctx))
        except (ValueError,TypeError):
            pass
        raise UnsupportedCardEffect(ctype)
    e=list(values) if isinstance(values,(list,tuple)) else values
    if e is None:e=[]
    if not isinstance(e,list):raise InvalidCardEffectArguments('Effect values must be an array')
    t=params;a=factor;ctx=context_of(ctx);kind=spec['kind']
    if _guard(spec,t):return spec.get('missing',0 if spec.get('guard')=='defined' else None)
    if kind=='manual':return _manual(deep,int(ctype),e,t,a,ctx)
    if kind=='mutation':
        from card_effects_mutations import execute as mutation_execute
        return mutation_execute(deep,int(ctype),e,t,a,ctx)
    if kind=='role_effect':
        from card_effects_roles import execute as role_execute
        return role_execute(deep,int(ctype),e,t,a,ctx)
    if kind=='pure_value':
        from card_effects_values import execute as value_execute, UNDEFINED
        result=value_execute(deep,int(ctype),e,UNDEFINED if t is None else t,UNDEFINED if a is None else a,ctx)
        return None if result is UNDEFINED else result
    if kind=='calculated_user':
        for i in range(0,len(e),3):
            parts=[_get(e,i),_get(e,i+2),_get(e,i+1)] if spec['swap'] else e[i:i+3]
            _assign_attr(deep,_user(deep),e[i],calcu_attr_result(deep,parts,t,ctx),ctx=ctx)
        return None
    if kind=='role_choice_update':
        tail=e[1:]
        if equal(_get(e,0),0):
            for i in range(1,len(tail),3):role_update(deep,t,_get(e,i),_get(e,i+1),equal(_get(e,i+2),1),True)
        else:
            i=3*_rng(ctx).randrange(len(tail)//3)
            role_update(deep,t,_get(tail,i),_get(tail,i+1),equal(_get(tail,i+2),1),True)
        return None
    if kind=='role_type_update':
        role=_get(t,'role')
        if role is None:raise InvalidCardEffectArguments('Source role-type update requires params.role')
        for i in range(0,len(e),4):
            if equal(e[i],_get(role,'type')):role_update(deep,_get(role,'id'),e[i+1],calcu_attr_result(deep,e[i+1:i+4],t,ctx),True,True)
        return None
    if kind=='raw_pair_add':
        for i in range(0,len(e),2):
            old=_get(t,e[i]);value=_get(e,i+1)
            if old is None:result='undefined'+js_string(value) if isinstance(value,(str,list,dict)) else math.nan
            elif value is None:result=js_string(old)+'undefined' if isinstance(old,(str,list,dict)) else math.nan
            else:result=js_add(old,value)
            _put(t,e[i],result)
        return None
    if kind=='role_query':
        conditions=[_split(x,'#') for x in e] if spec['string_groups'] else [e]
        return [r for r in roles(deep) if number(_get(r,'shouming'))>0 and not equal(_get(r,'state'),1) and (not conditions or any(is_attr_condition(deep,r,c,ctx=ctx) for c in conditions))]
    first=_get(e,0)
    if kind=='first':return first
    if kind=='scale_first':return number(first)*spec['scale']
    if kind in ('array','array_or_empty'):return e
    if kind=='guard_array':return 0 if t is None else e
    if kind=='first_plus_one':return js_add(first,1)
    if kind=='first_or_zero':return first if truth(first) else 0
    if kind=='floor_first':
        value=js_floor(math.nan if first is None else first)
        return value if truth(value) else 0
    if kind=='nonnegative_first_plus_one':return max(number(first),0)+1
    if kind=='percent_lower_bound':return .01*max(number(first),-100)
    if kind=='constant':return spec['value']
    if kind=='first_equals_one':return equal(first,1)
    if kind=='first_strict_one':return equal(first,1,True)
    if kind=='guard_first':return 0 if t is None else first
    if kind in ('membership','guard_membership','guard_bool_membership','none_or_membership','guard_membership_wildcard'):
        if t is None and kind=='none_or_membership':return 1
        if t is None and kind=='guard_bool_membership':return False
        if t is None and kind.startswith('guard_'):return 0
        return _index(e,t)>=0 or kind=='guard_membership_wildcard' and _index(e,-1)>=0
    if kind=='multiply_param':return math.nan if t is None else number(t)*number(first)
    if kind=='match_strict_array':return e if equal(t,first,True) else None
    if kind=='random_value':return _pick(e,ctx)
    if kind=='random_chance':return _rng(ctx).randrange(100)<number(first)
    if kind=='random_one_to_first':return _rng(ctx).randrange(1,int(number(first))+1)
    if kind in ('random_pair','guard_random_pair'):
        if t is None and kind=='guard_random_pair':return 0
        return _pick([e[i:i+2] for i in range(0,len(e),2)],ctx)
    if kind=='flag_random_chance':return _rng(ctx).randrange(100)<number(first) if t=='cardFlag' else None
    if kind=='param_equals_first':return 0 if t is None else e[1] if equal(t,first) else 0
    if kind=='param_at_least_first':return 0 if t is None else e[1] if compare(t,3,first) else 0
    if kind=='param_or_wildcard_percent':return .01*number(e[1]) if equal(first,-1) or equal(first,t) else 0
    if kind=='optional_param_first':return first if len(e)<2 or e[1] is None or equal(t,e[1]) else 0
    if kind=='guard_round_mod':return 0 if t is None else js_mod(_user(deep).get('huihe'),first)==0
    if kind=='round_mod_scale':return js_mod(_user(deep).get('huihe'),first)*number(e[1])
    if kind=='user_attr_compare_first':return compare(_user(deep).get(spec['key']),spec['cmp'],first)
    if kind=='month_index':return _get(e,_user(deep).get('month'))
    if kind in ('user_attr_membership','user_attr_not_membership'):
        v=_index(e,_user(deep).get(spec['key']))>=0
        return not v if kind=='user_attr_not_membership' else v
    if kind=='pair_lookup':return 0 if t is None and spec.get('guard')=='defined' else _lookup(e,t,spec.get('scale',1))
    if kind=='pair_sum':return 0 if t is None and spec.get('guard')=='defined' else _lookup(e,t,spec.get('scale',1),spec.get('wildcard',False),spec.get('field'),True)
    if kind=='awakening':
        if t is None:return 0
        if t=='cardFlag':return get_card_huihe(deep,spec['counter'])
        if t=='success':
            set_card_huihe(deep,spec['counter'])
            if spec.get('animate',True):_request(deep,'awakening_animation',ctype)
        return None
    if kind=='formation':
        if t is None:return 1
        if truth(_get(t,'flag')):t=_get(t,'flag')
        if t=='cardFlag':return get_card_huihe(deep,spec['counter'])
        if t=='fight':set_card_huihe(deep,spec['counter'])
        elif t=='finish':set_card_huihe(deep,spec['counter'],0,False)
        return None
    if kind=='object_attr':
        targets={'user':_user(deep),'param':t,'param_role':_get(t,'role'),'country1':country(deep,1)}
        factor_target=t if spec.get('factor_target')=='param' else _get(t,'obj') if spec.get('factor_target')=='param_obj' else None
        object_attr_add(deep,targets[spec['target']],e,spec['stride'],factor_target)
        return e if spec.get('return')=='array' else 1 if spec.get('return')=='one' else None
    if kind=='all_city_attr':
        for c in cities(deep):
            if equal(c.get('guishu'),1):object_attr_add(deep,c,e,spec['stride'])
        return None
    if kind in ('factor_attr_condition','user_attr_condition'):
        if t is None:return 0
        obj=_get(a,spec.get('field')) if kind=='factor_attr_condition' else _user(deep)
        return is_attr_condition(deep,obj,e) if truth(obj) else 0
    if kind=='set_user_first':
        _assign_attr(deep,_user(deep),spec['key'],first,spec.get('add',True));return spec.get('return')
    if kind=='set_user_pairs':
        for i in range(0,len(e)-1,2):_assign_attr(deep,_user(deep),e[i],e[i+1],spec['add'])
        return None
    if kind=='set_user_param':
        for key in e:_assign_attr(deep,_user(deep),key,t)
        return spec.get('return')
    if kind=='delegate':
        result=execute(deep,spec['type'],e,t,a,ctx)
        return None if spec.get('discard') else result
    if kind=='ui_request':
        _request(deep,'ui',ctype,ui=spec['ui'],payload=first if spec.get('payload')=='first' else None,callback_status='remaining')
        return None
    raise UnsupportedCardEffect(ctype,kind)


def apply(deep,ctype,params=None,factor=None,ctx=None):
    if not truth((deep.get('UserInfoManager') or {}).get('uid')):return 0
    cfg=_table('cd_card__cfg').get(str(ctype))
    if cfg is None:return 0
    from card_effects_aggregation import collect_entries, combine_entries
    ctx=context_of(ctx)
    entries=collect_entries(deep,ctype,factor,ctx,ctx.get('card_types'))
    combined=combine_entries(deep,ctype,entries,params=factor,factor=factor,ctx=ctx)
    if not combined or len(combined)<=1:return 0
    return execute(deep,ctype,combined[1:],params,factor,ctx)


def set_user_info(deep,key,value,add=True,ctx=None):
    """Ordinary setter, including card chains; `$setUserInfo` is `_assign_attr`."""
    ctx=context_of(ctx);u=_user(deep)
    if key not in u or value is None or _is_num(value) and math.isnan(value):return None
    depth=ctx.get('_user_set_depth',0)
    if depth>64:raise UnsupportedCardEffect('setUserInfo','recursive card chain exceeds 64')
    child={**ctx,'_user_set_depth':depth+1}
    effect=ctx.get('apply_card_effect')
    def call(typ,params=None,factor=None):
        return effect(deep,typ,params,factor,child) if effect else apply(deep,typ,params,factor,child)
    if key=='shouming':
        if truth(call(150)) and add and number(value)>0:
            _request(deep,'toast',150,message_key='lifespan_increase_blocked');return None
    elif key=='huangwei' and add:
        rate=call(178)
        if truth(rate) and number(value)>0:value=js_floor(number(value)*(1+number(rate)))
        if number(value)<0:
            glob=global_record(deep,True)
            _put(glob,'34' if _rows(_get((deep.get('storageData') or {}).get('saveData') or {},29,{})) else 'sub_huangwei',True)
        call(1702,value)
    elif key=='kuaile':
        rate=call(186)
        if truth(rate) and add and number(value)<0:value=js_floor(number(value)*(1+number(rate)))
    elif key=='tili' and add and number(value)<0:
        call(243,value)
        if number(u.get('huaiYunHuiHe'))>0:
            node=ctx.get('pregnancy_node')
            if node is None:raise UnsupportedCardEffect('setUserInfo','pregnancy_node')
            node(7)
    if add and not equal(value,0):
        rate=call(1323,factor={'attr':key,'attrSign':value})
        if truth(rate):value=js_floor((number(rate)+1)*number(value))
        value=js_add(value,call(199,key))
        call(535,{'type':key,'value':value})
        call(662,{'type':key,'value':value})
    _assign_attr(deep,u,key,value,add,ctx)
    if number(value)>0 and add:
        call(273,key);call(260,key)
        for typ in (303,306,350):call(typ,{'type':key,'value':value})
        call(1317)
    if add:
        call(274,{'type':key,'value':value},{'attrSign':value})
        call(939,{'key':value},{'attrSign':value})
        call(1005,{'type':key,'value':value},{'attrSign':value})
        call(2001,True,{'attr':key,'attrSign':value,'node':7})
    return u


def _apply_card(deep,ctype,params=None,factor=None,ctx=None):
    ctx=context_of(ctx)
    callback=ctx.get('apply_card_effect')
    return callback(deep,ctype,params,factor,ctx) if callback else apply(deep,ctype,params,factor,ctx)


def transform_attr_add(obj,key,value,add=True):
    """Original path writer stops at the first scalar, not necessarily the leaf."""
    current=obj
    for part in str(key).split('#'):
        old=_get(current,part)
        if not isinstance(old,(dict,list)):
            _put(current,part,js_add(math.nan if old is None else old,value) if add else value)
            break
        current=old
    return obj


def city_data_update(deep,target,key,value,add=True,ctx=None,direct=False):
    c=city(deep,target) if _is_num(target) else target
    if c is None:return None
    if '#' in str(key):return transform_attr_add(c,key,value,add)
    if not direct:
        if truth(_apply_card(deep,362,key,{'city':c,'attr':key,'attrSign':value},ctx)):return None
        if add and not equal(value,0):
            changes=ScriptArray();_put(changes,key,value)
            extra=_apply_card(deep,665,changes,{'attrSign':value,'attr':key,'city':c},ctx)
            value=js_add(value,extra)
            _apply_card(deep,802,{'city':c,'key':key,'value':value},{'attrSign':value,'attr':key},ctx)
    _assign_attr(deep,c,key,value,add,ctx)
    return _get(c,key)


def add_money(deep,value,action=0,params=None,ctx=None):
    if not truth(value):return None
    if not equal(action,0):
        estate=(ctx or {}).get('huang_zhuang_money_add')
        if estate is None:raise UnsupportedCardEffect('addMoney','huang_zhuang_money_add')
        value=estate(deep,value,action,params,ctx or {})
    set_user_info(deep,'money',js_floor(value),ctx=ctx)
    return None


def _all_city_add(deep,key,val,add=True,ctx=None):
    if equal(val,0):return None
    for c in cities(deep):
        if equal(c.get('guishu'),1):city_data_update(deep,c,key,val,add,ctx)


def _split(s,sep='$'):
    if s is None:return []
    if isinstance(s,list):return s
    if _is_num(s):return [s]
    result=[]
    for x in str(s).split(sep):
        value=number(x)
        result.append(x if math.isnan(value) else int(value) if math.isfinite(value) and value==int(value) else value)
    return result


def _role_by_mingren(deep,mid,typ=None):
    for r in roles(deep):
        if equal(r.get('mingren_id'),mid) and (typ is None or equal(r.get('mingren_type'),typ)):return r
    return None


def _card_rows(deep):
    from card_effects_aggregation import _cards
    return _cards(deep)


def _card_match(deep,cid,typ,mode='now',ctx=None):
    from card_effects_aggregation import card_is_used
    return card_is_used(deep,cid,typ,mode,ctx)


def _manual(d,k,e,t,a,ctx):
    u=_user(d);first=_get(e,0)
    guarded={4,6,12,24,93,116,140,151,185,188,205,209,215,222,230,244,253,259,277,278,306,313,314,317,327,335,337,338,341,342,357,365,366,367,372,380,388,399,406,408,409,410,419,427,429,436,439,453,454,455,463,464,479,480,484,509,510,511,512,516,525,528,548,569,602,607,609,611,617,618,633,639,653,672,673,675,687,696,731,743,752,753,755,781,792,793,809,884,891,894,895,899,932,939,945,951,961,976,978,1013,1023,1042,1059,1131,1137,1184,1223,1268,1292,1300,1320,1355,1356,1376,1482,1548,1600,1622,1651,1726,1753,1789,1804,1911,1984,2000,2021,2037,2089,2255,2263,2336,2385,2387,2467,3001,3150}
    if t is None and k in guarded:
        return False if k in (1600,1651) else None if k in (215,259,1320,1376,1622,1753,1789,1911,1984,2021) else 0
    if k==1:
        if t is None:return 0
        groups=[[]]
        for value in e:
            if _is_num(value):groups[-1].append(value)
            else:
                last=groups[-1].pop() if groups[-1] else None
                groups.append([last]+_split(value));groups.append([])
        return sum(.01*number(group[0]) for group in groups if group and (len(group)<=1 or _index(group[1:],t)>=0))
    if k==243:
        if t is None:return 0
        if not truth(apply(d,242,243,ctx=ctx)) and equal(u.get('time'),first):_assign_attr(d,u,'tili',e[2] if equal(t,0) else number(t)*(number(e[1])-1))
        return 0
    if k==567:
        if t is None:return 0
        for i in range(0,len(e),3):role_update(d,t,e[i],e[i+1],equal(e[i+2],1),True,True)
        return None
    if k==630:
        if t is None:return 0
        for value in e:
            row=_split(value);ix=2*_rng(ctx).randrange(len(row)//2)
            role_update(d,t,_get(row,ix),_get(row,ix+1),True,True)
        return None
    if k==975:
        if t is None:return 0
        for i in range(0,len(e),3):set_user_info(d,e[i+1],number(role_attr(d,t,e[i]))*number(e[i+2]),ctx=ctx)
        return None
    if k==1018:return next((r for r in t if equal(_get(r,'level'),first) and equal(_get(r,'flag'),_get(e,1))),None) if t is not None else None
    if k==1067:
        if t is None:return 0
        for i in range(0,len(e),5):role_update(d,t,e[i],js_add(calcu_attr_result(d,e[i+1:i+4],u),transform_attr(d,u,e[i+1])),truth(e[i+4]),True)
        return None
    if k==1311:
        if t is not None:object_attr_add(d,t,e)
        return None
    if k==1569:
        tail=e[3:]
        for i in range(0,len(tail),2):
            if equal(_get(tail,0),t):return js_string(_get(tail,i+1))
        return js_string(_get(e,js_mod(number(get_card_huihe(d,1564))-1,3)))
    if k==4:return _lookup(e,t,.01,field='type',total=True)
    if k==6:return (1 if _index(e,_get(t,'type'))>=0 else 0) if len(e)>1 else max(0,number(first))+1
    if k==12:
        if truth(_get(t,'get')):return first
        vals=['zhongcheng',first,1];object_attr_add(d,_get(t,'role'),vals,3,t);return vals
    if k==13:
        for r in roles(d):
            if equal(r.get('type'),3):_assign_attr(d,r,'yexin',first)
        return None
    if k in (19,21,44):_all_city_add(d,{19:'minxin',21:'zhuangding',44:'renkou'}[k],first,ctx=ctx);return None
    if k==24:
        c=country(d,1);cap=city(d,_get(c,'capital'));_put(cap,'zhuangding',js_add(_get(cap,'zhuangding'),first));return None
    if k==36:return _rng(ctx).randrange(1,int(number(first))+1)
    if k==47:
        for i in range(0,len(e)-1,2):
            c=country(d,e[i])
            if c is not None:c['name']=e[i+1]
        return None
    if k==49:
        selected=[r for r in roles(d) if is_attr_condition(d,r,e) and number(r.get('id'))>=0]
        handler=ctx.get('dead_role')
        if selected and handler is None:raise UnsupportedCardEffect(k,'dead_role lifecycle')
        for role in selected:handler(d,role,ctx)
        return None
    if k in (61,365,406,427,463):return _lookup(e,t)
    if k in (86,1268):return _pick([e[i:i+2] for i in range(0,len(e),2)],ctx)
    if k==93:return [min(js_floor(js_div(_get(t,0),_get(t,1))),number(first))]
    if k==101:return first if len(e)<2 or equal(t,e[1]) else 0
    if k==116:return .01*number(e[1]) if number(_get(_get(t,'nongye'),0))>=number(first) else 0
    if k==140:return .01*number(first) if len(e)<=1 or _index(e[1:],t)>=0 or _index(e[1:],-1)>=0 else 0
    if k==148:return any(equal(x,t) for x in e)
    if k in (151,1013):return _lookup(e,t,.01,True,'type' if k==151 else None,True)
    if k==157:return _lookup([_get(['chengzhen','nongye','shangye','kuangye'],e[i]) if i%2==0 else e[i] for i in range(len(e))],t,.01)
    if k in (172,569):return _index(e,-1)>=0 or _index(e,t)>=0
    if k==185:
        c=city(d,t) if not isinstance(t,dict) else t
        for i in range(0,len(e)-1,2):city_data_update(d,c,e[i],e[i+1],ctx=ctx)
        return None
    if k==188:
        if len(e)<2:add_money(d,first,ctx=ctx)
        else:object_attr_add(d,u,e,2)
        return None
    if k==193:return 1
    if k in (197,419,484):
        for i in range(0,len(e)-1,2):_assign_attr(d,u,e[i],e[i+1],k==484)
        return None
    if k in (198,199,292,372,1059):return _lookup(e,t,wildcard=k==292,total=True)
    if k in (205,209):
        stride=2 if k==205 else 3
        for i in range(0,len(e),stride):
            if equal(t,e[i]):return e[i+1:i+stride]
        return 0
    if k==215:
        add_money(d,first,ctx=ctx);u['jisi']=e[1];_all_city_add(d,'minxin',e[2],ctx=ctx);return None
    if k in (222,479):
        key=_pick(e[1:],ctx);_assign_attr(d,u,key,first)
        return {'key':key,'value':first} if k==222 else None
    if k==223:return e[1:] if truth(t) and equal(_get(t,'xing'),first) else 0
    if k in (224,225):
        val=.1*number(transform_attr(d,u,'wenxue'))+.02*number(transform_attr(d,u,'huangwei'))
        return val if k==224 else e[1:] if val>=number(first) else 0
    if k==230:return [_pick(e[2:],ctx),e[1]] if number(_get(t,'star'))>=number(first) else None
    if k in (234,237):
        for i in range(len(e)-1,-1,-2):
            if compare(transform_attr(d,u,'huangwei'),1 if k==234 else 3,_get(e,i-1)):return number(e[i])*.01 if k==237 else e[i]
        return 0
    if k==244:return e[int(first)+1:] if truth(t) and _index(e[1:int(first)+1],_get(t,'mingren_id'))>=0 else 0
    if k==248:
        if t=='anjian':_all_city_add(d,'minxin',first,ctx=ctx);_assign_attr(d,u,'huangwei',e[1])
        return 1
    if k==253:return e[1] if equal(t,first) else 0
    if k==258:
        val=math.floor((len([c for c in cities(d) if equal(c.get('guishu'),1)])-number(first))/number(e[1]))*number(e[2])
        return max(number(e[3]),min(0,val))
    if k==259:return _lookup(e,t,.01,True,total=True) if t is not None else None
    if k==276:
        for key in e[1:]:
            _,hi=_field_bounds(d,u,key,'user')
            if number(u.get(key))<hi:return 0
        return first
    if k==277:return e[:2] if len(e)<=2 or _index(e[2:],t)>=0 else 0
    if k==278:return first if any(equal(x,_get(t,'type')) for x in e[1:]) else 0
    if k in (282,290,291):return compare(u.get('huihe'),{282:4,290:1,291:0}[k],first)
    if k==288:return _index(e,u.get('month'))<0 if len(e)>1 else first
    if k in (297,298):
        if t=='cardFlag':return get_card_huihe(d,k)
        if t=='success':
            set_card_huihe(d,k)
            if k==298:_assign_attr(d,u,'daode',first,False)
            else:
                _assign_attr(d,u,'huangwei',first);_assign_attr(d,u,'daode',e[1])
                queen=next((r for r in roles(d) if equal(r.get('type'),31)),None)
                if queen:
                    for r in roles(d):
                        if equal(r.get('type'),3) and number(r.get('guanzhi'))>2:r['paixi']=queen.get('paixi')
            _request(d,'awakening_animation',k)
        return 0
    if k==306:
        for i in range(0,len(e)-1,2):
            if equal(_get(t,'type'),e[i]):_assign_attr(d,u,e[i],number(_get(t,'value'))*(number(e[i+1])-1))
        return None
    if k==309:
        for i in range(0,len(e),5):
            r=_role_by_mingren(d,e[i],e[i+1])
            if r is not None:object_attr_add(d,r,[e[i+2],e[i+3],0,e[i+4]])
        return None
    if k in (313,317):return 1 if (_index(e,t)>=0)==(k==313) else 2
    if k==314:return e[:4] if _index(e[4:],t)>=0 else 0
    if k==327:
        if equal(_get(t,'jinChen'),1):_assign_attr(d,u,'wenxue',first);_put(t,'qinmi',js_add(_get(t,'qinmi'),e[1]))
        return None
    if k==335:
        val=math.floor((number(first)-number(u.get('shuilv_val')))/number(e[1]))*number(e[2]);_put(t,'minxin',js_add(_get(t,'minxin'),val));return val
    if k==337:
        c,key=t;names=['','nongye','shangye','kuangye']
        for i in range(0,len(e)-1,2):
            if names[int(e[i])]==key:_put(c[key],0,js_add(_get(c[key],0),e[i+1]))
        return None
    if k in (338,362,601,607,609,617,618,639,653,686,2002):return _index(e,t)>=0
    if k==341:return _lookup(e,_get(_table('cd_city__type'),_get(t,'type')),.01)
    if k==342:_all_city_add(d,'minxin',first,ctx=ctx);_assign_attr(d,u,'daode',e[1]);return None
    if k==354:
        from card_effects_aggregation import card_records, _using
        found=[r for r in card_records(d,ctx) if equal(r.get('type'),2) and _using(r,u.get('huihe'))]
        return True if found else None
    if k==357:
        for i in range(0,len(e)-1,2):_all_city_add(d,e[i],e[i+1],ctx=ctx)
        return None
    if k==359:return _index(e,u.get('month'))<0
    if k in (366,408,409,410,429,675,743,753,755,1804):
        target=u if k in (408,409,410,755) else _get(t,'role') if k in (743,753) else t
        stride=2 if k in (366,408,409,410,429) else 3 if k in (753,755) else 4
        object_attr_add(d,target,e,stride,_get(t,'obj') if k==743 else t if k in (753,755) else None)
        return 1 if k in (366,1804) else e if k in (408,409,410,753,755) else None
    if k in (367,380,752):
        if k==752 and t=='show':return e
        for i in range(0,len(e)-1,2):_put(t,e[i],js_add(_get(t,e[i]),e[i+1]))
        return e if k==367 else None
    if k==369:return any(compare(u.get(e[i]),3,e[i+1]) for i in range(0,len(e)-1,2))
    if k==386:return math.floor(number(u.get(first))/number(e[1]))*number(e[2])
    if k==388:object_attr_add(d,u,e,2);return None
    if k==396:return _index(e,u.get('time'))>=0
    if k==399:return e[1] if compare(t,3,first) else 0
    if k==418:return _index(e,u.get('jubenId'))>=0
    if k==425:return _get(e,u.get('month'))
    if k in (436,976):
        n=math.floor(number(t)/number(first))
        for i in range(1,len(e)-1,2):
            if k==436:_all_city_add(d,e[i],n*number(e[i+1]),ctx=ctx)
            else:_assign_attr(d,u,e[i],n*number(e[i+1]))
        return None
    if k in (439,978,1292):
        for i in range(0,len(e)-1,2):_assign_attr(d,u,e[i],number(t)*number(e[i+1]))
        return None
    if k==440:set_card_huihe(d,440,0,False);return first
    if k in (449,451):
        hits=[_card_match(d,e[i],e[i+1],'ever' if k==449 else 'owned',ctx) for i in range(0,len(e)-1,2)]
        return int(all(hits) if k==449 else any(hits))
    if k==453:return int(equal(_get(t,'palaceId'),first) and _index(e[1:],_get(t,'id'))>=0)
    if k in (454,455):return int(_index(e,_get(t,'id' if k==454 else 'palaceId'))>=0)
    if k==458:return _lookup(e,math.floor(number(u.get('month'))/3),.01)
    if k==464:return first if _index(e[1:],t)>=0 else 0
    if k==480:return e
    if k in (509,510,511,512,696,894,932,1023,1131,1137,1184,1548,2037,2467,2514,3001,3155):
        fields={509:'role',511:'city',512:'juntuan',696:'suicong',894:'chenziskill',932:'soilder',1023:'duixiang',1131:'cardTb',1137:'miTanTb',1184:'zhenbao',1548:'role1',2037:'buff',2467:'shizu',2514:'pet',3001:'shipData',3155:'zongzu'}
        obj=u if k==510 else _get(a,fields[k])
        return is_attr_condition(d,obj,e) if truth(obj) else obj if k==696 else 0
    if k==516:return _card_match(d,first,e[1],ctx=ctx)
    if k==525:
        v=_get(a,'zouZheId');return _index(e,v)>=0 if v is not None else 0
    if k in (528,548,809):
        if k==548:return first if equal(e[1],0) else math.floor(.01*number(first)*number(t))
        return sum(math.floor(.01*number(e[i])*number(t)) if (equal(e[i+1],1) if k==809 else not equal(e[i+1],0)) else number(e[i]) for i in range(0,len(e)-1,2))
    if k==558:
        if t=='cardFlag':return compare(get_card_huihe(d,k),e[1],first)
        if t=='success':set_card_huihe(d,k)
        return None
    if k==590:return _lookup(e,t,.01)
    if k==602:return [v for v in t if _index(e,v)<0]
    if k==611:
        hit=_index(e,t)>=0
        if hit:_request(d,'toast',k,message_key='original_card_effect_611')
        return hit
    if k==633:return compare(_get(a,'fightType'),e[1],first)
    if k==665:
        if t is None:return None
        return sum(calcu_attr_result(d,e[i:i+3],t) for i in range(0,len(e),3) if _get(t,e[i]) is not None)
    if k==672:
        for i in range(0,len(e)-1,2):
            if equal(t,e[i]):return .01*number(e[i+1])
        return None
    if k==673:
        for i in range(0,len(e)-1,2):
            if equal(t,e[i]):add_money(d,e[i+1],ctx=ctx)
        return None
    if k==679:return 1 if t is None else _index(e,t)>=0
    if k in (687,945,961):
        if k==687 and not truth(a):return 0
        v=_get(a,{687:'chufa',945:'bingzhong',961:'attr'}[k])
        return _index(e,v)>=0 if v is not None else None if k==945 else 0 if k==961 else False
    if k==713:
        v=_get(a,'fightResult');return 0 if v is None else compare(v,e[1],first)
    if k==717:
        rows=[_split(x) for x in e]
        if len(rows)%2:raise InvalidCardEffectArguments('Effect 717 requires condition/update pairs')
        for r in roles(d):
            for i in range(0,len(rows),2):
                if number(r.get('shouming'))>0 and is_attr_condition(d,r,rows[i]):object_attr_add(d,r,rows[i+1])
        return None
    if k==731:return number(u.get('huihe'))%number(first)==0
    if k==746:return _index(e,u.get('month'))>=0
    if k in (764,779):return _rng(ctx).randrange(100)<number(first) if k==779 or t=='cardFlag' else None
    if k==781:
        key='jundui' if equal(first,1) else first;_assign_attr(d,u,key,t);return equal(first,1) or equal(first,'jundui')
    if k==802:
        if t is None:return 0
        record=get_card_huihe(d,802)
        if not isinstance(record,dict):record={}
        c=_get(t,'city');key=_get(t,'key');value=_get(t,'value');cid=_get(c,'id')
        per_city=_get(record,cid)
        if not truth(per_city):per_city={};_put(record,cid,per_city)
        for i in range(0,len(e),4):
            if equal(e[i],key):
                prior=_get(per_city,key,0);total=js_add(prior if truth(prior) else 0,value)
                remainder=js_mod(total,e[i+1]);count=js_floor(js_div(total,e[i+1]))
                city_data_update(d,c,e[i+2],number(e[i+3])*count,ctx=ctx,direct=True)
                _put(per_city,key,remainder);set_card_huihe(d,802,record,False)
        return None
    if k==792:return int(any(equal(x,t) for x in e))
    if k==793:return next((v for i,v in enumerate(e) if equal(i,t)),0)
    if k in (824,825):
        slot=824 if k==824 else 825;record=get_card_huihe(d,slot)
        if not isinstance(record,dict):record={}
        if t is None:return None if k==825 else 0
        if t=='huihe':set_card_huihe(d,slot,{},False)
        elif t=='cardFlag':return None if k==825 else _get(record,_get(_get(a,'country'),'id')) if truth(_get(a,'country')) else 0
        else:_put(record,t,True);set_card_huihe(d,slot,record,False)
        return None
    if k==884:
        for i in range(0,len(e),3):
            if truth(_get(t,e[i])):return calcu_attr_result(d,e[i:i+3],t)
        return 0
    if k==891:object_attr_add(d,u,[math.floor(number(v)*number(t)) if i%2 else v for i,v in enumerate(e)],2);return None
    if k==895:
        for i in range(0,len(e),3):
            if equal(t,e[i]):return math.floor(number(transform_attr(d,u,e[i+1]))*number(e[i+2])*.01)+1
        return None
    if k==899:
        if t=='cardFlag':return number(get_card_huihe(d,k))>0
        if t=='huihe':set_card_huihe(d,k,-1)
        elif t=='success':set_card_huihe(d,k,first,False)
        return None
    if k==902:return is_attr_condition(d,((d.get('cardEvent') or {}).get('triggerKaiGuan') or {}),e)
    if k==939:
        for i in range(0,len(e)-1,2):
            if truth(_get(t,e[i])):_assign_attr(d,u,e[i],math.floor(number(_get(t,e[i]))*number(e[i+1])*.01))
        return None
    if k in (951,2385,2387):
        for key in e:_assign_attr(d,u,key,t)
        return 1
    if k==979:return sum(number(transform_attr(d,u,e[i]))*number(e[i+1])*.01*.01 for i in range(0,len(e)-1,2))
    if k==984:return _lookup(e,transform_attr(d,u,'nandu'))
    if k==1002:return _pick(e,ctx)
    if k==1042:return compare(_field_bounds(d,u,first,'user')[1],e[2],e[1])
    if k==1078:return {str(e[i]):e[i+1] for i in range(0,len(e)-1,2)}
    if k==1119:
        n=len([c for c in cities(d) if equal(c.get('guishu'),1)])
        for i in range(0,len(e)-1,2):_assign_attr(d,u,e[i],n*number(e[i+1]))
        return None
    if k==1223:
        r=_get(a,'role');return compare(_get(r,first),e[2],_get(r,e[1])) if r is not None else 0
    if k==1249:
        record=get_card_huihe(d,k)
        if not isinstance(record,dict):record={}
        _put(record,first,number(_get(record,first))+1);set_card_huihe(d,k,record,False);return None
    if k in (1250,1251):return .01*min(number(e[2]),number(_get(get_card_huihe(d,1249),first))*number(e[1]))
    if k==1254:return number(t)*number(first)
    if k==1272:return number(u.get('huihe'))%number(first)*number(e[1])
    if k==1300:return False if _get(t,'jundui') is None or _get(t,'maxjundui') is None else number(_get(t,'jundui'))<number(_get(t,'maxjundui'))
    if k==1309:return sum(max(0,math.floor((number(transform_attr(d,u,e[i]))-number(e[i+1]))/number(e[i+2])*number(e[i+3]))) for i in range(0,len(e),4))
    if k==1320:return _index(e,str(t).replace(';',','))>=0
    if k==1342:
        b=next((r for r in _rows((d.get('Build') or {}).get('builddatas')) if equal(r.get('id'),first)),None)
        return is_attr_condition(d,b,e[1:]) if b is not None else 0
    if k in (1350,1351):return e if equal(t,first,True) else None
    if k in (1354,1713):return first if truth(first) else 0
    if k in (1355,1356):
        ix=_index(e,t);return .01*number(e[ix+1]) if 0<=ix<len(e)-1 else math.nan if ix>=0 else 0
    if k in (1359,1361):return equal(first,1)
    if k==1364:return _index(e,t)>=0
    if k==1365:
        if not truth(first):return 0
        c=country(d,first)
        if c is None:return 0
        _put(c,e[1],js_add(_get(c,e[1]),e[2]));return e[2]
    if k==1374:return math.floor(number(first)) if truth(first) else 0
    if k==1376:return _index(e,t)>=0 if truth(t) else None
    if k==1431:return .01*number(transform_attr(d,u,first))*number(e[1])*.01
    if k==1444:return len([c for c in cities(d) if equal(c.get('guishu'),first)])
    if k==1445:return js_add(first,1)
    if k==1482:return first
    if k==1577:
        counts=_counter_map(d,True)
        for i in range(0,len(e),3):
            old=_get(counts,e[i],0);old=old if truth(old) else 0
            v=js_add(old,e[i+1]) if truth(e[i+2]) else e[i+1]
            dynamic=_get(_table('cd_dynamicVal__cfg'),e[i])
            if not isinstance(dynamic,dict):raise InvalidCardEffectArguments(f'Dynamic table missing: {e[i]}')
            _put(counts,e[i],min(number(dynamic.get('max')) if truth(dynamic.get('max')) else float('1.7976931348623157e308'),number(v)))
        return None
    if k==1578:return compare(_get(_counter_map(d),first,0),e[2],e[1]) if t is not None else None
    if k==1589:return math.floor(number(transform_attr(d,u,'huangwei'))/number(first)) or 1
    if k==1600:return _index(e,_get(t,'xing'))>=0
    if k==1603:return True if equal(first,-1) else _index(e,_get(_get(a,'juntuan'),'bingzhong'))>=0
    if k==1605:return _index(e,_get(_get(a,'bzdata'),'id'))>=0 if _get(a,'bzdata') is not None else False
    if k==1607:return is_attr_condition(d,_get(a,'bzdata'),e) if _get(a,'bzdata') is not None else False
    if k==1622:
        if truth(t):object_attr_add(d,t,_pick([e[i:i+2] for i in range(0,len(e),2)],ctx),2)
        return None
    if k==1651:return _index(e,_get(t,'guanzhi'))>=0 if truth(t) else False
    if k==1652:return first if t=='huihe' else _get(e,1) if t=='max' else None
    if k==1654:return _get(e,1) if t=='huihe' else first if t=='money' else None
    if k in (1680,1681):return equal(first,1,True)
    if k==1700:return equal(_card_match(d,e[1],e[2],ctx=ctx),first)
    if k in (1708,1709,1710,1711):return .01*number(first) if truth(_get(a,'role')) else 0
    if k==1720:return sum(.01*number(e[1]) for i in range(0,len(e)-1,2) if equal(e[i],_get(t,'actionId'))) if t is not None else None
    if k in (1726,1911):
        if not truth(t):return None
        for i in range(0,len(e)-1,2):role_update(d,t,e[i],e[i+1],True,False,k==1726)
        return None
    if k==1742:return math.floor(number(transform_attr(d,u,first))*number(e[1])*.01)
    if k==1753:
        for i in range(0,len(e),3):_assign_attr(d,u,e[i],_rng(ctx).randint(int(e[i+1]),int(e[i+2])))
        return None
    if k==1781:return max(number(first),0)+1
    if k==1787:return .01*sum(_rng(ctx).randint(int(e[i]),int(e[i+1])) for i in range(0,len(e),2))
    if k in (1789,1864,2049,2264):
        if k==1789 and not truth(t):return None
        if k==2264:value=role_attr(d,t,first)
        elif k==2049:
            target=city(d,t) if _is_num(t) else t
            value=transform_attr(d,target,first)
        else:value=_get(t,first)
        v=js_floor((math.nan if value is None else number(value))*number(e[1])*.01)
        return [v] if k in (1864,2049) else v
    if k==1888:
        switches=d.setdefault('cardEvent',{}).setdefault('triggerKaiGuan',{});v=_get(switches,first,0)
        _put(switches,first,js_add(v if truth(v) else 0,e[1]) if equal(e[2],1) else e[1]);return None
    if k==1941:return _index(_get(_get(a,'role'),'buffs',[]),first)>=0 if _get(a,'role') is not None else False
    if k==1984:_put(t,'shuidi',1);return None
    if k==2000:return equal(_get(a,'node'),first)
    if k==2021:
        if not truth(t):return None
        value=0
        for key in e:
            item=_get(t,key);value=js_add(value,item if truth(item) else 0)
        return value
    if k==2085:return [v for i in range(0,len(e),4) for v in e[i:i+2]]
    if k==2089:
        from card_effects_aggregation import card_records, _using
        rows=card_records(d,ctx)
        card=next((r for r in rows if equal(r.get('id'),first) and equal(r.get('type'),e[1]) and _using(r,u.get('huihe'))),None)
        return compare(card.get('use_huihe'),e[3],e[2]) if card else 0
    if k==2124:
        fn=ctx.get('is_account_trigger')
        if not fn:raise UnsupportedCardEffect(k,'isAccountTrigger')
        failed=next((x for x in e if not truth(fn(x))),None)
        return not truth(failed)
    if k==2255:
        for i in range(0,len(e)-1,2):_put(t,e[i],_get(t,e[i+1]))
        return None
    if k in (2263,3150):
        for r in _get(t,'roles',[]) if k==3150 else t:object_attr_add(d,r,e)
        return None
    if k==2335:return .01*max(number(first),-100)
    if k==2336:
        if _get(a,'wupin') is None:return 0
        is_attr_condition(d,_get(a,'wupin'),e);return None
    if k==3002:
        n=_get(_get(a,'ship'),'atkCount');return False if t is None or n is None or first is None else js_mod(n,first)==0 and number(n)>0
    if k==3008:
        obj=d.get('seaWarManager');return is_attr_condition(d,obj,e,True) if obj is not None else False
    if k==3009:return e
    if k==3101:
        for i in range(0,len(e)-1,2):
            if e[i] is None or e[i+1] is None:continue
            fn=ctx.get('set_common_buffs')
            if not fn:raise UnsupportedCardEffect(k,'setCommonBuffs')
            fn(e[i],e[i+1])
        return None
    raise UnsupportedCardEffect(k,'manual branch')
