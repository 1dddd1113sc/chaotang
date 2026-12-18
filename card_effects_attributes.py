# -*- coding: utf-8 -*-
"""Typed attribute read/bound behavior, rebuilt from individual source helpers."""
from __future__ import annotations
import math
import sys

MAX=float('1.7976931348623157e308')
GROWTH=('nongye','shangye','kuangye','chengzhen')
EXTRA_USER=('wenxue','wuli','caiyi','daode','tineng','tili','jiankang','kuaile','huangwei','xunlian','baoli','money','duxing','age')


def _fx():
    import card_effects
    return card_effects


def _call(deep,k,p=None,a=None,ctx=None):return _fx()._apply_card(deep,k,p,a,ctx)
def _row(table,key):return next((r for r in _fx()._rows(_fx()._table(table)) if r.get('attr')==key),None)
def _limit_type(key):return key in EXTRA_USER or _row('cd_user_field__field',key) is not None


def user_limit(deep,key,ctx=None):
    f=_fx()
    if not _limit_type(key):return 0
    value=_call(deep,2428,a={'attr':key},ctx=ctx)
    if f.truth(value):return f._get(value,0)
    total=0
    for k,p,a in [(198,key,{'attr':key}),(280,key,None),(1209,key,None),(1252,key,None)]+([(1281,key,None)] if key=='huangwei' else []):
        value=_call(deep,k,p,a,ctx)
        if f.truth(value):total=f.js_add(total,value)
    return total


def user_bounds(deep,key,ctx=None):
    f=_fx();extra=user_limit(deep,key,ctx);low=_call(deep,2459,a={'attr':key},ctx=ctx)
    row=_row('cd_user_field__field',key)
    if row:
        high=f._get(f._user(deep),row['r_attr']) if row.get('r_attr') else row.get('max',MAX)
        return f.js_add(row.get('min',0),low),f.js_add(high,extra)
    item=next((r for r in f._rows(f._table('cd_items')) if r.get('name')==key),None)
    maximum=item.get('max') if item else None
    return low,max(f.number(f.js_add(maximum,extra)),0) if f.truth(maximum) else MAX


def user_fixed(deep,key,ctx=None):
    f=_fx()
    if not _limit_type(key):return None
    value=_call(deep,205,key,{'attr':key},ctx)
    if not f.equal(value,0,True):return f._get(value,0)
    for k,a in [(1041,{'attr':key}),(546,{'attr':key}),(742,None),(795,None)]:
        value=_call(deep,k,key,a,ctx)
        if f.truth(value):return value
    return None


def update_user_max(deep,key,bounds,fixed=0,ctx=None):
    f=_fx();u=f._user(deep);ctx=f.context_of(ctx)
    v=fixed if f.truth(fixed) else f._get(u,key);maximum=bounds[1]
    if not f.compare(v,3,maximum):return
    state=ctx.setdefault('attribute_state',{});last=state.setdefault('last_max',{})
    if f.truth(last.get(key)) and f.equal(last[key],maximum):return
    last[key]=maximum
    _call(deep,2001,True,{'attr':key,'node':65},ctx)


def clamp_user(deep,key,ctx=None):
    f=_fx();u=f._user(deep);bounds=user_bounds(deep,key,ctx)
    value=clamp(f._get(u,key),*bounds);f._put(u,key,value)
    update_user_max(deep,key,bounds,ctx=ctx)
    return value


def user_read(deep,key,ctx=None):
    f=_fx();u=f._user(deep);v=f._raw_attr(u,key)
    if '#' in str(key) or not f._is_num(v):return v
    fixed=user_fixed(deep,key,ctx)
    if fixed is not None:
        update_user_max(deep,key,user_bounds(deep,key,ctx),fixed,ctx)
        return fixed
    return clamp_user(deep,key,ctx)


def _estate_limit(deep,ctx):
    f=_fx();ctx=f.context_of(ctx)
    callback=ctx.get('huang_zhuang_attr_limit')
    if callback:return callback(deep,ctx)
    for source in (ctx.get('huangZhuangData'),(deep.get('zhuZuoData') or {}).get('huangZhuangData'),deep.get('huangZhuangData')):
        if isinstance(source,dict):
            value=source.get('qinZhanTimes')
            return -f.number(value if f.truth(value) else 0)
    # An absent estate record has the same zero occupation count as a fresh state.
    return 0


