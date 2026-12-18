# -*- coding: utf-8 -*-
"""Source-bound pure card effect values, implemented with bounded Python handlers.

No original JavaScript interpreter, subprocess, clock, save access or state writes.
UNDEFINED is missing; None is explicit null. Canonical lookups require context.
"""
from __future__ import annotations
import json
import math
from pathlib import Path
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
class _Undefined:
    def __deepcopy__(self,memo):return self
UNDEFINED=_Undefined()
class UnsupportedValueDependency(NotImplementedError):
    def __init__(self, dependency, ctype=None):
        self.dependency=dependency;self.ctype=ctype
        super().__init__(f'Card value dependency: {dependency}; ctype={ctype}')
LookupDependency=UnsupportedValueDependency
class JSInputTypeError(TypeError):pass

def truth(value):
    return not (value is UNDEFINED or value is None or value is False or isinstance(value,(int,float)) and (value==0 or math.isnan(value)) or isinstance(value,str) and value=='')
def number(value):
    if value is UNDEFINED:return math.nan
    if value is None:return 0
    if isinstance(value,bool):return int(value)
    if isinstance(value,(int,float)):return value
    if isinstance(value,(dict,list)):return number(string(value))
    text=value.strip()
    if not text:return 0
    try:
        if text.startswith(('0x','0X','0b','0B','0o','0O')):return int(text,0)
        return float(text)
    except (ValueError,OverflowError):return math.nan

def string(value):
    if value is UNDEFINED:return 'undefined'
    if value is None:return 'null'
    if value is True:return 'true'
    if value is False:return 'false'
    if isinstance(value,str):return value
    if isinstance(value,list):return ','.join('' if x is None or x is UNDEFINED else string(x) for x in value)
    if isinstance(value,dict):return '[object Object]'
    if isinstance(value,float):
        if math.isnan(value):return 'NaN'
        if math.isinf(value):return 'Infinity' if value>0 else '-Infinity'
        if value.is_integer():return str(int(value))
    return str(value)

def get(obj,key):
    if obj is UNDEFINED or obj is None:raise JSInputTypeError('TypeError: nullish property read')
    key=string(key)
    if isinstance(obj,dict):return obj.get(key,UNDEFINED)
    if isinstance(obj,(list,str)):
        if key=='length':return len(obj)
        try:index=int(key)
        except ValueError:return UNDEFINED
        if str(index)!=key or index<0 or index>=len(obj):return UNDEFINED
        return obj[index]
    return UNDEFINED

def strict_equal(left,right):
    if isinstance(left,bool) or isinstance(right,bool):return type(left)==type(right) and left==right
    if isinstance(left,(int,float)) and isinstance(right,(int,float)):return left==right
    if isinstance(left,(dict,list)) or isinstance(right,(dict,list)):return left is right
    return type(left)==type(right) and left==right

def equal(left,right,strict=False):
    if strict:return strict_equal(left,right)
    if left is UNDEFINED or left is None:return right is UNDEFINED or right is None
    if right is UNDEFINED or right is None:return False
    if isinstance(left,bool):return equal(number(left),right)
    if isinstance(right,bool):return equal(left,number(right))
    if isinstance(left,(int,float)) and isinstance(right,str):return left==number(right)
    if isinstance(right,(int,float)) and isinstance(left,str):return number(left)==right
    if isinstance(left,(dict,list)) and not isinstance(right,(dict,list)):return equal(string(left),right)
    if isinstance(right,(dict,list)) and not isinstance(left,(dict,list)):return equal(left,string(right))
    return strict_equal(left,right)

def member(items,value):
    if not isinstance(items,list):raise JSInputTypeError('TypeError: indexOf expects array fixture')
    return any(strict_equal(x,value) for x in items)
def and_value(left,right):return right() if truth(left) else left
def add(left,right):
    if isinstance(left,(list,dict)):left=string(left)
    if isinstance(right,(list,dict)):right=string(right)
    return string(left)+string(right) if isinstance(left,str) or isinstance(right,str) else number(left)+number(right)
