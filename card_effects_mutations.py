# -*- coding: utf-8 -*-
"""Source-bound city, user, role and counter mutations, rebuilt in Python.

The original JavaScript is used only by offline probes. These handlers operate on
supplied state and share the core's canonical typed setters and explicit context.
"""
from __future__ import annotations
import math
import random

TYPES=frozenset((22,23,62,133,200,274,356,370,371,394,507,538,552,557,594,623,634,734,735,846,1010,1148,1154,1271,1273,1304,1644,1741,1868,2030,2103))
MISSING=object()


def _number(value):
    import card_effects as fx
    return math.nan if value is MISSING else fx.number(value)


def _calculate(deep,values,target,ctx):
    """calcuAttrResult accepts real table tails shorter than one triple."""
    import card_effects as fx
    key=fx._get(values,0,MISSING);value=fx._get(values,1,MISSING);mode=fx._get(values,2,MISSING)
    if fx.equal(mode,1):
        actual=fx.transform_attr(deep,target,key,ctx)
        return fx.js_floor(_number(actual)*_number(value)*.01) if fx.truth(actual) else 0
    return value


def _unit(ctx):
    rng=(ctx or {}).get('rng') or random
    if hasattr(rng,'random'):return rng.random()
    # Compatibility with the project's deterministic randrange-only providers.
    return rng.randrange(1_000_000_000)/1_000_000_000


def _pick(items,ctx):
    return items[math.floor(_unit(ctx)*len(items))] if items else None


def _inclusive(low,high,ctx):
    import card_effects as fx
    # MathUtils.minAndInMaxRandom preserves a noninteger lower endpoint.
    return fx.js_add(low,fx.js_floor(_unit(ctx)*(fx.number(high)-fx.number(low)+1)))


def _raw_plus(old,value):
    import card_effects as fx
    if old is MISSING:return 'undefined'+fx.js_string(value) if isinstance(value,(str,list,dict)) else math.nan
    if value is MISSING:return fx.js_string(old)+'undefined' if isinstance(old,(str,list,dict)) else math.nan
    if old is None and isinstance(value,(str,list,dict)):return 'null'+fx.js_string(value)
    if value is None and isinstance(old,(str,list,dict)):return fx.js_string(old)+'null'
    return fx.js_add(old,value)