def city_limit(deep,obj,key,ctx=None):
    f=_fx();value=0
    if key=='minxin':
        n=_call(deep,132,ctx=ctx);i=_call(deep,220,ctx=ctx);r=_call(deep,1021,ctx=ctx)
        o=_call(deep,1197,ctx=ctx);s=_call(deep,1274,ctx=ctx)
        value=f._get(i,1) if f.truth(i) else 0
        for x in (n,r,_estate_limit(deep,ctx),o,s):value=f.js_add(value,x)
    extra=_call(deep,372,key,{'attr':key,'city':obj},ctx)
    return f.js_add(value,extra) if f.truth(extra) else value


def city_bounds(deep,obj,key,ctx=None):
    f=_fx();extra=city_limit(deep,obj,key,ctx)
    down=_call(deep,1442,a={'city':obj,'attr':key},ctx=ctx)
    maximum=_call(deep,1059,key,{'city':obj,'attr':key},ctx)
    lookup=key+'_limit' if key in GROWTH else key
    override=_call(deep,1543,{'key':lookup,'city':obj},{'city':obj,'attr':lookup},ctx)
    if f.truth(maximum) or f.truth(override):return 0,maximum if f.truth(maximum) else override
    if lookup in tuple(x+'_limit' for x in GROWTH):return 0,f.js_add(f._get(obj,lookup),extra)
    row=_row('cd_city_field__field',lookup)
    if not row:return 0,MAX
    high=f._get(obj,row['r_attr']) if row.get('r_attr') else row.get('max',MAX)
    return f.js_add(row.get('min',0),down),f.js_add(high,extra)


def city_read(deep,obj,key,ctx=None):
    f=_fx();v=f._raw_attr(obj,key)
    if '#' in str(key):return v
    growth=key in GROWTH
    if not growth and not f._is_num(v):return v
    factor={'city':obj,'attr':key}
    if 'zhifu' in obj or '_zhifu' in obj:factor['role']=obj.get('zhifu',obj.get('_zhifu'))
    fixed=_call(deep,1193,a=factor,ctx=ctx)
    if not f.truth(fixed):fixed=_call(deep,2049,a={'city':obj,'attr':key},ctx=ctx)
    if f.truth(fixed):return f._get(fixed,0)
    return f._get(v,0) if growth else v


def role_bounds(deep,obj,key,ctx=None):
    f=_fx()
    if key=='jvewei':return 0,len(f._table('cd_positions__jveWei'))-1
    row=_row('cd_role_field__field',key)
    if not row:return -math.inf,math.inf
    high=row.get('max',MAX);low=row.get('min',0);condition=row.get('factor') or []
    if obj is not None and row.get('r_attr') and (not condition or any(f.is_attr_condition(deep,obj,c,ctx=ctx) for c in condition)):
        high=f._get(obj,row['r_attr'])
    value=_call(deep,240,[key],ctx=ctx)
    if f.truth(value):high=f.js_add(high,value)
    value=_call(deep,1743,a={'role':obj,'attr':key},ctx=ctx)
    if f.truth(value):high=f.js_add(high,value)
    value=_call(deep,1781,a={'role':obj,'attr':key},ctx=ctx)
    if f.truth(value):high=f.number(value)-1
    value=_call(deep,2031,a={'role':obj,'attr':key},ctx=ctx)
    if f.truth(value):low=f.js_add(low,value)
    return min(f.number(low),f.number(high)),high


def role_computed_read(deep,obj,key,follower=False,ctx=None):
    f=_fx();v=f._raw_attr(obj,key)
    if '#' in str(key) or not f._is_num(v):return v
    if not follower and _row('cd_role_field__field',key):
        fixed=_call(deep,1182,a={'role':True,'attr':key},ctx=ctx)
        if not f.truth(fixed):fixed=_call(deep,895,key,{'role':True,'attr':key},ctx)
        if f.truth(fixed):return f.number(fixed)-1
    return clamp(v,*role_bounds(deep,obj,key,ctx))


def clamp(value,low,high):
    f=_fx();v,low,high=f.number(value),f.number(low),f.number(high)
    if math.isnan(v) or math.isnan(low) or math.isnan(high):return math.nan
    return max(low,min(high,v))