def floor(value):
    value=number(value)
    return math.floor(value) if math.isfinite(value) else value

def divide(left,right):
    left,right=number(left),number(right)
    if math.isnan(left) or math.isnan(right):return math.nan
    if right==0:
        if left==0:return math.nan
        return math.copysign(math.inf,left)
    return left/right

def prop_or_undefined(obj,key):
    if obj is UNDEFINED or obj is None:raise JSInputTypeError('TypeError: nullish property read')
    return get(obj,key)

def dep(ctx,name,ctype):
    fn=(ctx or {}).get(name)
    if not callable(fn):raise UnsupportedValueDependency(name,ctype)
    return fn

def js_gt(left,right):
    if isinstance(left,str) and isinstance(right,str):return left>right
    left,right=number(left),number(right)
    return left>right

def js_lt(left,right):
    if isinstance(left,str) and isinstance(right,str):return left<right
    left,right=number(left),number(right)
    return left<right

def table(ctx,name):
    fixtures=ctx.get('tables',{})
    if name in fixtures:return fixtures[name]
    path=ROOT/'tables'/(name+'.json')
    if not path.exists():raise LookupDependency('missing table '+name)
    return json.loads(path.read_text(encoding='utf-8'))

def minimum(*values):
    xs=[number(value) for value in values]
    return math.nan if any(math.isnan(value) for value in xs) else min(xs)

def compare_value(actual,expected,op):
    if equal(op,0):return equal(actual,expected)
    if equal(op,2):return not equal(actual,expected)
    if equal(op,-1):return js_lt(actual,expected)
    if equal(op,1):return js_gt(actual,expected)
    if isinstance(actual,str) and isinstance(expected,str):left,right=actual,expected
    else:left,right=number(actual),number(expected)
    if equal(op,3):return left>=right
    if equal(op,4):return left<=right
    return False

def range_value(value,low,high):
    return low if js_gt(low,value) else high if js_gt(value,high) else value

def _array_find_truthy(items,key):
    if items is UNDEFINED or items is None:raise JSInputTypeError('TypeError: find called on nullish value')
    if not isinstance(items,list):raise JSInputTypeError('TypeError: find expects array fixture')
    for item in items:
        if truth(get(item,key)):return item
    return UNDEFINED

def _array_find_gt_zero(items,key):
    if items is UNDEFINED or items is None:raise JSInputTypeError('TypeError: find called on nullish value')
    if not isinstance(items,list):raise JSInputTypeError('TypeError: find expects array fixture')
    for item in items:
        if js_gt(get(item,key),0):return item
    return UNDEFINED

def _user_info(deep,ctx,ctype):
    if isinstance(ctx,dict) and 'user_info' in ctx:return ctx['user_info']
    if isinstance(deep,dict):
        if 'userInfo' in deep:return deep['userInfo']
        if 'UserInfoManager' in deep:return deep['UserInfoManager']
    raise UnsupportedValueDependency('cdr2.userInfo',ctype)

def _is_role_instance(obj,ctx):
    if isinstance(ctx,dict) and callable(ctx.get('is_role_instance')):
        return bool(ctx['is_role_instance'](obj))
    return isinstance(obj,dict) and bool(obj.get('__role_instance__',False))

