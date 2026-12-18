# -*- coding: utf-8 -*-
"""Source-specific role card effects; state and random providers stay in Python."""
from __future__ import annotations
import math
import random
import card_effects as fx
from card_effects_values import UNDEFINED as U, number, string, truth, equal, get, add

TYPES=frozenset((195,522,710))

class UnsupportedRoleDependency(NotImplementedError):
    def __init__(self,dependency):
        self.dependency=dependency
        super().__init__('Card role dependency: '+dependency)


def _property(obj,key):
    return get(obj,key) if obj is not U and obj is not None else U


def _is_alive(role):
    return truth(role) and number(_property(role,'shouming'))>0 and not equal(_property(role,'state'),1)


def _roles(deep,ctx):
    provider=ctx.get('role_data_map',U)
    if callable(provider):provider=provider(deep,ctx)
    if provider is U:return fx.roles(deep)
    if isinstance(provider,dict):return [r for r in provider.values() if isinstance(r,dict)]
    if isinstance(provider,list):return [r for r in provider if isinstance(r,dict)]
    raise UnsupportedRoleDependency('role_data_map must be a role collection')


def _famous_identity(role):
    ident=_property(role,'mingrenId');source=_property(role,'mingren_source')
    raw=_property(role,'mingren')
    if isinstance(raw,dict):
        if ident is U:ident=_property(raw,'id')
        if source is U:source=_property(raw,'from')
    elif isinstance(raw,list) and len(raw)>1 and isinstance(raw[1],dict):
        if ident is U:ident=_property(raw[1],'id')
        if source is U:source=_property(raw[1],'type')
    if ident is U:ident=_property(role,'mingren_id')
    return ident,source


def _cache(deep,ctx,rows):
    if 'mr_cache' in ctx:cache=ctx['mr_cache']
    else:
        manager=deep.get('roleManagr') or {}
        cache=manager['mr_cache'] if 'mr_cache' in manager else U
    if callable(cache):cache=cache(deep,ctx)
    if cache is not U:
        if not isinstance(cache,dict):raise UnsupportedRoleDependency('mr_cache must be a mapping')
        return cache
    # addNewRole rebuild order: later duplicate keys overwrite earlier IDs. Use a
    # supplied cache when the host retains cache history beyond the present map.
    result={}
    for role in rows:
        ident,source=_famous_identity(role)
        if number(ident)>=0:result[string(ident)+'_'+string(source)]=_property(role,'id')
    return result


def get_mingchen_by_id(deep,ident,role_type=1,strict_type=False,ctx=None):
    ctx=fx.context_of(ctx)
    callback=ctx.get('get_mingchen_by_id')
    if callable(callback):return callback(ident,role_type,strict_type)
    if equal(role_type,8):
        return next((r for r in fx.followers(deep) if equal(_property(r,'mingrenId'),ident)),None)
    allowed=[role_type] if truth(strict_type) or not (equal(role_type,2) or equal(role_type,4)) else [2,4]
    rows=_roles(deep,ctx);cache=_cache(deep,ctx,rows)
    for source in (2,1):
        rid=cache.get(string(ident)+'_'+str(source),U)
        if rid is U or rid is None or number(rid)<0:continue
        role=next((r for r in rows if equal(_property(r,'id'),rid)),None)
        if _is_alive(role) and any(equal(_property(role,'type'),t,strict=True) for t in allowed):return role
    return None


def get_role_list_by_type_and_state(deep,role_type=1,state=None,params=None,ctx=None):
    ctx=fx.context_of(ctx)
    expression=ctx.get('role_expression')
    if truth(params) and not callable(expression):raise UnsupportedRoleDependency('role_expression')
    result=[]
    for role in _roles(deep,ctx):
        typ=_property(role,'type');st=_property(role,'state')
        matches_type=any(equal(typ,x,strict=True) for x in role_type) if isinstance(role_type,list) else equal(typ,role_type)
        matches_state=True if state is None or state is U else any(equal(st,x,strict=True) for x in state) if isinstance(state,list) else equal(st,state)
        if _is_alive(role) and matches_type and matches_state and (not truth(params) or truth(expression(role,params,deep,ctx))):result.append(role)
    return result


def get_roles_by_type_and_state(deep,role_types=None,states=None,ctx=None):
    ctx=fx.context_of(ctx);role_types=[] if role_types is None else role_types;states=[] if states is None else states
    if not isinstance(role_types,list) or not isinstance(states,list):raise TypeError('Role type/state filters must be arrays')
    return [r for r in _roles(deep,ctx) if _is_alive(r) and (not role_types or any(equal(_property(r,'type'),x,strict=True) for x in role_types)) and (not states or any(equal(_property(r,'state'),x,strict=True) for x in states))]


def _famous_marker(role):
    raw=_property(role,'mingren')
    if raw is U or raw is None:raise TypeError('Role.mingren is nullish')
    return equal(_property(raw,0),'名人')


def execute(deep,ctype,values,params=None,factor=None,ctx=None):
    ctx=fx.context_of(ctx);e=values
    if ctype==195:
        def update(role):
            famous=_famous_marker(role)
            for i in range(0,len(e),4):
                if equal(_property(role,'type'),_property(e,i)) and (equal(_property(e,i+1),0) or famous and equal(_property(e,i+1),2) or not famous and equal(_property(e,i+1),1)):
                    key=string(_property(e,i+2));role[key]=add(_property(role,key),_property(e,i+3))
        if params is not None:update(params)
        else:
            types=[]
            for i in range(0,len(e),4):
                typ=_property(e,i)
                if not any(equal(typ,x,strict=True) for x in types):types.append(typ)
            for role in get_role_list_by_type_and_state(deep,types,ctx=ctx):update(role)
        return None
    if ctype==522:
        if params is None:return 0
        for i in range(0,len(e),6):
            role=get_mingchen_by_id(deep,_property(e,i),_property(e,i+1),ctx=ctx)
            if truth(role):
                group=e[i+2:i+6]
                value=fx.calcu_attr_result(deep,group,role,ctx)
                fx.role_update(deep,role,_property(group,0),value,equal(_property(group,3),1),True)
        return None
    if ctype==710:
        if not e:return None
        rng=ctx.get('rng') or random
        if hasattr(rng,'random'):index=math.floor(rng.random()*len(e))
        elif hasattr(rng,'randrange'):index=rng.randrange(len(e))
        else:raise UnsupportedRoleDependency('rng.random')
        key=_property(e,index);table=ctx.get('tables',{}).get('cd_skill',U)
        if table is U:table=fx._table('cd_skill')
        result=_property(table,key)
        return None if result is U else result
    raise UnsupportedRoleDependency('unimplemented role effect '+str(ctype))