def execute(deep,ctype,values,params=None,factor=None,ctx=None):
    """Execute only a selected, source-pinned mutation family."""
    import card_effects as fx
    k=int(ctype);e=list(values);t=params;ctx=fx.context_of(ctx);u=fx._user(deep)
    if k not in TYPES:raise fx.UnsupportedCardEffect(k,'unselected mutation family')
    if t is None and k not in (22,200,371,1644):return 0
    own=lambda:[c for c in fx.cities(deep) if fx.equal(c.get('guishu'),1)]
    val=lambda i:fx._get(e,i)
    if k==22:
        for c in own():
            for i,key in enumerate(('nongye','shangye','kuangye')):
                arr=c.get(key)
                if not isinstance(arr,list):raise fx.InvalidCardEffectArguments('Raw industry array is missing: '+key)
                delta=val(i) if fx.truth(val(i)) else 0
                fx._put(arr,0,_raw_plus(fx._get(arr,0,MISSING),delta))
        return None
    if k==62:
        for i,key in enumerate(('nongye','shangye','kuangye')):fx._all_city_add(deep,key,val(i) if fx.truth(val(i)) else 0,ctx=ctx)
        return e
    if k in (23,356):
        if k==23:
            training=fx.transform_attr(deep,u,'xunlian',ctx);army=fx.transform_attr(deep,u,'jundui',ctx)
        else:
            army=fx.transform_attr(deep,u,'jundui',ctx);training=fx.transform_attr(deep,u,'xunlian',ctx)
        amount=val(0) if k==23 else t
        total=fx.number(amount)*fx.number(val(1) if k==23 else val(0) if fx.truth(val(0)) else 1)+fx.number(army)*fx.number(training)
        fx._assign_attr(deep,u,'jundui',amount,True,ctx)
        fx._assign_attr(deep,u,'xunlian',fx.js_floor(fx.js_div(total,army)),False,ctx)
        return 1
    if k==133:return fx._all_city_add(deep,'shangye',val(0),ctx=ctx)
    if k==200:
        result=_raw_plus(u.get('gongjiang',MISSING),u.get('jundui',MISSING))
        fx._assign_attr(deep,u,'gongjiang_keyong',result,False,ctx)
        return 1
    if k==274:
        key=fx._get(t,'type');amount=fx._get(t,'value',MISSING)
        cache=u.get('userAttrToOtherAttr')
        if cache is None:raise fx.InvalidCardEffectArguments('userAttrToOtherAttr is missing')
        for i in range(0,len(e),4):
            if fx.equal(val(i),key):
                old=fx._get(cache,key);total=_raw_plus(old if fx.truth(old) else 0,amount)
                remain=fx.js_mod(total,val(i+1));count=fx.js_floor(fx.js_div(total,val(i+1)))
                fx._assign_attr(deep,u,val(i+2),fx.number(val(i+3))*count,True,ctx)
                fx._put(cache,key,remain)
        return None
    if k in (370,1148,1154):
        for i in range(0,len(e),2):
            key=_pick(fx._split(val(i),'#'),ctx)
            if k==370:
                options=fx._split(val(i+1),'#')
                value=options[0] if len(options)==1 else _inclusive(options[0],options[1],ctx) if len(options)==2 else _pick(options,ctx)
            else:value=val(i+1)
            if k==1154:fx.city_data_update(deep,t,key,value,ctx=ctx,direct=True)
            else:fx.role_update(deep,t,key,value,True,True)
        return None
    if k==371:
        if not fx.equal(t,'huihe'):return fx.number(fx.get_card_huihe(deep,371))*fx.number(val(0))
        fx.set_card_huihe(deep,371);return None
    if k==394:
        capital=fx._get(fx.country(deep,1),'capital')
        for i in range(0,len(e),3):
            if fx.equal(val(i+2),0) or fx.equal(val(i+2),1) and fx.equal(fx._get(t,'id'),capital):fx.city_data_update(deep,fx._get(t,'id'),val(i),val(i+1),ctx=ctx)
        return None
    if k in (507,557,594,623):
        for i in range(0,len(e),3):
            value=_calculate(deep,e[i:i+3],t,ctx)
            if k==507:
                if value is not MISSING:fx._assign_attr(deep,u,val(i),value,True,ctx)
            elif k==623:fx.city_data_update(deep,t,val(i),math.nan if value is MISSING else value,ctx=ctx,direct=True)
            elif value is not MISSING:fx._all_city_add(deep,val(i),value,ctx=ctx)
        return 0 if k==507 else None
    if k==538:
        for i in range(0,len(e),3):fx._assign_attr(deep,u,val(i),val(i+1),True,ctx)
        return None
    if k in (552,634):
        stride=3 if k==552 else 2
        for i in range(0,len(e),stride):fx._all_city_add(deep,val(i),val(i+1),fx.equal(val(i+2),1) if k==552 else True,ctx)
        return None
    if k in (734,735):
        if fx.equal(t,'huihe'):fx.set_card_huihe(deep,k,0,False);return None
        if fx.truth(fx.get_card_huihe(deep,k)):return None
        fx.set_card_huihe(deep,k,1,False)
        if k==734:fx.object_attr_add(deep,u,e,ctx=ctx)
        else:
            for c in own():fx.object_attr_add(deep,c,e,2,ctx=ctx)
        return None
    if k==846:
        fx.city_data_update(deep,t,_pick(e[1:],ctx),val(0),ctx=ctx,direct=True);return None
    if k==1010:
        cache=fx.get_card_huihe(deep,1010)
        if not fx.truth(cache):cache={}
        if not isinstance(cache,dict):raise fx.InvalidCardEffectArguments('Per-city counter is not an object')
        for i in range(0,len(e),3):
            key=fx.js_string(fx._get(t,'id'))+'_'+fx.js_string(val(i));old=fx._get(cache,key,MISSING)
            # Explicit null is zero; only an absent property is undefined/NaN.
            if old is not MISSING and fx.compare(old,3,val(i+2)):continue
            fx._put(cache,key,_raw_plus(old if old is not MISSING and fx.truth(old) else 0,val(i+1)))
            fx.city_data_update(deep,t,val(i),val(i+1),True,ctx,True)
        fx.set_card_huihe(deep,1010,cache,False);return None
    if k in (1271,1273):
        choices=[[val(i),_inclusive(val(i+1),val(i+2),ctx)] for i in range(0,len(e),3)]
        picked=_pick(choices,ctx)
        if picked is None:raise fx.InvalidCardEffectArguments('Source random attribute choice is undefined')
        fx.object_attr_add(deep,u,picked,2,ctx=ctx);return None
    if k==1304:
        for c in fx.cities(deep):
            if fx.equal(c.get('guishu'),val(0)):c['jundui']=fx.js_floor(_number(c.get('jundui',MISSING))*(1+.01*fx.number(val(1))))
        return None
    if k==1644:
        for i in range(0,len(e),2):
            condition=fx._split(val(i),'$');attrs=fx._split(val(i+1),'$')
            selected=[c for c in fx.cities(deep) if fx.is_attr_condition(deep,c,condition,ctx=ctx)]
            for c in selected:fx.object_attr_add(deep,c,attrs,ctx=ctx)
        return None
    if k==1741:
        for i in range(0,len(e),3):
            amount=fx.js_floor(fx.number(fx.transform_attr(deep,t,val(i+1),ctx))*fx.number(val(i+2))*.01)
            if fx.equal(val(i),'jundui'):
                total=_raw_plus(fx._get(t,'jundui',MISSING),amount);old=fx._get(t,'maxjundui',MISSING)
                t['maxjundui']=math.nan if math.isnan(_number(old)) or math.isnan(_number(total)) else max(_number(total),_number(old))
            fx.city_data_update(deep,t,val(i),amount,ctx=ctx)
        return None
    if k==1868:
        result=[]
        for i in range(0,len(e),3):result.extend((val(i),_inclusive(val(i+1),val(i+2),ctx)))
        fx.object_attr_add(deep,u,result,2,ctx=ctx);return None
    if k==2030:
        result=[]
        for i in range(0,len(e),4):result.extend((_pick(fx._split(val(i),'#'),ctx),_pick(fx._split(val(i+1),'#'),ctx),*e[i+2:i+4]))
        for c in own():fx.object_attr_add(deep,c,result,4,ctx=ctx)
        return None
    if k==2103:
        for i in range(0,len(e),4):
            amount=_calculate(deep,e[i:i+3],t,ctx);key=val(i)
            fx._put(t,key,_raw_plus(fx._get(t,key,MISSING),amount) if fx.equal(val(i+3),1) else None if amount is MISSING else amount)
        return None
    raise fx.UnsupportedCardEffect(k,'unrouted mutation branch')