def _execute_value(ctype,e,t=UNDEFINED,a=UNDEFINED,ctx=None,deep=None):
    """Bounded source-specific Python handlers; missing stays distinct from null."""
    ctx=ctx or {}
    if ctype==352:
        value=get(e,0)
        return dep(ctx,'get_zouzhe_by_id',ctype)(get(e,1)) if equal(value,2) else value
    if ctype==382:
        return .01*number(_execute_value(383,e,t,a,ctx,deep))
    if ctype==400:
        if not isinstance(deep,dict) or 'UserInfoManager' not in deep:raise UnsupportedValueDependency('UserInfoManager.shuilv_val',ctype)
        wanted=get(e,0);current=get(deep['UserInfoManager'],'shuilv_val')
        if equal(current,wanted):return 0
        delta=number(wanted)-number(current)
        value=-(divide(delta,get(e,1))*number(get(e,2)))
        low=-number(get(e,3)) if value<0 else 0
        high=get(e,3) if value>0 else 0
        return .01*number(low if js_gt(low,value) else high if js_gt(value,high) else value)
    if ctype==500:
        if t is UNDEFINED or t is None:return 0
        country=and_value(a,lambda:get(a,'country'));city=and_value(a,lambda:get(a,'city'))
        cid=get(country,'id') if truth(country) else get(city,'guishu') if truth(city) else 1
        cities=dep(ctx,'get_country_lingdi_by_id',ctype)(cid)
        return compare_value(get(cities,'length'),get(e,0),get(e,1))
    if ctype==546:
        if t is UNDEFINED or t is None:return 0
        for i in range(0,len(e),4):
            if equal(t,get(e,i)):
                role=dep(ctx,'find_role_by_guanzhi',ctype)(get(e,i+1),1)
                if truth(role):return number(dep(ctx,'get_role_data_by_type',ctype)(role,get(e,i+2)))*number(get(e,i+3))
        return UNDEFINED
    if ctype==667:
        roles=dep(ctx,'get_role_list_by_type_and_state',ctype)(1)
        count=0
        for role in roles:
            if equal(get(role,'guanzhi'),1) and number(get(get(role,'zuPu'),'id'))>=0:count+=1
        return number(get(e,0))*count*.01
    if ctype in (741,742):
        if t is UNDEFINED or t is None:return 0
        for i in range(0,len(e),2):
            if equal(t,get(e,i)):return dep(ctx,'get_avg_by_shili_id',ctype)(get(e,i+1),1)
        return UNDEFINED
    if ctype==910:
        return number(dep(ctx,'mingfei_probability',ctype)())*number(get(e,0))
    if ctype==1197:
        ids=dep(ctx,'get_limit_zhenbao_ids',ctype)([],[])
        sign=1 if js_gt(get(e,1),0) else -1
        amount=floor(divide(get(ids,'length'),get(e,0)))*number(get(e,1))
        return minimum(abs(amount),abs(number(get(e,2))))*sign
    if ctype==1252:
        if not equal(t,get(e,0)):return 0
        country=dep(ctx,'get_country_by_id',ctype)(1)
        if not truth(country):return 0
        initial=get(country,'initCity')
        initial_count=get(initial,'length') if truth(initial) else 0
        growth=number(get(get(country,'_lingdi'),'length'))-number(initial_count)
        if growth<=0:return 0
        return minimum(get(e,2),growth*number(get(e,1)))
    if ctype==1253:
        army=dep(ctx,'get_frontline_army',ctype)()
        count=floor(divide(army,get(e,0)))
        return .01*minimum(get(e,2),count*number(get(e,1)))
    if ctype==1327:
        if t is UNDEFINED or t is None:return 0
        value=dep(ctx,'get_city_attr_value',ctype)(t,get(e,0))
        return number(value)*number(get(e,1))*.01*.01
    if ctype==1549:
        value=get(e,0)
        if not equal(value,1):return value
        city_id=get(t,'city')
        city=dep(ctx,'get_city_data',ctype)(city_id)
        return get(city,'jundui') if truth(city) else 0
    if ctype==1746:
        if t is UNDEFINED or t is None:return 0
        army=get(t,'juntuan');attr=get(t,'attr')
        for i in range(0,len(e),3):
            if equal(attr,get(e,i)):
                value=dep(ctx,'get_juntuan_attr_value',ctype)(army,get(e,i+1))
                return floor(number(value)*number(get(e,i+2))*.01)
        return 0
    if ctype==3005:
        if 'ships' not in ctx:raise UnsupportedValueDependency('ships',ctype)
        count=0
        for ship in ctx['ships']:
            if truth(ship) and js_gt(get(get(ship,'data'),'curHp'),0):count+=1
        return number(get(e,0))*count
    if ctype==92:
        rows=dep(ctx,'get_country_lingdi_by_id',ctype)(1)
        if js_lt(get(rows,'length'),get(e,0)):
            return [get(e,3)] if equal(t,'fight') else e
        return 0
    if ctype==137:
        if t is UNDEFINED or t is None:return 0
        if not truth(dep(ctx,'is_now_use_card',ctype)(33,1)):return 0
        famous=get(t,'mingren')
        if not truth(get(famous,0)):return 0
        return e if member(e[1:],get(get(famous,1),'id')) else 0
    if ctype==174:
        used=truth(dep(ctx,'is_use_card',ctype)(get(e,0),get(e,1)))
        return [True,get(e,4),get(e,5)] if used else [False,get(e,2),get(e,3)]
    if ctype==196:
        if t is UNDEFINED or t is None:return 0
        total=0
        for i in range(0,len(e),4):
            key=get(e,i)
            raw=get(t,key)
            if raw is not UNDEFINED and raw is not None:
                total=add(total,dep(ctx,'calcu_attr_result',ctype)(e[i:i+3],t))
        return floor(total)
    if ctype==219:
        country=dep(ctx,'get_country_by_id',ctype)(1)
        city=dep(ctx,'get_city_table_item',ctype)(get(country,'capital'))
        culture=get(city,'culture')
        if equal(t,1) and equal(culture,get(e,0)):return [get(e,1),get(e,2)]
        if equal(t,2) and equal(culture,get(e,3)):return [get(e,4),get(e,5),get(e,6)]
        return 0
    if ctype==304:
        if t is UNDEFINED or t is None:return 0
        target=get(t,0);mode=get(t,1)
        role=dep(ctx,'get_mingchen_by_id',ctype)(get(e,0),get(e,1))
        if not truth(role):return 0
        user=_user_info(deep,ctx,ctype);selected=[]
        for i in range(3,len(e),4):
            if js_lt(get(user,get(e,2)),get(e,i)):
                selected=[get(e,i+1),get(e,i+2),get(e,i+3)];break
        if equal(mode,'replace') and equal(get(selected,0),1):return not equal(get(target,'paixi'),get(role,'paixi'))
        if equal(mode,'clean') and equal(get(selected,1),1):return equal(get(target,'paixi'),get(role,'paixi'))
        if equal(mode,'dead') and equal(get(selected,2),1):return equal(get(target,'paixi'),get(role,'paixi'))
        return 0
    if ctype==305:
        if not _is_role_instance(t,ctx):return 0
        role=dep(ctx,'get_mingchen_by_id',ctype)(get(e,0),get(e,1))
        if truth(role) and equal(get(t,'paixi'),get(role,'paixi')):return number(get(e,2))*.01
        return 0
    if ctype==310:
        for i in range(0,len(e),2):
            if not truth(dep(ctx,'get_mingchen_by_id',ctype)(get(e,i),get(e,i+1),True)):return 0
        return 1
    if ctype==334:
        if t is UNDEFINED or t is None:return 0
        famous=get(get(t,'mingren'),1)
        if truth(famous) and equal(get(famous,'type'),2) and member([2402,2411],get(famous,'id')):return UNDEFINED
        return get(e,0)
    if ctype==347:
        average=dep(ctx,'get_avg_by_shili_id',ctype)('minxin',1)
        if js_gt(average,get(e,0)):
            step=floor(divide(number(average)-number(get(e,0)),get(e,1)))
            amount=number(step)*number(get(e,2))
            return range_value(amount,0,get(e,3))
        return 0
    if ctype==518:
        if t is UNDEFINED or t is None:return 0
        return dep(ctx,'is_cun_dang_trigger',ctype)(get(e,0))
    if ctype==646:
        if t is UNDEFINED or t is None:return 0
        rows=dep(ctx,'get_city_distance_other_citys',ctype)([get(t,'id')],get(e,0))
        return _array_find_truthy(rows,'isMy')
    if ctype==726:
        if t is UNDEFINED or t is None:return 0
        if a is UNDEFINED or a is None:return 0
        sign=get(a,'attrSign')
        if sign is UNDEFINED or sign is None:return 0
        for i in range(0,len(e),2):
            if compare_value(sign,get(e,i),get(e,i+1)):return 1
        return 0
    if ctype==795:
        if t is UNDEFINED or t is None:return 0
        for i in range(0,len(e),5):
            if equal(get(e,i+4),t):
                role=dep(ctx,'get_mingchen_by_id',ctype)(get(e,i),get(e,i+1))
                return number(dep(ctx,'get_role_data_by_type',ctype)(role,get(e,i+3)))*number(get(e,i+2)) if truth(role) else 0
        return 0
    if ctype==855:
        if t is UNDEFINED or t is None:return 0
        country=get(a,'country') if truth(a) else a
        if not truth(country):return 0
        near=dep(ctx,'get_near_countrys',ctype)()
        return member(near,get(country,'id'))
    if ctype==925:
        if t is UNDEFINED or t is None:return 0
        return dep(ctx,'is_relation_attr_role',ctype)(get(t,'source'),get(t,'target'),e)
    if ctype==1074:
        if t is UNDEFINED or t is None:return 0
        army=get(a,'juntuan') if truth(a) else a
        if not truth(army):return 0
        distance=dep(ctx,'get_soldier_atk_distance',ctype)(get(army,'chengshi_id'))
        return compare_value(distance,get(e,0),get(e,1))
    if ctype==1088:
        if t is UNDEFINED or t is None:return 0
        countries=dep(ctx,'get_all_country',ctype)()
        return _array_find_gt_zero(countries,'jingTunHuiHe')
    if ctype==1209:
        if t is UNDEFINED or t is None:return 0
        if not member(e,t):return 0
        roles=dep(ctx,'get_roles_by_type_and_state',ctype)([1])
        count=sum(1 for role in roles if equal(get(role,'sanjiao'),1))
        return minimum(number(count)*number(get(e,0)),get(e,1))
    if ctype==1543:
        if t is UNDEFINED or t is None:return 0
        for i in range(0,len(e),2):
            if equal(get(t,'key'),get(e,i)):
                return dep(ctx,'get_city_attr_value',ctype)(get(t,'city'),get(e,i+1))
        return UNDEFINED
    if ctype==1226:
        if t is not UNDEFINED and t is not None:
            for i in range(0,len(e),2):
                if equal(t,get(e,i)):return [get(e,i+1)]
        return UNDEFINED
    if ctype==1491:
        resolver=ctx.get('get_mingchen_by_id')
        if resolver is None:raise LookupDependency('1491 requires canonical getMingChenById resolver')
        role=resolver(get(e,0))
        return .01*number(get(role,get(e,1))) if truth(role) else 0
    if ctype==167:
        if t is UNDEFINED or t is None:return 0
        famous=get(t,'mingren')
        for i in range(0,len(e),2):
            if truth(famous) and equal(get(famous,0),'名人') and equal(get(get(famous,1),'id'),get(e,i)):return get(e,i+1)
        return 0
    if ctype==383:
        if t is UNDEFINED or t is None:return 0
        famous=get(t,'mingren')
        if not equal(get(famous,0),'名人'):return 0
        return get(e,0) if member(e[1:],get(get(famous,1),'id')) else 0
    if ctype==395:
        if t is UNDEFINED or t is None:return 0
        if not truth(t):return 0
        famous=get(get(t,'jiangling'),'mingren')
        return e[2:] if equal(get(famous,0),'名人') and equal(get(get(famous,1),'id'),get(e,0)) and equal(get(t,'bingzhong'),get(e,1)) else 0
    if ctype==490:
        if t is UNDEFINED or t is None:return 0
        role=and_value(a,lambda:get(a,'role'))
        if not truth(role):return 0
        for i in range(0,len(e),2):
            if equal(get(role,'mingrenId'),get(e,i)) and equal(get(role,'type'),get(e,i+1)):return 1
        return 0
    if ctype in (494,775):
        if t is UNDEFINED or t is None:return 0
        obj=and_value(a,lambda:get(a,'juntuan' if equal(get(e,0),1) else 'city'))
        if not truth(obj):return 0
        val=get(obj,'bingzhong')
        if ctype==775:val=get(get(table(ctx,'cd_soldiers__cfg'),val),'type')
        return member(e[1:],val)
    if ctype==1038:
        if t is UNDEFINED or t is None:return 0
        tbl=get(t,'table');plot=get(t,'juqingId');index=get(t,'index')
        for i in range(0,len(e),4):
            if equal(get(e,i),get(tbl,'cdTableName')) and equal(get(tbl,'cfgId'),get(e,i+1)) and equal(plot,get(e,i+2)) and equal(index,get(e,i+3)):return 1
        return 0
    if ctype==1062:
        if t is UNDEFINED or t is None:return 1
        stype=get(get(table(ctx,'cd_soldiers__cfg'),get(t,'bingzhong')),'stype')
        left=get(t,'level');right=get(get(table(ctx,'cd_soldiers__level'),stype),'level')
        return left<right if isinstance(left,str) and isinstance(right,str) else number(left)<number(right)
    if ctype==1282:
        if t is UNDEFINED or t is None:return UNDEFINED
        soldier=and_value(a,lambda:get(a,'soilder'))
        if truth(soldier):
            components=get(soldier,'zujian')
            for value in e:
                if member(components,value):return value
        return UNDEFINED
    if ctype==1298:
        if t is UNDEFINED or t is None:return 0
        ids=get(get(get(get(t,'zhifu'),'fengdi'),'waiFengIds'),'length')
        return number(get(e,0))*number(ids)
    if ctype==1907:
        value=get(e,0)
        if value is UNDEFINED:return 0
        rows=table(ctx,'cd_chaoTang__zouzhang')
        if isinstance(rows,dict):rows=list(rows.values())
        row=next((row for row in rows if truth(row) and equal(get(row,'id'),t)),UNDEFINED)
        return get(e,1) if truth(row) and equal(get(row,'type'),value) else 0
    if ctype in (2203,2204):
        if t is UNDEFINED:return 0
        typ=and_value(t,lambda:get(t,'type'));total=0
        for i in range(0,len(e),2):
            if equal(get(e,i),typ):total=add(total,get(e,i+1))
        return .01*number(total)
    if ctype==3003:
        if t is UNDEFINED or t is None:return False
        ship=and_value(t,lambda:get(t,'shipData'))
        hp=and_value(ship,lambda:get(ship,'curHp'))
        durability=and_value(ship,lambda:get(ship,'chuanNaiJiu'))
        if hp is UNDEFINED or durability is UNDEFINED:return False
        ratio=get(e,0)
        return False if ratio is UNDEFINED else number(durability)*number(ratio)*.01>=number(hp)
    raise LookupDependency('unselected pure lookup effect '+str(ctype))


@lru_cache(None)
def manifest():
    return json.loads((ROOT/'card_effect_value_specs.json').read_text(encoding='utf-8'))


def support_status(ctype):
    return 'pure_value' if str(ctype) in manifest()['specs'] else 'remaining'


def execute(deep,ctype,e,t=UNDEFINED,a=UNDEFINED,ctx=None):
    """Read only deep/context; return a source-equivalent value or explicit dependency.

    e is the operand array. t/a default to UNDEFINED; explicit None stays null.
    1491 needs ctx['get_mingchen_by_id'](id), matching the canonical source resolver.
    """
    if str(ctype) not in manifest()['specs']:
        raise UnsupportedValueDependency('unselected pure lookup effect',ctype)
    return _execute_value(int(ctype),e,t,a,ctx,deep)
