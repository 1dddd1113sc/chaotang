# -*- coding: utf-8 -*-
"""plotevent.py —— 剧情触发引擎（原版 cdr6.triggerCardGroup 的离线等价）

口径来源（全部已考证，未考证的一律跳过并如实记录，不臆造）：
- docs/replica/phase4/EVENT_PIPELINE.md（67 条隔离夹具断言）：
  · init 按 card 次序分组，剔除 filter==1；
  · **rate 随机检查在条件检查之前**（rate=0 直接通过；否则 indexRandom(100)<rate）；
  · trigger 与非空 trigger1 为 OR，组内 condition AND；空 trigger 组为真，未知 opcode 为假；
  · 比较码 -1<、0==、1>、2!=、3>=、4<=（0/2 为 JS 宽松相等/不等）；
  · 命中先 triggerTimes[id]++；times 非零且 count>=times 才标 triggerHuiHe[id].isTrigger；
    times=0 持续计数不耗尽。
- docs/replica/phase4/ROLE_LOGIC.md（95 条断言）：
  · 触发器 8 取 userInfo，46 在第二项 -1 时取上下文 role；
  · dealRewardType1Func 更新 userInfo；dealRewardType3Func 中 -1 选上下文 role；
  · LuRenManager：isRateSuccess=indexRandom(100)<rate（rate101/102 全过）；
    setTouchNum 首次触碰 cool=当前回合+表cool、count++、touch_num++；
    show_limit 是 OR；role_limit 三元组 AND（每行 [字段,值,比较码]）。
- docs/replica/phase4/RUNTIME_FINDINGS.md（运行实测）：
  · 召见大臣链：dealRewards [[3,-1,'qinmi',1,'zhongcheng',1,'ext_effectPower',5],[60,1],
    [66,'zhaoJianDaChen']]，陆发 qinmi 0→1、zhongcheng 54→55、ext_effectPower +5，
    皇帝 time 1→2。

本模块只改内存里的 deep dict；写档（压缩/编码/save_store）由调用方负责。
"""
from __future__ import annotations

import json
import os
import random
import math
from copy import deepcopy
from contextvars import ContextVar

# Request-local streams also cover nested reward/card/creator calls.
_RANDOM_SOURCE = ContextVar('plot_random_source', default=None)
_REWARD_CONTEXT = ContextVar('plot_reward_context', default=None)


def _active_context(ctx=None):
    return ctx if isinstance(ctx, dict) else (_REWARD_CONTEXT.get() or {})


def _mechanism_report(ctx, kind, row, result):
    if isinstance(ctx, dict):
        ctx.setdefault('mechanism_reports', []).append(dict(result, kind=kind, row=list(row)))


def _runtime_hooks(deep, ctx=None):
    context = _active_context(ctx)
    explicit = context.get('runtime_hooks') or {}
    from importlib.util import find_spec
    if find_spec('runtime_services') is None:
        return explicit
    from runtime_services import build_runtime_hooks
    return build_runtime_hooks(deep, ctx=context, rng=_RANDOM_SOURCE.get(), hooks=explicit)


CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

_TABLES = {}


def _load(name):
    if name in _TABLES:
        return _TABLES[name]
    try:
        with open(os.path.join(CODE_ROOT, "tables", name + ".json"), encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    _TABLES[name] = data
    return data


def _table(name):
    """表 → {int id: row}（只收 dict 行）。"""
    return {int(k): v for k, v in _load(name).items() if isinstance(v, dict)}


def _num(v, default=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


# ── 比较（EVENT_PIPELINE：-1<、0==、1>、2!=、3>=、4<=；0/2 为 JS 宽松相等）───────

def _loose_eq(a, b):
    """JS == 的最小近似：两边能转数就按数比，否则按字符串比。"""
    def _f(x):
        if isinstance(x, bool):
            return None
        if isinstance(x, (int, float)):
            return float(x)
        if isinstance(x, str):
            try:
                return float(x)
            except ValueError:
                return None
        return None
    fa, fb = _f(a), _f(b)
    if fa is not None and fb is not None:
        return fa == fb
    return str(a) == str(b)


def compare(actual, code, target):
    """比较码。未知码 → False（原口径：未知 opcode 为假）。"""
    if code == 0:
        return _loose_eq(actual, target)
    if code == 2:
        return not _loose_eq(actual, target)
    a, t = _num(actual, None), _num(target, None)
    if a is None or t is None:
        return False
    if code == -1:
        return a < t
    if code == 1:
        return a > t
    if code == 3:
        return a >= t
    if code == 4:
        return a <= t
    return False


# ── 触发条件（ROLE_LOGIC：触发器 8=userInfo；46 第二项 -1 取上下文 role）────────

def _factor_value(key, deep, ctx_role):
    if ctx_role is not None and isinstance(ctx_role, dict) and key in ctx_role:
        return ctx_role.get(key)
    return (deep.get("UserInfoManager") or {}).get(key)


def eval_trigger_row(row, deep, ctx_role=None, ctx=None):
    """单行触发条件。未知 opcode → False（原口径：未考证不臆造）。

    已考证（源码 dealTriggerTypeNFunc 提取 + 表内 desc/comment 交叉自证）：
    - [1, attr, value]           → userInfo[attr] >= value
    - [5, g1, v1, c1, g2, v2, c2…] → 卡已触发门：3 元素一组，每组
                                     getFactorToResult(isTriggerHuiHeById(g), v, c)；
                                     不足 3 的尾巴按「全部 g 均 isTrigger」处理。
                                     （源码 dealTriggerType5Func）
    - [6, N]                     → userInfo.huihe == N（源码）
    - [7, N]                     → userInfo.huihe >= N（源码）
    - [8, attr, value, cmp]      → userInfo[attr] 与 value 按 cmp 比较
    - [13, 开关id, 值, cmp]       → triggerKaiGuan[id] 与 值按 cmp 比较；
                                     cmp 缺省按 0（==）。（源码 dealTriggerType13Func）
    - [14, v, cmp]               → 上下文 args.result 与 v 按 cmp 比较；
                                     无 ctx → False。（源码）
    - [15, t1, t2, …]            → uim.time ∈ {t1,t2,…}（时段白名单）
    - [19, 国家id, 值, cmp]       → 该国领地数 与 值按 cmp 比较
                                     （源码：MapManager.getCountryLingDiById(id).length）
    - [46, roleId, attr, v, cmp] → roleId==-1 取上下文 role，否则按 id 找人
    - [243, 军本id]              → 军本卡在场（DiJianManager.getJunbenIds 含该 id）
                                     （源码 dealTriggerType243Func）
    未考证（如实返回 False，并在报告里计数）：27、53、62…
    """
    if not isinstance(row, list) or not row:
        return False
    op = row[0]
    from runtime_events import TRIGGER_OPS, inspect_trigger
    if op in TRIGGER_OPS:
        context = _active_context(ctx)
        result = inspect_trigger(row, deep, ctx=context, hooks=_runtime_hooks(deep, context))
        if result.get('value') is None:
            _mechanism_report(context, 'trigger', row, result)
        return result.get('value') is True
    uim = deep.get("UserInfoManager") or {}
    if op == 1 and len(row) >= 3:
        a, t = _num(uim.get(row[1]), None), _num(row[2], None)
        return a is not None and t is not None and a >= t
    if op == 8 and len(row) >= 4:
        return compare(uim.get(row[1]), row[3], row[2])
    if op == 15 and len(row) >= 2:
        t = uim.get("time")
        return isinstance(t, (int, float)) and not isinstance(t, bool) and t in row[1:]
    if op == 46 and len(row) >= 5:
        role = ctx_role
        if row[1] != -1:
            role = _find_role(deep, row[1])
        if not role:
            return False
        return compare(role.get(row[2]), row[4], row[3])
    if op == 3 and len(row) >= 3:
        # 角色属性成对阈值（CET3）：[3, roleId, type?, attr, thr, attr, thr…]
        # roleId==-1 → 上下文 role；thr>0 要求 r>=thr，thr<0 要求 r<=|thr|（含等号）
        role = ctx_role
        pairs = row[2:]
        if row[1] != -1:
            role = _find_role(deep, row[1])
            pairs = row[3:]
        if not role:
            return False
        for i in range(0, len(pairs) - 1, 2):
            attr, thr = pairs[i], pairs[i + 1]
            r = _num(role.get(attr), None)
            if r is None:
                return False
            if thr < 0 and r > abs(thr):
                return False
            if thr > 0 and r < thr:
                return False
        return True
    # ── 本轮新增（源码 dealTriggerTypeNFunc 提取）──
    if op == 5 and len(row) >= 2:
        # 卡已触发门：3 元素一组 getFactorToResult(isTrigger(g), v, c)；
        # 不足 3 的尾巴按「全部 isTrigger」处理。
        ce = deep.get("cardEvent") or {}
        hh = ce.get("triggerHuiHe") or {}

        def _is_trig(g):
            rec = hh.get(str(g)) or hh.get(g)
            return bool(isinstance(rec, dict) and rec.get("isTrigger"))
        tail = row[1:]
        i = 0
        ok = True
        while i < len(tail):
            if i + 2 < len(tail):
                g, v, c = tail[i], tail[i + 1], tail[i + 2]
                if not compare(1 if _is_trig(g) else 0, c, v):
                    ok = False
                i += 3
            else:
                g = tail[i]
                if not _is_trig(g):
                    ok = False
                i += 1
        return ok
    if op == 6 and len(row) >= 2:
        h = uim.get("huihe")
        return isinstance(h, (int, float)) and not isinstance(h, bool) \
            and h == _num(row[1], -999999)
    if op == 7 and len(row) >= 2:
        h = _num(uim.get("huihe"), None)
        return h is not None and h >= _num(row[1], 10 ** 9)
    if op == 13 and len(row) >= 3:
        ce = deep.get("cardEvent") or {}
        kg = ce.get("triggerKaiGuan") or {}
        cur = kg.get(str(row[1]), kg.get(row[1]))
        if cur is None:
            return False
        return compare(cur, _num(row[3], 0) if len(row) > 3 else 0, row[2])
    if op == 14 and len(row) >= 2:
        # 依赖上下文 args.result；本引擎的 ctx 没有 result → False
        res = (ctx or {}).get("result")
        if res is None:
            return False
        return compare(res, _num(row[2], 0) if len(row) > 2 else 0, row[1])
    if op == 19 and len(row) >= 4:
        cnt = _country_lingdi_count(deep, row[1])
        return compare(cnt, row[3], row[2])
    if op == 243 and len(row) >= 2:
        return row[1] in _junben_ids(deep)
    if op == 18 and len(row) >= 4:
        # 城归属门（dealTriggerType18Func）：e[3]==0 → 城不属 e[2]；否则属
        gs = _city_field(deep, row[1], "guishu")
        if gs is None:
            return False
        return (gs != row[2]) if row[3] == 0 else (gs == row[2])
    if op == 62 and len(row) >= 4:
        # 上下文城市属性比较（本引擎无 ctx.city → False）
        city = (ctx or {}).get("city")
        if not isinstance(city, dict):
            return False
        return _attr_cmp_chain(city, row[1:])
    if op == 54 and len(row) >= 3:
        # 军团计数门：[54, cmp, thr, 条件…]
        cnt = 0
        for jt in ((deep.get("userjunTuan") or [])):
            if isinstance(jt, dict) and _attr_cmp_chain(jt, row[3:]):
                cnt += 1
        return compare(cnt, row[1], row[2])
    if op == 52 and len(row) >= 3:
        # 邻国（含我方领土国）计数门：对我方城 guishu 去重后的国家按条件筛
        ids = {_num(c.get("guishu"), -1) for c in (deep.get("cityMap") or [])
               if isinstance(c, dict)}
        cnt = 0
        for cid in ids:
            if cid < 0:
                continue
            ctry = _country_row(deep, cid)
            if ctry and _attr_cmp_chain(ctry, row[3:]):
                cnt += 1
        return compare(cnt, row[1], row[2])
    if op == 59 and len(row) >= 2:
        # 回合整除门（dealTriggerType59Func：huihe % N == 0）
        h = uim.get("huihe")
        return isinstance(h, (int, float)) and not isinstance(h, bool) \
            and _num(row[1], 0) != 0 and h % _num(row[1], 1) == 0
    if op == 73 and len(row) >= 2:
        # args 白名单（同 op72 的源码形态：-1!=e.slice(1).indexOf(t.args)）
        return (ctx or {}).get("args") in row[1:]
    if op == 21 and len(row) >= 2:
        # 建筑全落成门：buildMap/jianZhu 中这些 id 均为已建成
        return all(_build_finish(deep, x) for x in row[1:])
    if op == 75 and len(row) >= 5:
        # 势力影响差门：[75, shiLiA, shiLiB, v, cmp]（effectPower 差比较）
        a = _shili_effect(deep, row[1]) - _shili_effect(deep, row[2])
        return compare(a, row[4], row[3])
    if op == 27 and len(row) >= 2:
        # 战报敌方城市门：需要战斗 ctx，无 → False
        data = (((ctx or {}).get("args") or {}).get("data")) or []
        if data and isinstance(data[0], dict):
            return _num(((data[0].get("difang") or {}).get("cityId")), -1) == _num(row[1], -2)
        return False
    if op == 26 and len(row) >= 2:
        # 战报我方将领为指定名人：需要战斗 ctx，无 → False
        data = (((ctx or {}).get("args") or {}).get("data")) or []
        if data and isinstance(data[0], dict):
            jl = ((data[0].get("wofang") or {}).get("jiangling")) or {}
            mr = jl.get("mingren") or []
            return len(mr) > 1 and mr[0] == "名人" \
                and _num((mr[1] or {}).get("id"), -1) == _num(row[1], -2)
        return False
    if op == 28 and len(row) >= 2:
        return _mingchen_gate(deep, row[1], row[2] if len(row) > 2 else None,
                              ctx_role)
    if op == 2 and len(row) >= 3:
        # 势力平均属性门（mapModule.getAvgByShiLiId）：离线用势力行均值近似
        avg = _shili_avg(deep, row[1])
        thr = _num(row[2], 0)
        code = _num(row[3], 0) if len(row) > 3 else (1 if row[2] > 0 else -1)
        return compare(avg, code, abs(thr))
    if op == 29 and len(row) >= 4:
        # 国家关系门（isCountryRelation + 领地判空）：关系表不在档内 → 按领地判空近似
        cnt = _country_lingdi_count(deep, row[1])
        has_relation = _waijiao_relation(deep, 1, row[1], row[2])
        return (has_relation or cnt <= 0) if row[3] == 1 else (not has_relation and cnt > 0)
    if op == 24 and len(row) >= 3:
        # 卡已触发且满回合门：[24, cardId, huihe]（triggerHuiHe.huihe>=e2）
        th = ce.get("triggerHuiHe") or {}
        rec = th.get(str(row[1])) or th.get(row[1])
        return isinstance(rec, dict) and _num(rec.get("huihe"), -1) >= _num(row[2], 0)
    if op == 20 and len(row) >= 3:
        # 卡触发次数门：[20, cardId, n]（triggerTimes>=n）
        tt = ce.get("triggerTimes") or {}
        return _num(tt.get(str(row[1])), _num(tt.get(row[1]))) >= _num(row[2], 0)
    if op == 42 and len(row) >= 2:
        # 账内卡全触发门：triggerHuiHe[id].isTrigger 全真
        th = ce.get("triggerHuiHe") or {}
        for cid in row[1:]:
            rec = th.get(str(cid)) or th.get(cid)
            if not (isinstance(rec, dict) and rec.get("isTrigger")):
                return False
        return True
    if op == 34 and len(row) >= 3:
        # 回合比较门：[34, cmp, thr]
        return compare(uim.get("huihe"), row[1], row[2])
    if op == 10 and len(row) >= 2:
        # 参数+名臣id门：[10, args, mingrenId?]（ctx.args==e1 且 mingrenId 匹配）
        if ctx is None or ctx.get("args") != row[1]:
            return False
        if len(row) > 2 and row[2] != -1:
            role = ctx.get("role") or {}
            return _num(role.get("mingrenId"), -1) == _num(row[2], -2)
        return True
    if op == 43 and len(row) >= 2:
        # 同 op10 但比对 role.mingren[1].id（名人）
        if ctx is None or not isinstance(ctx.get("role"), dict):
            return False
        if ctx.get("args") != row[1]:
            return False
        if len(row) > 2 and row[2] != -1:
            mr = ctx["role"].get("mingren") or []
            return len(mr) > 1 and mr[0] == "名人" \
                and _num((mr[1] or {}).get("id"), -1) == _num(row[2], -2)
        return True
    if op == 58 and len(row) >= 4:
        # 上下文角色属性链门（isRoleAttrAndCompare 于 ctx.role）
        role = (ctx or {}).get("role")
        return isinstance(role, dict) and _attr_cmp_chain(role, row[1:])
    if op == 17 and len(row) >= 2:
        # 皇子近臣门：指定名臣（皇子类）jinChen==1，ctx.role 时须本人
        target = None
        for r in (((deep.get("roleManagr") or {}).get("dataMap")) or []):
            if isinstance(r, dict) and r.get("id") == row[1]:
                target = r
                break
        if target is None or _num(target.get("jinChen")) != 1:
            return False
        crole = (ctx or {}).get("role")
        return crole.get("id") == target.get("id") if isinstance(crole, dict) else True
    if op == 74 and len(row) >= 4:
        # 皇庄属性链门：huangZhuangData（档内缺 → False）
        hz = deep.get("huangZhuangData") \
            or ((deep.get("zhuZuoData") or {}).get("huangZhuangData"))
        return isinstance(hz, dict) and _attr_cmp_chain(hz, row[1:])
    if op == 124:
        # 领地国家唯一门：全图归属去重后 <=1（只剩自己）
        ids = {_num(c.get("guishu"), -1) for c in (deep.get("cityMap") or [])
               if isinstance(c, dict)}
        ids.discard(-1)
        return len(ids) <= 1
    if op == 63 and len(row) >= 4:
        # 领地国家无匹配门：我方领土国内无一满足条件链
        ids = {_num(c.get("guishu"), -1) for c in (deep.get("cityMap") or [])
               if isinstance(c, dict)}
        for cid in ids:
            if cid < 0:
                continue
            ctry = _country_row(deep, cid)
            if ctry and _attr_cmp_chain(ctry, row[1:]):
                return False
        return True
    if op == 96 and len(row) >= 3:
        # 随从计数门：[96, cmp, thr, 条件…]
        sui = uim.get("suicong") or []
        cnt = sum(1 for s in sui if isinstance(s, dict)
                  and _attr_cmp_chain(s, row[3:]))
        return compare(cnt, row[1], row[2])
    if op == 35 and len(row) >= 3:
        # 随从存在门：[35, ?, thr, 条件…]（计数 >= thr）
        sui = uim.get("suicong") or []
        cnt = sum(1 for s in sui if isinstance(s, dict)
                  and _attr_cmp_chain(s, row[3:]))
        return cnt >= _num(row[2], 1)
    if op == 37 and len(row) >= 4:
        # 类型角色均值门：[37, attr, cmp, thr, …, type?]（缺省皇子类）
        rtype = _num(row[7], 3) if len(row) > 7 else 3
        dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
        vals = [_num(r.get(row[1])) for r in dm
                if isinstance(r, dict) and _num(r.get("type"), -1) == rtype]
        avg = sum(vals) / len(vals) if vals else 0
        return compare(avg, row[2], row[3])
    if op == 64 and len(row) >= 4:
        # 角色参数门：dataMap 存在满足条件链的角色
        dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
        return any(isinstance(r, dict) and _attr_cmp_chain(r, row[1:]) for r in dm)
    if op == 65 and len(row) >= 4:
        # 随从参数门（cdr2.getRoleListByParams → userInfo.suicong）
        sui = uim.get("suicong") or []
        return any(isinstance(s, dict) and _attr_cmp_chain(s, row[1:]) for s in sui)
    if op == 45 and len(row) >= 2:
        # 珍宝限定门：zhenBaoBag 中存在这些 id
        it = deep.get("ItemManager") or {}
        bag = it.get("zhenBaoBag") or []
        have = {_num(b.get("id"), _num(b.get("zbId"), -1)) for b in bag
                if isinstance(b, dict)}
        have |= {_num(x) for x in (it.get("haveZhenBaoIds") or [])}
        return any(_num(x, -2) in have for x in row[1:])
    if op == 49 and len(row) >= 3:
        # 对食数量门：duishi.duishis 长度比较
        ds = ((deep.get("duishi") or {}).get("duishis")) or []
        return compare(len(ds), row[1], row[2])
    if op == 55 and len(row) >= 2:
        # 任务存在门：taskData.taskList 中存在这些 id 且 status==0(NORMAL)
        tl = ((deep.get("taskData") or {}).get("taskList")) or []
        ids = {_num(t.get("id"), -1) for t in tl
               if isinstance(t, dict) and _num(t.get("status"), 0) == 0}
        return any(_num(x, -2) in ids for x in row[1:])
    if op == 68 and len(row) >= 3:
        # 三势力均值门：effectPower(0,1,2) 平均比较
        vals = [_shili_effect(deep, i) for i in range(3)]
        return compare(sum(vals) / 3, row[1], row[2])
    # ── 第三批（源码提取 + 语义自证）──
    if op == 53 and len(row) >= 3:
        # 角色计数门：[53, cmp, thr, 条件…]（条件为扁平 [字段,值,比较码] 三元组）
        cnt = _role_count(deep, row[3:])
        return compare(cnt, row[1], row[2])
    if op == 38 and len(row) >= 2:
        return _zhenbao_num(deep, row[1]) > 0
    if op == 31 and len(row) >= 3:
        return _is_use_card(deep, row[1], row[2])
    if op == 123 and len(row) >= 3:
        # 国家属性比较：[123, countryId, attr, value, cmp]
        return _country_attr_cmp(deep, row[1], row[2], row[3],
                                 _num(row[4], 0) if len(row) > 4 else 0)
    if op == 4 and len(row) >= 2:
        return _mingchen_gate(deep, row[1], 4, ctx_role)      # ROLE_TYPE.CHENG_ZI
    if op == 16 and len(row) >= 2:
        return _mingchen_gate(deep, row[1], 2, ctx_role)      # ROLE_TYPE.FEI_ZI
    if op == 67 and len(row) >= 2:
        # 按钮 id 门（dealTriggerType67Func：e[1]==t.args）
        return (ctx or {}).get("args") == row[1]
    if op == 72 and len(row) >= 2:
        # 参数白名单门（dealTriggerType72Func：t.args ∈ row[1:]）
        return (ctx or {}).get("args") in row[1:]
    if op == 48 and len(row) >= 2:
        # 卡效标志门：[48, type, mode, factor_attr, thr, cmp]
        # dealTriggerType48Func：a=cardToOtherAttrUpdate2(...)；
        # getFactorToResult(a, e[4]||0, e[5]缺省1)
        a = _card_apply(deep, row[1], row[2] if len(row) > 2 else None,
                        row[3] if len(row) > 3 else None, ctx)
        thr = _num(row[4], 0) if len(row) > 4 else 0
        code = row[5] if len(row) > 5 else 1
        return compare(_num(a, 0), code, thr)
    # ── 第二批长尾（全部按 dealTriggerTypeNFunc 源码语义）──────────────────────
    if op == 9 and len(row) >= 2:
        # [9, 天气…]：G_User.weather ∈ 白名单
        return uim.get("weather") in row[1:]
    if op == 12 and len(row) >= 3:
        # [12, 名臣id, 期望(1=是领袖/0=否), 类型]：该名臣是否其派系领袖
        role = _role_typed(deep, row[1], row[3] if len(row) > 3 else None)
        if role is None:
            return False
        leader = _shili_leader(deep, role.get("paixi"))
        is_leader = leader is not None and _num(leader.get("id"), -2) == _num(role.get("id"), -1)
        return (is_leader and _num(row[2], 0) == 1) or ((not is_leader) and _num(row[2], 0) == 0)
    if op == 22 and len(row) >= 6:
        # [22, id1, t1, id2, t2, 倍率]：两派系影响力比 >= 倍率
        a = _role_typed(deep, row[1], row[2])
        b = _role_typed(deep, row[3], row[4])
        if a is None or b is None or _num(a.get("paixi"), -1) == _num(b.get("paixi"), -2):
            return False
        eb = _shili_effect(deep, b.get("paixi"))
        if not eb:
            return False
        return _shili_effect(deep, a.get("paixi")) / eb >= _num(row[5], 0)
    if op == 23 and len(row) >= 5:
        # [23, id1,t1, id2,t2]：第三方派系领袖是近臣且影响力 >= 两派之和
        a = _role_typed(deep, row[1], row[2])
        b = _role_typed(deep, row[3], row[4])
        if a is None or b is None:
            return False
        pa, pb = _num(a.get("paixi"), -1), _num(b.get("paixi"), -2)
        if pa == pb:
            return False
        third = next((i for i in range(3) if i != pa and i != pb), None)
        if third is None:
            return False
        leader = _shili_leader(deep, third)
        if leader is None or _num(leader.get("jinChen"), 0) != 1:
            return False
        return _shili_effect(deep, third) >= (_shili_effect(deep, pa) + _shili_effect(deep, pb))
    if op == 32 and len(row) >= 3:
        # [32, 卡id, 类型]：抽卡池存在该卡（ChouKaManager.isCardExsitByIdAndType）
        pool = deep.get("ChouKaManager") or {}
        for key in ("cardIds", "cards", "owned", "ids"):
            v = pool.get(key)
            if isinstance(v, list) and _num(row[1], -2) in [_num(x, -3) for x in v]:
                return True
        return False
    if op == 33 and len(row) >= 7:
        # [33, id1,t1, id2,t2, id3,t3]：首派系影响力最大，且皇威 > 另两派势力值之和
        rs = [_role_typed(deep, row[1], row[2]), _role_typed(deep, row[3], row[4]),
              _role_typed(deep, row[5], row[6])]
        if any(r is None for r in rs):
            return False
        e = [_shili_effect(deep, r.get("paixi")) for r in rs]
        return (e[0] > e[1] and e[0] > e[2]
                and _num(uim.get("huangwei"), 0) > (_num(rs[1].get("effectPower"), 0)
                                                   + _num(rs[2].get("effectPower"), 0)))
    if op == 36 and len(row) >= 7:
        # [36, id1,t1, id2,t2, actual, cmp]：两派系影响力差与 actual 按 cmp
        a = _role_typed(deep, row[1], row[2])
        b = _role_typed(deep, row[3], row[4])
        if a is None or b is None or _num(a.get("paixi"), -1) == _num(b.get("paixi"), -2):
            return False
        diff = _shili_effect(deep, a.get("paixi")) - _shili_effect(deep, b.get("paixi"))
        return compare(_num(row[5], 0), _num(row[6], 1), diff)
    if op == 39 and len(row) >= 4:
        # [39, 名臣id, 类型, 属性…]：任一奴婢该组属性和 > 本人
        role = _role_typed(deep, row[1], row[2])
        if role is None:
            return False
        attrs = row[3:]
        for nubi in (role.get("nubi") or []):
            if not isinstance(nubi, dict):
                continue
            s1 = sum(_num(nubi.get(a), 0) for a in attrs)
            s2 = sum(_num(role.get(a), 0) for a in attrs)
            if s1 > s2:
                return True
        return False
    if op == 40 and len(row) >= 4:
        # [40, 名臣id, 类型, cmp]：本派系影响力 与 其他两派之和 按 cmp
        role = _role_typed(deep, row[1], row[2])
        if role is None:
            return False
        p = role.get("paixi")
        return compare(_shili_effect(deep, p), _num(row[3], 0), _shili_total_effect_except(deep, p))
    if op == 41:
        # [41]：太监野心均值 + 0.1*皇威 > 有族谱官员野心均值
        tj_n = tj_s = zp_n = zp_s = 0
        for r in _roles(deep):
            yx = _num(r.get("yexin"), 0)
            if _num(r.get("sex"), -1) == 3:              # SEX_TYPE.TAI_JIAN
                tj_n += 1
                tj_s += yx
            zupu = r.get("zuPu") or {}
            if isinstance(zupu, dict) and _num(zupu.get("id"), -1) >= 0:
                zp_n += 1
                zp_s += yx
        left = 0.1 * _num(uim.get("huangwei"), 0) + tj_s / (tj_n or 1)
        return left > zp_s / (zp_n or 1)
    if op == 44 and len(row) >= 2:
        # [44, 物品id]：背包有该物品（isExsitUserItemById）
        for it in _item_rows(deep):
            if _num(it.get("id"), it.get("itemId", -2)) == _num(row[1], -3):
                return True
        for it in (uim.get("items") or []):
            if isinstance(it, dict) and _num(it.get("id"), it.get("itemId", -2)) == _num(row[1], -3):
                return True
        return False
    if op == 47 and len(row) >= 3:
        # [47, 阈值, cmp]：indexRandom(100) 与阈值按 cmp
        rng = ctx.get("rng") if isinstance(ctx, dict) else None
        r = (rng.randrange(100) if rng is not None else random.randrange(100))
        return compare(r, _num(row[2], 1), _num(row[1], 0))
    if op == 50 and len(row) >= 3:
        # [50, 阈值, cmp]：ItemManager type1 物品名 → userInfo 字段求和
        total = 0
        for it in _item_rows(deep, 1):
            total += _num(uim.get(it.get("name")), 0)
        return compare(total, _num(row[2], 0) if len(row) > 2 else 0, _num(row[1], 0))
    if op == 51 and len(row) >= 3:
        # [51, 阈值, cmp, 珍宝筛选条件…]：限定珍宝 num 求和
        conds = row[3:]
        total = 0
        for zb in _zhenbao_rows(deep):
            if conds and not _attr_cmp_chain(zb, conds):
                continue
            total += _num(zb.get("num"), 1)
        return compare(total, _num(row[2], 1), _num(row[1], 0))
    if op == 56 and len(row) >= 3:
        # [56, 卡id, 类型]：isNowUseCard
        for c in _cards_in_use(deep):
            if (_num(c.get("id"), c.get("cardId", -2)) == _num(row[1], -3)
                    and (len(row) < 3 or _num(c.get("type"), -1) == _num(row[2], -2))):
                if c.get("isUsingCard"):
                    return True
        return False
    if op == 57:
        # [57]：战报敌方首城是其国都（ctx.args.data[0].difang.data）
        data = ((ctx or {}).get("args") or {})
        try:
            city = data["data"][0]["difang"]["data"]
        except (KeyError, IndexError, TypeError):
            return False
        return _num(_country_capital(deep, city.get("guishu")), -2) == _num(city.get("id"), -1)
    if op == 66 and len(row) >= 4:
        # [66, 属性链…]：三派系领袖全部过链
        for i in range(3):
            leader = _shili_leader(deep, i)
            if leader is None or not _attr_cmp_chain(leader, row[1:]):
                return False
        return True
    if op == 69 and len(row) >= 2:
        # [69, 皮肤id…]：任一场景皮肤存在
        skins = deep.get("sceneSkin") or (deep.get("DataManager") or {}).get("sceneSkin") or {}
        if isinstance(skins, dict):
            return any(k in skins for k in [str(x) for x in row[1:]])
        return False
    if op == 70 and len(row) >= 2:
        # [70, 函数名, 参数…]：DialogueFuncManager 分发。
        # 原库含 objValue/$v/fightRuLuBtn/chuJueFuRu 等对白期求值函数；
        # cd_cardevent__card 全表 0 引用（属未使用 opcode），离线留注册位：
        # 有真值的函数按 ctx 求值，其余如实判 False。
        return _dialogue_func_gate(deep, row[1], ctx, args=row[2:])
    if op == 71 and len(row) >= 4:
        # [71, 属性链…]：ctx.country 过链
        country = (ctx or {}).get("country")
        if not isinstance(country, dict):
            return False
        return _attr_cmp_chain(country, row[1:])
    if op == 79 and len(row) >= 4:
        # [79, 属性链…]：ctx.visitor 过链
        visitor = (ctx or {}).get("visitor")
        if not isinstance(visitor, dict):
            return False
        return _attr_cmp_chain(visitor, row[1:])
    if op == 81 and len(row) >= 3:
        # [81, 阈值, cmp]：uim.jubenTaskRecord 键数
        rec = uim.get("jubenTaskRecord") or {}
        return compare(len(rec) if hasattr(rec, "__len__") else 0, _num(row[2], 1), _num(row[1], 0))
    if op == 82 and len(row) >= 3:
        # [82, 阈值, cmp]：军团攻击上限（JunTuanManager.junTuanAtkMax）
        mx = 0
        for j in _jun_tuan_rows(deep):
            mx = max(mx, _num(j.get("atkMax"), _num(j.get("atk"), 0)))
        return compare(mx, _num(row[2], 1), _num(row[1], 0))
    if op == 83 and len(row) >= 3:
        # [83, 阈值, cmp]：名妃概率（mingFeiGaiLv）离线按可选名妃数近似
        n = len([r for r in _roles(deep) if _num(r.get("type"), -1) == 2])
        return compare(n, _num(row[2], 1), _num(row[1], 0))
    if op == 84 and len(row) >= 3:
        # [84, 阈值, cmp]：名臣出现率（cdr5.mingChenRate）
        return compare(_num(uim.get("mingChenRate"), 0), _num(row[2], 1), _num(row[1], 0))
    if op == 85 and len(row) >= 4:
        # [85, 字段A, 字段B, cmp]：userInfo 两字段比较
        return compare(_num(uim.get(row[1]), 0), _num(row[3], 1), _num(uim.get(row[2]), 0))
    if op == 94 and len(row) >= 4:
        # [94, 属性链…]：任一派系领袖过链即真
        for i in range(3):
            leader = _shili_leader(deep, i)
            if leader is not None and _attr_cmp_chain(leader, row[1:]):
                return True
        return False
    if op == 100:
        # [100]：派系1影响力 > 派系0+派系2，且其领袖对派系2 亲密度>=65
        e0, e1, e2 = (_shili_effect(deep, i) for i in range(3))
        leader = _shili_leader(deep, 1)
        qmd = (leader or {}).get("paixi_qingmidu") or []
        return e1 > (e0 + e2) and (len(qmd) > 2 and _num(qmd[2], 0) >= 65)
    if op == 101 and len(row) >= 3:
        # [101, 阈值, cmp]：派系0 的近臣数
        n = len([r for r in _shili_members(deep, 0) if _num(r.get("jinChen"), 0) == 1])
        return compare(n, _num(row[2], 1), _num(row[1], 0))
    if op == 108 and len(row) >= 3:
        # [108, 开关id, 阈值, cmp]：getTriggerKaiGuan(id)
        kg = (deep.get("cardEvent") or {}).get("triggerKaiGuan") or {}
        v = kg.get(str(row[1]), kg.get(row[1]))
        return compare(_num(v, 0), _num(row[3], 0) if len(row) > 3 else 0, _num(row[2], 0))
    if op == 122 and len(row) >= 3:
        # [122, 阈值, cmp]：首都城的归属国
        cap = _country_capital(deep, 1)
        city = _city_row(deep, cap)
        if city is None:
            return False
        return compare(_num(city.get("guishu"), -1), _num(row[2], 1), _num(row[1], 0))
    if op == 125 and len(row) >= 4:
        # [125, 国id, 敌意上限, 数量]：同盟内低敌意国数
        u = _country_row(deep, row[1]) or {}
        uid = u.get("unionId")
        if uid is None or _num(uid, -1) == -1:
            return False
        n = 0
        rel = u.get("relationMap") or {}
        if isinstance(rel, dict):
            for k, v in rel.items():
                other = _country_row(deep, k) or {}
                diyi = _num((v or {}).get("diyi"), 9999) if isinstance(v, dict) else 9999
                if diyi <= _num(row[2], 0) and _num(other.get("unionId"), -2) == _num(uid, -1):
                    n += 1
        return n >= _num(row[3], 1)
    if op in (126, 127):
        # [126/127, 国id]：周天子领袖 / 诸侯（离线无 ZhouTianZi 数据 → 看存档字段）
        zt = deep.get("ZhouTianZiManager") or {}
        key = "leaderId" if op == 126 else "lordIds"
        v = zt.get(key)
        if isinstance(v, list):
            return _num(row[1], -2) in [_num(x, -3) for x in v]
        return _num(v, -2) == _num(row[1], -1)
    if op == 128 and len(row) >= 2:
        # [128, 国id…]：本国同盟不含这些国
        me = _country_row(deep, 1) or {}
        uid = me.get("unionId")
        if uid is None or _num(uid, -1) == -1:
            return False
        members = (deep.get("ProUnionManager") or {}).get(str(uid)) or {}
        ids = [_num(x, -3) for x in (members.get("countryIdList") or [])]
        return all(_num(x, -3) not in ids for x in row[1:])
    if op == 129 and len(row) >= 3:
        # [129, 国id, 参数, …]：ctx.country.id==e1 且 args∈row[2:] 且 ctx.data 含 1
        country = (ctx or {}).get("country") or {}
        args = (ctx or {}).get("args")
        data = (ctx or {}).get("data")
        if not country or args is None or not data:
            return False
        return (_num(row[1], -2) == _num(country.get("id"), -1)
                and args in row[2:] and 1 in (data if isinstance(data, list) else []))
    if op == 130 and len(row) >= 4:
        # [130, 国A, 国B, cmp]：两国领地数比较
        return compare(_len_lingdi(deep, row[1]), _num(row[3], 1), _len_lingdi(deep, row[2]))
    if op == 142 and len(row) >= 4:
        # [142, 阈值, cmp, 属性链…]：全城市满足链的计数
        n = sum(1 for c in (deep.get("cityMap") or [])
                if isinstance(c, dict) and _attr_cmp_chain(c, row[3:]))
        return compare(n, _num(row[2], 1), _num(row[1], 0))
    if op == 151 and len(row) >= 7:
        # [151, condA$, condB$, 属性, cmp, 阈值, cmp2]：两组角色交叉比较计数
        ga = _roles_by_params(deep, _split_params(row[1]))
        gb = _roles_by_params(deep, _split_params(row[2]))
        if not ga or not gb:
            return False
        attr = row[3]
        n = 0
        for x in ga:
            if not any(compare(x.get(attr), _num(row[4], 1), y.get(attr)) for y in gb):
                n += 1
        return compare(n, _num(row[6], 1), _num(row[5], 0))
    if op == 160:
        # [160]：本国领地含战争初始城（FightManager.initCitys）
        init = set(_num(x, -2) for x in ((deep.get("FightManager") or {}).get("initCitys") or []))
        if not init:
            return False
        return any(_num(c.get("id"), -1) in init for c in _country_cities(deep, 1))
    if op == 166 and len(row) >= 3:
        # [166, 阈值, cmp, 建筑id…]：已建成计数
        n = sum(1 for b in row[3:] if _build_finish(deep, b))
        return compare(n, _num(row[2], 1), _num(row[1], 0))
    if op == 230 and len(row) >= 4:
        # [230, 属性链…]：globaData（运行时全局，存档无 → 假）
        blob = _rt(deep, "globaData")
        return False if blob is None else _attr_cmp_chain(blob, row[1:])
    if op == 232 and len(row) >= 3:
        # [232, 阈值, cmp, 链路…]：康熙国力（KangXiManager，存档无 → 假）
        return False
    if op == 234 and len(row) >= 3:
        # [234, 国id, 目标国id]：邻近国
        near = ((deep.get("MapManager") or {}).get("nearCountry") or {}).get(str(row[1]))
        if isinstance(near, list):
            return _num(row[2], -2) in [_num(x, -3) for x in near]
        return False
    if op == 235 and len(row) >= 5:
        # [235, 链A#, 链B#, cmp, 系数]：两派系影响力比较
        a, b = _split_params(row[1]), _split_params(row[2])
        return compare(_paixi_from_chain(deep, a), _num(row[3], 1),
                       _paixi_from_chain(deep, b) * _num(row[4], 1))
    if op == 242 and len(row) >= 4:
        # [242, 参数, 阈值, cmp]：机胡灭名人数（JiHuManager，存档无 → 假）
        return False
    if op == 244 and len(row) >= 7:
        # [244, id1,t1, id2,t2, attrA, attrB, actual, cmp]
        a = _role_typed(deep, row[1], row[2])
        b = _role_typed(deep, row[3], row[4])
        if a is None or b is None:
            return False
        d = _num(a.get(row[5]), 0) - _num(b.get(row[6]), 0)
        return compare(_num(row[7], 0), _num(row[8], 1) if len(row) > 8 else 1, d)
    if op == 250 and len(row) >= 4:
        # [250, 参数, 阈值, cmp]：赵旭派系把兵数（ZhaoXuManager，存档无 → 假）
        return False
    if op == 254 and len(row) >= 4:
        # [254, 属性链…]：ctx.juntuan 过链
        jt = (ctx or {}).get("juntuan")
        if not isinstance(jt, dict):
            return False
        return _attr_cmp_chain(jt, row[1:])
    if op == 258 and len(row) >= 2:
        # [258, id…]：天命全选（G_Global，存档无 → 假）
        return False
    if op in (260, 266, 269, 270, 271, 272, 275):
        # G_Global 各玩法数据（zydd_num / cp_chapterUnlock / zlzz_data / jdtt_data /
        # sfcy_attrs / lhzt_data / sqlz_data）→ 运行时全局，存档无真值
        return False
    if op == 261 and len(row) >= 4:
        # [261, 阈值, cmp, 条件链]：Card2025ZnqMgr.wupin 计数（存档无 → 假）
        return False
    if op == 262 and len(row) >= 5:
        # [262, 阈值, cmp, 名人id, from, …]：getMingrenByIdAndFrom 命中数
        n = 0
        for i in range(3, len(row) - 1, 2):
            for r in _roles(deep):
                if (_num(r.get("mingrenId"), -2) == _num(row[i], -1)
                        and _num(r.get("mingren_type"), -2) == _num(row[i + 1], -1)):
                    n += 1
                    break
        return compare(n, _num(row[2], 1), _num(row[1], 0))
    if op == 263 and len(row) >= 4:
        # [263, 阈值, cmp, 条件…]：限定珍宝 num 和
        total = sum(_num(z.get("num"), 1) for z in _zhenbao_rows(deep))
        return compare(total, _num(row[2], 1), _num(row[1], 0))
    if op == 264 and len(row) >= 9:
        # [264, 名人id, from, 属性, 系数, 字段, 系数2, 阈值, cmp]
        got = None
        for r in _roles(deep):
            if (_num(r.get("mingrenId"), -2) == _num(row[1], -1)
                    and _num(r.get("mingren_type"), -2) == _num(row[2], -1)):
                got = r
                break
        if got is None:
            return False
        d = (_num(uim.get(row[5]), 0) * _num(row[6], 0) * 0.01
             - _num(got.get(row[3]), 0) * _num(row[4], 0) * 0.01)
        return compare(d, _num(row[8], 1), _num(row[7], 0))
    return False


def _role_count(deep, conds):
    """dealTriggerType53Func：getRoleListByParams 计数的离线等价。"""
    cnt = 0
    for r in (((deep.get("roleManagr") or {}).get("dataMap")) or []):
        if not isinstance(r, dict):
            continue
        ok = True
        for i in range(0, len(conds) - 2, 3):
            if not compare(r.get(conds[i]), conds[i + 2], conds[i + 1]):
                ok = False
                break
        if ok:
            cnt += 1
    return cnt


def _zhenbao_num(deep, zb_id):
    """ZhenBaoManager.findZhenBaoNum(id)：珍宝库含该 id 的数量。"""
    import story_inventory
    return sum(n for tid, _, _, n in story_inventory.stock(deep) if tid == zb_id)


def _is_use_card(deep, card_id, times):
    """cdr4.isUseCard(cardId, times)：该卡是否已用过 times 次。"""
    ce = deep.get("cardEvent") or {}
    tt = ce.get("triggerTimes") or {}
    return _num(tt.get(str(card_id), tt.get(card_id))) >= _num(times, 1)


def _country_attr_cmp(deep, country_id, attr, value, cmp_code):
    """dealTriggerType123Func：国家属性与 value 按 cmp 比较。"""
    for scope in ("CountryManager", "countryDataMap", "countries"):
        blob = deep.get(scope)
        rows = list(blob.values()) if isinstance(blob, dict) else (blob or [])
        for c in rows:
            if isinstance(c, dict) and _num(c.get("id"), -1) == _num(country_id, -2):
                return compare(c.get(attr), cmp_code, value)
    return False


def _mingchen_gate(deep, role_id, role_type, ctx_role):
    """op4/op16/op28：名臣/名妃在场门（getMingChenById + 在场/本人语义）。"""
    target = None
    for r in (((deep.get("roleManagr") or {}).get("dataMap")) or []):
        if isinstance(r, dict) and r.get("id") == role_id:
            target = r
            break
    if target is None:
        return True            # 原口径：人不在 → 通过（e[2] 缺省）
    if ctx_role is not None and isinstance(ctx_role, dict):
        return ctx_role.get("id") == target.get("id")
    return True                # 无上下文 role：按「在场即可」通过


def _attr_cmp_chain(obj, chain):
    """isRoleAttrAndCompare 等价：扁平 [attr, value, cmp] 三元组链，全过才真。"""
    for i in range(0, len(chain) - 2, 3):
        if not compare(obj.get(chain[i]), chain[i + 2], chain[i + 1]):
            return False
    return True


def _city_row(deep, city_id):
    for c in (deep.get("cityMap") or []):
        if isinstance(c, dict) and _num(c.get("id"), -1) == _num(city_id, -2):
            return c
    return None


def _city_field(deep, city_id, field):
    c = _city_row(deep, city_id)
    return c.get(field) if c else None


def _country_row(deep, country_id):
    for c in (deep.get("shiLiMap") or []):
        if isinstance(c, dict) and (_num(c.get("idTrue"), -1) == _num(country_id, -2)
                                    or _num(c.get("id"), -2) == _num(country_id, -2)):
            return c
    return None


def _build_finish(deep, build_id):
    """SceneManager.jianZhuMoudle.isBuildFinish 等价：buildMap 里该建筑已建成。"""
    jz = deep.get("JianZhuMoudle") or {}
    for scope in ("buildMap", "jianZhu", "buildDatas"):
        blob = jz.get(scope)
        rows = list(blob.values()) if isinstance(blob, dict) else (blob or [])
        for b in rows:
            if not isinstance(b, dict):
                continue
            if _num(b.get("id"), b.get("buildId", -1)) != _num(build_id, -2):
                continue
            if _num(b.get("finish"), b.get("isFinish", b.get("level", 0))) > 0:
                return True
    return False


def _shili_effect(deep, shili_id):
    """ShiLiManager.getEffectPower 等价：shiLiMap 行的影响力数值。"""
    c = _country_row(deep, shili_id) or {}
    return _num(c.get("effectPower"), _num(c.get("effect_power"), _num(c.get("power"))))


def _shili_avg(deep, shili_id):
    """getAvgByShiLiId(id,1) 离线近似：该国所有城的平均战力相关属性。"""
    vals = []
    for c in (deep.get("cityMap") or []):
        if isinstance(c, dict) and _num(c.get("guishu"), -1) == _num(shili_id, -2):
            vals.append(_num(c.get("zhanli"), _num(c.get("hp"))))
    return sum(vals) / len(vals) if vals else 0


def _waijiao_relation(deep, country_a, country_b, relation):
    """isCountryRelation 离线近似：zhuZuoData/waijiao 无专表时按联姻记录判断。"""
    c = _country_row(deep, country_b) or {}
    ly = c.get("_lianyin") or []
    if relation == 1 and isinstance(ly, list):      # 联姻类关系
        return len(ly) > 0
    return False


def _country_lingdi_count(deep, country_id):
    """MapManager.getCountryLingDiById(id).length 的离线等价：
    数 city 表里 guishu==country_id 的城数。字段名按存档实际多认几个。"""
    count = 0
    for scope in ("CityManager", "MapManager", "cityDataMap", "citys"):
        blob = deep.get(scope)
        rows = []
        if isinstance(blob, dict):
            rows = list(blob.values())
        elif isinstance(blob, list):
            rows = blob
        for c in rows:
            if not isinstance(c, dict):
                continue
            gs = c.get("guishu", c.get("countryId", c.get("belong")))
            if gs is None:
                continue
            if _num(gs, -1) == _num(country_id, -2):
                count += 1
    return count


def _junben_ids(deep):
    """DiJianManager.getJunbenIds() 的离线等价：军本卡 id 列表。"""
    dj = deep.get("DiJianManager") or {}
    for key in ("junbenIds", "junben", "junBenList"):
        v = dj.get(key)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, (int, float, str))]
    return []


def _find_role(deep, role_id):
    for r in (((deep.get("roleManagr") or {}).get("dataMap")) or []):
        if isinstance(r, dict) and r.get("id") == role_id:
            return r
    return None


# ── 长尾 opcode 辅助（2026-11-16 第二批源码考证）────────────────────────────────

def _roles(deep):
    return [r for r in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
            if isinstance(r, dict)]


def _role_typed(deep, role_id, role_type=None):
    """getMingChenById(id, type)：按 id 找人，type 给了就再校验 type。"""
    for r in _roles(deep):
        if _num(r.get("id"), -2) != _num(role_id, -1):
            continue
        if role_type is not None and _num(r.get("type"), -99) != _num(role_type, -98):
            continue
        return r
    return None


def _country_cities(deep, country_id, exclude_capital=False):
    rows = [c for c in (deep.get("cityMap") or [])
            if isinstance(c, dict) and _num(c.get("guishu"), -1) == _num(country_id, -2)]
    if exclude_capital:
        cap = _country_capital(deep, country_id)
        rows = [c for c in rows if _num(c.get("id"), -1) != _num(cap, -2)]
    return rows


def _country_capital(deep, country_id):
    """首都：uim/my_country 优先，其次 shiLiMap.capital。"""
    uim = deep.get("UserInfoManager") or {}
    mc = uim.get("my_country") or {}
    if _num(mc.get("id"), -1) == _num(country_id, -2) or _num(country_id, 1) == 1:
        for key in ("capital", "capitalId", "capitalCity"):
            if mc.get(key) is not None:
                return mc.get(key)
    c = _country_row(deep, country_id) or {}
    for key in ("capital", "capitalId", "capitalCity"):
        if c.get(key) is not None:
            return c.get(key)
    for key in ("capital", "capitalId"):
        if uim.get(key) is not None:
            return uim.get(key)
    return None


def _shili_leader(deep, shili_id):
    """ShiLiManager.getLeader(paixi)：派系领袖。离线取 shiLiMap leaderId/leader。"""
    c = _country_row(deep, shili_id) or {}
    for key in ("leaderId", "leader", "leader_id"):
        if c.get(key) is not None:
            return _find_role(deep, c.get(key))
    return None


def _shili_members(deep, shili_id):
    return [r for r in _roles(deep) if _num(r.get("paixi"), -1) == _num(shili_id, -2)]


def _shili_total_effect_except(deep, shili_id, total=3):
    s = 0
    for i in range(total):
        if i != _num(shili_id, -2):
            s += _shili_effect(deep, i)
    return s


def _split_params(s):
    """MathUtils.getSplitcontent(s,'#') → 参数列表（数值化）。"""
    if isinstance(s, (list, tuple)):
        return list(s)
    out = []
    for part in str(s).split("#"):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            try:
                out.append(float(part))
            except ValueError:
                out.append(part)
    return out


def _roles_by_params(deep, conds):
    """getRoleListByParams([cond…])：cond 为 [attr, val, cmp, attr, val, cmp…]。"""
    conds = [c for c in (conds or []) if c is not None]
    out = []
    for r in _roles(deep):
        ok = True
        for i in range(0, len(conds) - 2, 3):
            if not compare(r.get(conds[i]), conds[i + 2], conds[i + 1]):
                ok = False
                break
        if ok:
            out.append(r)
    return out


def _rt(deep, name):
    """运行时全局（G_Global/globaData/lhzt_data…）在存档里没有 → None。"""
    return deep.get(name)


def _item_rows(deep, item_type=None):
    im = deep.get("ItemManager") or {}
    for key in ("items", "itemMap", "dataMap", "itemList"):
        rows = im.get(key)
        if isinstance(rows, dict):
            rows = list(rows.values())
        if isinstance(rows, list):
            rows = [x for x in rows if isinstance(x, dict)]
            if item_type is None:
                return rows
            return [x for x in rows if _num(x.get("type"), -1) == _num(item_type, -2)]
    return []


def _zhenbao_rows(deep):
    """在持珍宝行（ItemManager.zhenBaoBag / ZhenBaoManager.*）。"""
    for blob in (deep.get("ItemManager") or {}, deep.get("ZhenBaoManager") or {}):
        for key in ("zhenBaoBag", "zhenbaos", "dataMap", "list", "bag"):
            rows = blob.get(key)
            if isinstance(rows, dict):
                rows = list(rows.values())
            if isinstance(rows, list):
                return [x for x in rows if isinstance(x, dict)]
    return []


def _jun_tuan_rows(deep):
    rows = deep.get("userjunTuan")
    if isinstance(rows, dict):
        rows = list(rows.values())
    return [x for x in (rows or []) if isinstance(x, dict)]


def _len_lingdi(deep, country_id):
    """MapManager.getCountryLingDiById(id).length（按 cityMap.guishu 数）。"""
    return len(_country_cities(deep, country_id))


# DialogueFuncManager 注册位：接线 dialogue_funcs.dispatch（28 用例全绿模块）。
# 原 opcode70 语义：对白期求值函数返回 truthy/falsy；dispatch 的 value 即返回值。
def _dialogue_func_gate(deep, name, ctx, args=None):
    try:
        import dialogue_funcs
    except ImportError:
        return False
    try:
        out = dialogue_funcs.dispatch(deep, name, args=args or [], ctx=ctx or {})
    except Exception:
        return False
    if not isinstance(out, dict) or not out.get("ok"):
        return False
    value = out.get("value")
    # pending 视为已受理（对白函数成功进入等待），谓词层按 truthy。
    if out.get("status") == "pending":
        return True
    return bool(value)


def _paixi_from_chain(deep, chain):
    """235 用：链里首元素当派系 id，其余当属性链，取派系影响力。"""
    if not chain:
        return 0
    pid = chain[0]
    return _shili_effect(deep, pid)


def _city_change_owner(deep, city, country_row):
    """changeLingDi({guishu: …}, city)：换城归属 + 换知府/总兵（最小）。"""
    if not isinstance(city, dict):
        return
    old = city.get("guishu")
    cid = (country_row or {}).get("idTrue")
    if cid is None:
        cid = (country_row or {}).get("id")
    city["guishu"] = cid
    wenhua = (country_row or {}).get("_wenhua")
    for slot in ("zhifu", "zongbing"):
        cur = city.get(slot)
        if not isinstance(cur, dict):
            city[slot] = {"id": None, "countryId": cid, "wenhua": wenhua,
                          "note": "createZhiFuOrZongBing 最小占位"}
    return old


def _obj_attr_add(obj, chain, default_abs=False):
    """objectAttrAdd(obj, [k,v,k,v…])：逐对加（奇偶错位时按 abs 语义退化）。"""
    if not isinstance(obj, dict):
        return
    for i in range(0, len(chain) - 1, 2):
        k = chain[i]
        if not isinstance(k, str):
            continue
        v = _num(chain[i + 1], None)
        if v is None:
            continue
        if default_abs:
            obj[k] = v
        else:
            obj[k] = _num(obj.get(k), 0) + v


def _waijiao_set(deep, country_row, diyi, relation):
    """saveWaiJiaoGuanXi 的离线落点：关系国行上的 _diyi/relation 字段。"""
    if not isinstance(country_row, dict):
        return
    country_row["_diyi"] = diyi
    country_row["_relation"] = relation


KNOWN_TRIGGER_OPS = {
    1: "userInfo>=值", 8: "userInfo 比较码", 15: "时段白名单",
    46: "角色属性 比较码",
    3: "角色属性成对阈值(CET3)",
    # 本轮源码考证新增
    5: "卡已触发门(isTrigger)", 6: "回合==N", 7: "回合>=N",
    13: "开关比较(triggerKaiGuan)", 14: "上下文result比较",
    19: "国家领地数比较", 243: "军本卡在场",
    53: "角色计数门", 38: "珍宝在场门", 31: "卡已用门",
    123: "国家属性比较", 4: "名臣在场门", 16: "名妃在场门",
    67: "按钮id门(args)", 72: "参数白名单门(args)",
    18: "城归属门", 62: "上下文城市属性", 54: "军团计数门",
    52: "邻国计数门", 59: "回合整除门", 73: "args白名单门",
    21: "建筑全落成门", 75: "势力影响差门", 27: "战报敌方城市门",
    26: "战报名将门", 28: "名人在场门(带type)", 2: "势力平均属性门",
    29: "国家关系门", 24: "卡触发满回合门", 20: "卡触发次数门",
    42: "账内卡全触发门", 34: "回合比较门", 10: "参数名臣id门",
    43: "参数名人门", 58: "上下文角色属性链门", 17: "皇子近臣门",
    74: "皇庄属性门", 124: "领地唯一门", 63: "领地无匹配门",
    96: "随从计数门", 35: "随从存在门", 37: "类型角色均值门",
    64: "角色参数门", 65: "随从参数门", 45: "珍宝限定门",
    49: "对食数量门", 55: "任务存在门", 68: "三势力均值门",
    48: "卡效值比较门(cardToOtherAttrUpdate2)",
    # ── 第二批长尾（2026-11-16 源码全量提取后实装）──────────────────────────────
    9: "天气白名单", 12: "名臣是否派系领袖",
    22: "两派系影响力比", 23: "第三方派系领袖近臣且压两派",
    32: "抽卡池含卡", 33: "首派系最强且皇威压两派",
    36: "两派系影响力差比较", 39: "奴婢属性和超本人",
    40: "本派系 vs 其他两派之和", 41: "太监野心均值超族谱官员",
    44: "背包有物品", 47: "随机数比较门",
    50: "物品名对应属性求和", 51: "限定珍宝数量求和",
    56: "正在使用卡门", 57: "战报敌方首城是国都",
    66: "三派系领袖全过链", 69: "场景皮肤存在",
    70: "DialogueFuncManager 分发",
    71: "上下文国家属性链", 79: "上下文来客属性链",
    81: "剧本任务记录数", 82: "军团攻击上限",
    83: "名妃概率", 84: "名臣出现率",
    85: "userInfo 两字段比较", 94: "任一派系领袖过链",
    100: "派系1压其余且领袖亲密度高", 101: "派系0近臣数",
    108: "开关比较(全格式)", 122: "首都归属比较",
    125: "同盟内低敌意国数", 126: "周天子领袖", 127: "周天子诸侯",
    128: "同盟不含指定国", 129: "上下文国家+参数+数据门",
    130: "两国领地数比较", 142: "全城市条件计数",
    151: "两组角色交叉比较计数", 160: "领地含战争初始城",
    166: "建筑建成计数", 230: "globaData 属性链(运行时)",
    232: "康熙国力(运行时)", 234: "邻近国门",
    235: "两派系影响力比较", 242: "机胡灭名人数(运行时)",
    244: "两名臣属性差比较", 250: "赵旭派系把兵数(运行时)",
    254: "上下文军团属性链", 258: "天命全选(运行时)",
    260: "zydd_num(运行时)", 261: "卡片物品计数(运行时)",
    262: "名人id+来源命中数", 263: "限定珍宝数量求和(全)",
    264: "userInfo 对比名人属性差", 266: "章节解锁(运行时)",
    269: "zlzz_data(运行时)", 270: "jdtt_data(运行时)",
    271: "sfcy_attrs(运行时)", 272: "lhzt_data(运行时)",
    275: "sqlz_data(运行时)",
}


def _group_ok(rows, deep, ctx_role, unknown=None, ctx=None):
    """一组条件：**行间 AND**（表里 trigger 就是扁平行列表）。空组为真。"""
    rows = [r for r in (rows or []) if isinstance(r, list) and r]
    if not rows:
        return True
    ok = True
    for r in rows:
        if r[0] not in KNOWN_TRIGGER_OPS:
            if unknown is not None:
                unknown.append(r)
            ok = False
            continue
        if not eval_trigger_row(r, deep, ctx_role, ctx=ctx):
            ok = False
    return ok


def card_fires(card, deep, ctx_role=None, rng=None, mode="strict", unknown=None, ctx=None,
               rate_checked=False):
    """单卡是否命中。顺序（EVENT_PIPELINE §cdr6.2-3）：rate 先随机，再查条件。

    mode="strict"：未考证 opcode → 该行判假（默认，保守不误触发）。
    mode="lenient"：未考证 opcode → 该行**跳过**（其余行仍 AND）。
                     这是给「剧情全开」用的降级档，会在报告里标注降级卡数。
    ctx：节点上下文（如 {"args": 按钮id, "result": 战斗结果}），供 op14/67/72。
    """
    if not isinstance(card, dict):
        return False
    if card.get("filter") == 1:
        return False
    rate = card.get("rate") or 0
    if rate and not rate_checked:
        r = (rng if rng is not None else _rng_static).random()
        if int(r * 100) >= rate:            # indexRandom(100) < rate
            return False
    t0, t1 = card.get("trigger") or [], card.get("trigger1") or []
    if mode == "lenient":
        ok0 = _group_lenient(t0, deep, ctx_role, ctx=ctx)
        ok1 = _group_lenient(t1, deep, ctx_role, ctx=ctx) if t1 else False
    else:
        ok0 = _group_ok(t0, deep, ctx_role, unknown, ctx=ctx)
        ok1 = _group_ok(t1, deep, ctx_role, unknown, ctx=ctx) if t1 else False
    if not t0 and not t1:
        return True
    return ok0 or ok1


def _group_lenient(rows, deep, ctx_role, ctx=None):
    rows = [r for r in (rows or []) if isinstance(r, list) and r]
    if not rows:
        return True
    for r in rows:
        if r[0] in KNOWN_TRIGGER_OPS and not eval_trigger_row(r, deep, ctx_role, ctx=ctx):
            return False
    return True


# ── 奖励派发（只实装已考证 opcode；其余如实记录为「未支持」）────────────────────

KNOWN_REWARD_OPS = {
    1: "userInfo 三元组(k,v,is_abs)", 3: "角色属性逐对加", 82: "对白续组flag",
    13: "开关赋值/累加(triggerKaiGuan)", 8: "标记卡已触发",
    60: "setTime(2=过一天)", 14: "角色属性逐对加(带type位)",
    84: "剧本事件记录(jubenEventRecord)", 50: "国运记录",
    33: "递归触发卡", 22: "按类型角色批量加属性", 160: "军团批量加属性",
    4: "珍宝入库", 5: "丹药入库", 16: "加药材",
    10: "改城归属", 2: "全城市属性加", 19: "指定国城市属性",
    15: "势力数据更新", 11: "删角色", 21: "showUI请求",
    38: "随机buff", 58: "清buff", 17: "外交关系记录",
    6: "抽名臣", 9: "抽名妃", 23: "造随从",
    29: "任命知府/总兵(最小)", 34: "调任官职(最小)",
    75: "势力数据更新(_shiLi)", 26: "类型角色批量加(带abs)",
    25: "迁都", 103: "选角色入上下文", 20: "坐老身故数据",
    24: "城属性(含百分比)", 39: "开关赋值(变格式)", 41: "随机撤近臣",
    49: "国运开始记录", 59: "月度国运事件", 73: "删上下文角色",
    76: "指定国城市属性(别名)", 77: "工建材料", 88: "字符串参数链",
    101: "区间随机加", 104: "转随从", 105: "转美人",
    115: "角色镜像userInfo", 117: "角色属性三元组(带abs)",
    118: "建宫殿(最小)", 32: "直进名妃", 18: "造人(无概率)",
    40: "有孕(最小)", 46: "养子(最小)", 116: "材料入库",
    102: "随机珍宝入库", 113: "随机珍宝×N", 47: "移城",
    70: "UI请求", 87: "UI请求", 107: "hideUI", 112: "UI请求",
    31: "选秀表请求", 67: "场景皮肤重置", 66: "对白函数请求",
    71: "场景跳转请求", 145: "入朝为官(最小)",
    12: "卡效结算(cardToOtherAttrUpdate2)",
    # ── 第二批 reward 长尾（2026-11-16 源码全量提取后实装）──────────────────────
    28: "两国领地对调", 30: "造将领+建军团",
    35: "上下文名人加属性", 36: "事件结果批量结算",
    42: "逐城换归属(排除首都)", 43: "按文化造名妃",
    45: "上下文国家加属性", 48: "clone 建国+割地+分派",
    63: "造奴婢", 65: "战败失城",
    72: "皇帝驾崩", 78: "抽名人造人", 79: "按上下文名人再造人",
    80: "随机删半数珍宝", 83: "百分比收复城市",
    85: "剧本任务记录(董卓)", 90: "daJiData 属性(运行时)",
    100: "皇子造反夺城", 108: "取异域城市入上下文",
    110: "瓜分国家城市", 114: "同文化称臣",
    124: "成就id追加", 125: "百分比割地",
    126: "失首都迁都", 127: "指定新首都",
    128: "角色据城失城", 130: "王爷分封",
    131: "敌意扩散", 132: "阵营小国称臣",
    134: "同姓名人+珍宝", 135: "两国互换名号首都领地",
    136: "造蛮族", 137: "入盟并调敌意",
    138: "showUI 字符串", 140: "四元组外交批量",
    153: "大都护府城(运行时)", 166: "上下文城市失城",
    167: "三元组批造角色", 168: "造人+逐对属性",
    169: "军团回京", 170: "御驾亲征 UI",
    176: "城市对半瓜分", 177: "扣钱+萧氏野心+皇子造反值",
    180: "上下文城市按百分比改", 181: "上下文城市加属性",
    182: "选下任皇帝 UI", 189: "逐 id 授官",
    194: "科技 initData(运行时)", 208: "农家/密探 initData(运行时)",
    220: "竞拍城市 UI", 225: "靖难起兵",
    227: "按名人处死", 229: "上下文数据组加属性",
    230: "userInfo 链(G_User)", 231: "条件筛选角色批量加",
    234: "条件筛选国家批量加", 235: "择文化 UI",
    252: "逐城换知府为名臣", 253: "病毒官员",
    254: "武林转随从/造随从", 268: "userInfo 百分比转移",
}


def deal_reward(deep, reward, ctx_role=None, ctx=None, rng=None):
    """Execute rewards with a request-local shared random stream and context."""
    context = ctx if isinstance(ctx, dict) else (_REWARD_CONTEXT.get() or {})
    if ctx_role is not None:
        context['role'] = ctx_role
    random_token = _RANDOM_SOURCE.set(rng if rng is not None else _RANDOM_SOURCE.get())
    context_token = _REWARD_CONTEXT.set(context)
    try:
        return _deal_reward_impl(deep, reward, ctx_role, context)
    finally:
        _REWARD_CONTEXT.reset(context_token)
        _RANDOM_SOURCE.reset(random_token)


def _deal_reward_impl(deep, reward, ctx_role=None, ctx=None):
    """执行一条卡的 reward 列表（原序）。返回 (deltas, unsupported, wants_dialogue)。

    实装口径（源码 dealRewardTypeNFunc 提取）：
    - [1, k1, v1, abs1, k2, v2, abs2…]  → setUserInfo 三元组；abs==1 绝对赋值否则 +=
    - [3, roleId, attr, d, attr, d…]    → roleId==-1 取上下文 role；!=-1 时 e[2] 是
                                          ROLE_TYPE 占位，逐对从 e[3] 起
    - [13, 开关id, val, acc?]           → acc==1 累加否则赋值（triggerKaiGuan）
    - [8, cardId]                       → setTriggerTimesArrive：triggerTimes 记为 times
    - [14, roleId, attr, d…]            → 同 op3（独立函数体，形状相同）
    - [60, 1|2]                         → setTime（2=过一天，交 timesys；本函数内不推时辰，
                                          只记录 wants_time，由调用方决定）
    - [84, id]                          → jubenEventRecord.push({id,time})
    - [50, id]                          → 国运记录 end 于当前回合
    - [33, cardId]                      → 递归触发单卡（深度限 3）
    - [22, 名人类型, roleType, attr, d…]→ 按类型批量角色属性加
    - [160, attr, d…]                   → 军团批量属性加（junTuanList）
    - [4, zbId…]                        → 珍宝入库（-1 随机，离线记 wants_random）
    - [5, dyId…]                        → 丹药入库（同上）
    - [16, ycId]                        → 加药材
    - [82, …]                           → 对白续组 flag → wants_dialogue
    其余（改城归属 10、showUI 21、buff 38/58、势力 15、城市 2/19、外交 17、
    抽名臣 6/名妃 9、删角色 11、官职 34/29、随从 23、cardToOtherAttr 12）→
    unsupported 如实记录，不臆造落点。
    """
    deltas, unsupported, wants_dialogue = [], [], False
    uim = deep.setdefault("UserInfoManager", {})
    ce = deep.setdefault("cardEvent", {})
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
    _ctx_state = ctx if isinstance(ctx, dict) else {}
    if ctx_role is not None:
        _ctx_state['role'] = ctx_role
    else:
        _ctx_state.setdefault('role', None)

    def _role_of(rid):
        if rid == -1:
            return _ctx_state["role"]
        for r in dm:
            if isinstance(r, dict) and r.get("id") == rid:
                return r
        return None

    def _role_pairs(role, rid_label, pairs):
        for i in range(0, len(pairs) - 1, 2):
            attr, d = pairs[i], _num(pairs[i + 1], None)
            if not isinstance(attr, str) or d is None:
                continue
            cur = role.get(attr)
            if isinstance(cur, (int, float)) and not isinstance(cur, bool):
                role[attr] = cur + d
            else:
                role[attr] = d
                cur = None
            deltas.append({"who": role.get("name") or rid_label, "attr": attr,
                           "delta": d, "from": cur, "to": role[attr]})

    for row in (reward or []):
        if not isinstance(row, list) or not row:
            continue
        op = row[0]
        from runtime_events import REWARD_OPS, apply_reward
        if op in REWARD_OPS:
            result = apply_reward(row, deep, ctx=_ctx_state,
                                  hooks=_runtime_hooks(deep, _ctx_state),
                                  rng=_RANDOM_SOURCE.get())
            _mechanism_report(_ctx_state, 'reward', row, result)
            deltas.extend(result.get('deltas') or [])
            if not result.get('ok'):
                unsupported.append({'reward': list(row), 'status': result.get('status'),
                                    'missing': result.get('missing', []),
                                    'reason': result.get('reason') or result.get('text')})
            continue
        if op == 1 and len(row) >= 4:
            # 三元组 [k, v, is_abs]：abs==1 绝对赋值，否则累加（源码）
            ok_any = False
            for i in range(1, len(row) - 2, 3):
                k, v, is_abs = row[i], _num(row[i + 1], None), row[i + 2]
                if not isinstance(k, str) or v is None:
                    continue
                cur = uim.get(k)
                if is_abs == 1 or not isinstance(cur, (int, float)) \
                        or isinstance(cur, bool):
                    uim[k] = v
                    deltas.append({"who": "userInfo", "attr": k, "set": v,
                                   "from": cur if isinstance(cur, (int, float))
                                   and not isinstance(cur, bool) else None,
                                   "to": v})
                else:
                    uim[k] = cur + v
                    deltas.append({"who": "userInfo", "attr": k, "delta": v,
                                   "from": cur, "to": uim[k]})
                ok_any = True
            if not ok_any:
                unsupported.append([op, "无可执行三元组"])
        elif op in (3, 14) and len(row) >= 4:
            role = _role_of(row[1])
            if role is None:
                unsupported.append([op, row[1], "上下文无该角色"])
                continue
            pairs = row[2:] if row[1] == -1 else row[3:]
            _role_pairs(role, row[1], pairs)
        elif op == 13 and len(row) >= 3:
            kg = ce.setdefault("triggerKaiGuan", {})
            key = str(row[1])
            cur = _num(kg.get(key, kg.get(row[1])))
            new = cur + _num(row[2]) if len(row) > 3 and row[3] == 1 else _num(row[2])
            kg[key] = new
            deltas.append({"who": "triggerKaiGuan", "attr": key,
                           "from": cur, "to": new})
        elif op == 8 and len(row) >= 2:
            tt = ce.setdefault("triggerTimes", {})
            cards = _table("cd_cardevent__card")
            c = cards.get(int(row[1])) or {}
            key = str(row[1])
            tt[key] = _num(c.get("times"), 1) or 1
            deltas.append({"who": "triggerTimes", "attr": key,
                           "set": tt[key], "note": "setTriggerTimesArrive"})
        elif op == 12 and len(row) >= 2:
            # 卡效：[12, CardOtherAttrType, mode, factor_attr?]
            # dealRewardType12Func → cardToOtherAttrUpdate2（见文末卡效系统）
            _card_apply(deep, row[1], row[2] if len(row) > 2 else None,
                        row[3] if len(row) > 3 else None, ctx)
            deltas.append({"who": "卡效", "attr": str(row[1]),
                           "note": "cardToOtherAttrUpdate2"})
        elif op == 60 and len(row) >= 2:
            deltas.append({"who": "time", "wants_time": row[1],
                           "note": "2=过一天；由调用方推时辰"})
        elif op == 84 and len(row) >= 2:
            rec = uim.setdefault("jubenEventRecord", [])
            if isinstance(rec, list):
                rec.append({"id": row[1], "time": _num(uim.get("huihe"))})
                deltas.append({"who": "jubenEventRecord", "attr": str(row[1]),
                               "note": "已记录"})
        elif op == 50 and len(row) >= 2:
            gyr = uim.setdefault("guoYunRecord", {})
            if isinstance(gyr, dict):
                gyr[str(row[1])] = {"end": _num(uim.get("huihe"))}
                deltas.append({"who": "guoYunRecord", "attr": str(row[1]),
                               "note": "end"})
        elif op == 33 and len(row) >= 2:
            deltas.append({"who": "card", "wants_trigger_card": row[1],
                           "note": "递归触发；由 trigger_card_group 调用方执行"})
        elif op == 22 and len(row) >= 4:
            ming_type, rtype = row[1], row[2]
            n = 0
            for r in dm:
                if not isinstance(r, dict) or r.get("type") != rtype:
                    continue
                if ming_type == 1 and (r.get("mingren") or [""])[0] != "":
                    continue
                if ming_type == 2 and (r.get("mingren") or [""])[0] != "名人":
                    continue
                _role_pairs(r, r.get("name") or r.get("id"), row[3:])
                n += 1
            if not n:
                unsupported.append([op, "无匹配类型角色"])
        elif op == 160 and len(row) >= 3:
            jts = (deep.get("JunTuanManager") or {}).get("junTuanList") or []
            for jt in jts:
                if isinstance(jt, dict):
                    _role_pairs(jt, jt.get("name") or "军团", row[1:])
            if not jts:
                unsupported.append([op, "无军团"])
        elif op in (4, 5) and len(row) >= 2:
            box = "ZhenBaoManager" if op == 4 else "ItemManager"
            mgr = deep.setdefault(box, {})
            lst = mgr.setdefault("dataMap" if op == 4 else "danYao", [])
            if isinstance(lst, list):
                ids = [x for x in row[1:] if _num(x, -1) != -1]
                for x in ids:
                    lst.append({"id": x})
                deltas.append({"who": box, "attr": "入库",
                               "ids": ids,
                               "note": "-1 随机条目按表外随机源处理" if len(ids) != len(row) - 1
                               else "入库"})
        elif op == 16 and len(row) >= 2:
            it = deep.setdefault("ItemManager", {})
            yc = it.setdefault("yaoCai", {})
            if isinstance(yc, dict):
                key = str(row[1])
                yc[key] = _num(yc.get(key)) + 1
                deltas.append({"who": "yaoCai", "attr": key, "to": yc[key]})
        elif op == 10 and len(row) >= 3:
            # 改城归属：[10, cityId, countryId, keep?] → cityMap.guishu
            c = _city_row(deep, row[1])
            if c is None:
                unsupported.append([op, row[1], "城不存在"])
            else:
                old = c.get("guishu")
                c["guishu"] = row[2]
                deltas.append({"who": c.get("name") or row[1], "attr": "guishu",
                               "from": old, "to": row[2]})
        elif op == 2 and len(row) >= 3:
            # 全城市属性加：[2, attr, d, attr, d…]
            for i in range(1, len(row) - 1, 2):
                attr, d = row[i], _num(row[i + 1], None)
                if not isinstance(attr, str) or d is None:
                    continue
                for c in (deep.get("cityMap") or []):
                    if isinstance(c, dict):
                        cur = _num(c.get(attr))
                        c[attr] = cur + d
                deltas.append({"who": "全城市", "attr": attr, "delta": d})
        elif op == 19 and len(row) >= 4:
            # 指定国全城市属性：[19, countryId, attr, val, is_abs?]
            cid, attr, v = _num(row[1], -1), row[2], _num(row[3], None)
            if not isinstance(attr, str) or v is None:
                unsupported.append([op, "形状异常"])
                continue
            is_abs = len(row) > 4 and bool(row[4])
            n = 0
            for c in (deep.get("cityMap") or []):
                if isinstance(c, dict) and _num(c.get("guishu"), -2) == cid:
                    c[attr] = v if is_abs else _num(c.get(attr)) + v
                    n += 1
            deltas.append({"who": f"国{cid}城市×{n}", "attr": attr,
                           "set" if is_abs else "delta": v})
        elif op == 15 and len(row) >= 4:
            # 势力数据更新：[15, countryId, attr, val, is_abs?]
            ctry = _country_row(deep, row[1])
            if ctry is None:
                unsupported.append([op, row[1], "势力不存在"])
            else:
                attr, v = row[2], _num(row[3], None)
                if isinstance(attr, str) and v is not None:
                    is_abs = len(row) > 4 and bool(row[4])
                    cur = _num(ctry.get(attr))
                    ctry[attr] = v if is_abs else cur + v
                    deltas.append({"who": ctry.get("name") or row[1], "attr": attr,
                                   "from": cur, "to": ctry[attr]})
        elif op == 11 and len(row) >= 2:
            # 删角色：[11, roleId, type?] → dataMap 移除
            dm = (deep.get("roleManagr") or {}).get("dataMap") or []
            hit = None
            for r in list(dm):
                if isinstance(r, dict) and r.get("id") == row[1]:
                    hit = r
                    dm.remove(r)
                    break
            if hit is None:
                unsupported.append([op, row[1], "角色不存在"])
            else:
                deltas.append({"who": hit.get("name") or row[1], "attr": "删除",
                               "note": "deleteRolesFromDataMap"})
        elif op == 21 and len(row) >= 2:
            # showUI：离线无 UI → 记录请求
            deltas.append({"who": "ui", "wants_ui": row[1],
                           "params": row[2:] if len(row) > 2 else []})
        elif op == 38 and len(row) >= 3:
            # 随机 buff：[38, source, buffId…] → commonBuffs
            cb = deep.setdefault("commonBuffs", {})
            lst = cb.setdefault(str(row[1]), [])
            pick = row[2 + (_rng_static.randrange(len(row) - 2))]
            if isinstance(lst, list):
                lst.append(pick)
            deltas.append({"who": "commonBuffs", "attr": str(row[1]),
                           "to": pick})
        elif op == 58 and len(row) >= 2:
            # 清 buff：[58, source, buffId…]；无 id → 清该源全部
            cb = deep.setdefault("commonBuffs", {})
            key = str(row[1])
            if len(row) <= 2:
                cb[key] = []
                deltas.append({"who": "commonBuffs", "attr": key, "note": "清空"})
            else:
                lst = cb.get(key) or []
                cb[key] = [b for b in lst if b not in row[2:]]
                deltas.append({"who": "commonBuffs", "attr": key,
                               "note": f"移除{row[2:]}"})
        elif op == 17 and len(row) >= 3:
            # 外交关系：[17, countryId, type, value?] → waiJiaoGuanXi 记录
            wj = deep.setdefault("waiJiaoGuanXi", [])
            if isinstance(wj, list):
                rec = {"a": 1, "b": row[1], "type": row[2],
                       "value": row[3] if len(row) > 3 else None,
                       "huihe": _num(uim.get("huihe"))}
                wj.append(rec)
                deltas.append({"who": "waiJiaoGuanXi", "attr": str(row[1]),
                               "note": json.dumps(rec, ensure_ascii=False)})
        elif op in (6, 9) and len(row) >= 2:
            # 原 CardEventRewardFunc.dealRewardType6/9Func：
            # rate 门 → mid 为 void/-1 时从考试名臣/秀女池随机 → truthy 才造人。
            rate = _num(row[1], 0)
            roll = _rng_static.randrange(100)
            if roll >= rate:
                deltas.append({"who": "抽奖", "attr": "未中",
                               "note": f"roll{roll}>=rate{rate}"})
                continue
            mid = row[2] if len(row) > 2 else None
            if mid in (None, -1):
                mid = _exam_pool_pick(deep, 0 if op == 6 else 0,
                                      kind='chen' if op == 6 else 'fei')
            if not mid:                 # 原口径：显式 0/池空均不造人
                deltas.append({"who": "抽奖", "attr": "无名额",
                               "note": "mingren_id 为 0 或可用名人池为空"})
                continue
            rtype = row[3] if len(row) > 3 and row[3] not in (None, -1) \
                else (1 if op == 6 else 2)
            role = _create_role(deep, rtype, culture=5, mingren_id=mid)
            _ctx_state.setdefault('mingRen', role)
            deltas.append({"who": role.get("name"), "attr": "入朝"
                           if op == 6 else "入宫", "to": role.get("id"),
                           "note": "rolegen 全链（真名人数据/七init/亲属奴婢钩子）"})
        elif op == 23 and len(row) >= 2:
            # createUserSuiCong(sex, mingrenId); attribute stride is four.
            role = _creator(deep, _ctx_state).follower(
                sex=row[1], mingren_id=row[2] if len(row) > 2 else None)
            from card_effects import object_attr_add
            object_attr_add(deep, role, row[3:])
            _ctx_state.setdefault('rewardRoleNews', []).append(role)
            deltas.append({'who': role.get('name'), 'attr': '随从新增', 'to': role.get('id')})
        elif op == 29 and len(row) >= 3:
            # 任命知府/总兵（最小实装）：[29, cityId, roleId]
            c = _city_row(deep, row[1])
            role = _role_of(row[2])
            if c is None or role is None:
                unsupported.append([op, "城或角色缺失"])
            else:
                field = "zhifu" if _num(c.get("guishu")) == 1 else "zongbing"
                old = c.get(field)
                c[field] = role.get("id")
                deltas.append({"who": c.get("name") or row[1], "attr": field,
                               "from": old, "to": role.get("id")})
        elif op == 34 and len(row) >= 4:
            # 调任官职（最小实装）：[34, roleId, type, guanzhiId, idx?]
            role = _role_of(row[1])
            if role is None:
                unsupported.append([op, row[1], "角色不存在"])
            else:
                old = role.get("guanzhi")
                role["guanzhi"] = row[3]
                if len(row) > 4:
                    role["guanzhi_idx"] = row[4]
                deltas.append({"who": role.get("name") or row[1],
                               "attr": "guanzhi", "from": old, "to": row[3]})
        elif op == 75 and len(row) >= 4:
            # _shiLiDataUpdate：[75, countryId, attr, val, is_abs?]（同 op15 形状）
            ctry = _country_row(deep, row[1])
            if ctry is None:
                unsupported.append([op, row[1], "势力不存在"])
            else:
                attr, v = row[2], _num(row[3], None)
                if isinstance(attr, str) and v is not None:
                    is_abs = len(row) > 4 and bool(row[4])
                    cur = _num(ctry.get(attr))
                    ctry[attr] = v if is_abs else cur + v
                    deltas.append({"who": ctry.get("name") or row[1], "attr": attr,
                                   "from": cur, "to": ctry[attr]})
        elif op == 26 and len(row) >= 5:
            # 按类型角色批量加（带 is_abs 三元组）：[26, type, k, v, abs, …]
            n = 0
            for r in dm:
                if not isinstance(r, dict) or _num(r.get("type"), -1) != _num(row[1], -2):
                    continue
                for i in range(2, len(row) - 2, 3):
                    k, v, ab = row[i], _num(row[i + 1], None), row[i + 2]
                    if not isinstance(k, str) or v is None:
                        continue
                    cur = _num(r.get(k))
                    r[k] = v if ab == 1 else cur + v
                n += 1
            deltas.append({"who": f"type{row[1]}×{n}", "attr": "批量更新"})
        elif op == 25 and len(row) >= 3:
            # 迁都：[25, countryId, cityId]（城须属该国 → capital=cityId）
            c, ctry = _city_row(deep, row[2]), _country_row(deep, row[1])
            if c is None or ctry is None:
                unsupported.append([op, "城或国缺失"])
            elif _num(c.get("guishu"), -1) != _num(row[1], -2):
                unsupported.append([op, "城不属该国"])
            else:
                old = ctry.get("capital")
                ctry["capital"] = c.get("id")
                deltas.append({"who": ctry.get("name") or row[1], "attr": "capital",
                               "from": old, "to": c.get("id")})
        elif op == 103 and len(row) >= 4:
            # 选角色入上下文：[103, 条件链…] → dataMap 随机一合格者
            cand = [r for r in dm if isinstance(r, dict)
                    and _attr_cmp_chain(r, row[1:])]
            if not cand:
                unsupported.append([op, "无合格角色"])
            else:
                pick = cand[_rng_static.randrange(len(cand))]
                _ctx_state["role"] = pick
                deltas.append({"who": pick.get("name") or pick.get("id"),
                               "attr": "选入上下文", "note": "后续 -1 奖励指向此人"})
        elif op == 20 and len(row) >= 4:
            # 坐老/身故数据：[20, roleId, type, state, affterDie, stayTime, ztype, chufaId]
            role = _role_of(row[1])
            if role is None:
                unsupported.append([op, row[1], "角色不存在"])
            else:
                role["state"] = row[3] if len(row) > 3 else role.get("state")
                zl = role.setdefault("zuolao_data", {})
                for k, v in zip(("affterDie", "stayTime", "type", "chufaId"), row[4:8]):
                    zl[k] = v
                deltas.append({"who": role.get("name") or row[1], "attr": "zuolao",
                               "note": json.dumps(zl, ensure_ascii=False)})
        elif op == 24 and len(row) >= 4:
            # 城属性（含百分比）：[24, cityId, attr, val, pct?, is_abs?]
            c = _city_row(deep, row[1])
            if c is None:
                unsupported.append([op, row[1], "城不存在"])
            else:
                attr, v = row[2], _num(row[3], None)
                if isinstance(attr, str) and v is not None:
                    cur = _num(c.get(attr))
                    if len(row) > 4 and row[4]:      # 百分比口径
                        v = cur * v / 100
                    is_abs = len(row) > 5 and row[5] == 1
                    c[attr] = v if is_abs else cur + v
                    deltas.append({"who": c.get("name") or row[1], "attr": attr,
                                   "from": cur, "to": c[attr]})
        elif op == 39 and len(row) >= 3:
            # 开关赋值（translateVarFormat 后同 op13 无语义差）
            kg = ce.setdefault("triggerKaiGuan", {})
            kg[str(row[1])] = row[2]
            deltas.append({"who": "triggerKaiGuan", "attr": str(row[1]),
                           "set": row[2]})
        elif op == 41:
            # 随机撤一名近臣：jinChen==1 中随机一个归 0
            cand = [r for r in dm if isinstance(r, dict)
                    and _num(r.get("jinChen")) == 1]
            if not cand:
                unsupported.append([op, "无近臣"])
            else:
                pick = cand[_rng_static.randrange(len(cand))]
                pick["jinChen"] = 0
                deltas.append({"who": pick.get("name"), "attr": "jinChen", "to": 0})
        elif op == 49 and len(row) >= 2:
            # 国运开始记录：[49, id]
            gyr = uim.setdefault("guoYunRecord", {})
            if isinstance(gyr, dict):
                gyr[str(row[1])] = {"start": _num(uim.get("huihe")),
                                    "nianhao": uim.get("nianhao")}
                deltas.append({"who": "guoYunRecord", "attr": str(row[1]),
                               "note": "start"})
        elif op == 59:
            # 月度国运事件：guoYunSave=1 并从 monthGuoYunSave 取一件
            uim["guoYunSave"] = 1
            mgs = uim.get("monthGuoYunSave")
            if isinstance(mgs, list) and mgs:
                pick = mgs.pop(_rng_static.randrange(len(mgs)))
                uim.setdefault("guoYunMonthEvent", []).append(pick)
                deltas.append({"who": "guoYunMonthEvent", "to": pick})
            else:
                deltas.append({"who": "guoYunSave", "set": 1})
        elif op == 73:
            # 删上下文角色（deleteRoleFromMap + 名臣销号）
            role = _ctx_state["role"]
            if role is None or not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            else:
                if role in dm:
                    dm.remove(role)
                mr = role.get("mingren") or []
                deltas.append({"who": role.get("name"), "attr": "删除",
                               "note": f"mingren={mr[0] if mr else ''}"})
        elif op == 76 and len(row) >= 4:
            # 同 op19（getAllCityAdd 带国参数）
            cid, attr, v = _num(row[1], -1), row[2], _num(row[3], None)
            if not isinstance(attr, str) or v is None:
                unsupported.append([op, "形状异常"])
                continue
            is_abs = len(row) > 4 and bool(row[4])
            n = 0
            for c in (deep.get("cityMap") or []):
                if isinstance(c, dict) and _num(c.get("guishu"), -2) == cid:
                    c[attr] = v if is_abs else _num(c.get(attr)) + v
                    n += 1
            deltas.append({"who": f"国{cid}城市×{n}", "attr": attr,
                           "set" if is_abs else "delta": v})
        elif op == 77 and len(row) >= 3:
            # 工建材料：[77, matId, n, …]
            gj = deep.setdefault("gongJianCaiLiao", {})
            for i in range(1, len(row) - 1, 2):
                k = str(row[i])
                gj[k] = _num(gj.get(k)) + _num(row[i + 1])
                deltas.append({"who": "gongJianCaiLiao", "attr": k, "to": gj[k]})
        elif op == 88 and len(row) >= 3:
            # 字符串参数链：[88, "条件#链", "属性#链", …]
            for i in range(1, len(row) - 1, 2):
                cond = _split_params(row[i])
                adds = _split_params(row[i + 1])
                for r in dm:
                    if isinstance(r, dict) and _attr_cmp_chain(r, cond):
                        for j in range(0, len(adds) - 1, 2):
                            k = adds[j]
                            r[k] = _num(r.get(k)) + _num(adds[j + 1])
            deltas.append({"who": "字符串链", "attr": "批量更新"})
        elif op == 101 and len(row) >= 5:
            # 区间随机加：[101, attr, min, max, pct?, abs?, …] 五元组
            for i in range(1, len(row) - 4, 5):
                attr = row[i]
                if not isinstance(attr, str):
                    continue
                lo, hi = _num(row[i + 1]), _num(row[i + 2])
                v = lo + _rng_static.randrange(max(1, hi - lo + 1))
                cur = _num(uim.get(attr))
                if row[i + 3] == 1:
                    v = cur * v / 100
                uim[attr] = v if row[i + 4] == 1 else cur + v
                deltas.append({"who": "userInfo", "attr": attr, "from": cur,
                               "to": uim[attr]})
        elif op in (104, 105):
            # 上下文角色转随从/美人 + state=NORMAL
            role = _ctx_state["role"]
            if not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            else:
                role["state"] = 0
                if op == 105:
                    role["type"] = 10          # ROLE_TYPE.MeiRen
                deltas.append({"who": role.get("name"), "attr": "type/state",
                               "note": "SuiCong" if op == 104 else "MeiRen"})
        elif op == 115 and len(row) >= 3:
            # 角色属性镜像 userInfo：[115, roleAttr, uimAttr, …]
            role = _ctx_state["role"]
            if not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            else:
                for i in range(1, len(row) - 1, 2):
                    if isinstance(row[i], str) and isinstance(row[i + 1], str):
                        role[row[i]] = uim.get(row[i + 1])
                        deltas.append({"who": role.get("name"), "attr": row[i],
                                       "set": role[row[i]]})
        elif op == 117 and len(row) >= 4:
            # 角色属性三元组（带 is_abs）：[117, roleId, type?, k, v, abs, …]
            role = _role_of(row[1])
            if role is None:
                unsupported.append([op, row[1], "上下文无该角色"])
            else:
                body = row[2:] if row[1] == -1 else row[3:]
                for i in range(0, len(body) - 2, 3):
                    k, v, ab = body[i], _num(body[i + 1], None), body[i + 2]
                    if not isinstance(k, str) or v is None:
                        continue
                    cur = _num(role.get(k))
                    role[k] = v if ab == 1 else cur + v
                    deltas.append({"who": role.get("name") or row[1], "attr": k,
                                   "from": cur, "to": role[k]})
        elif op == 118 and len(row) >= 2:
            # 建宫殿（最小实装）：palaceData 新增 + 四元组属性
            pd = deep.setdefault("palaceData", [])
            if isinstance(pd, list):
                nid = max([_num(p.get("id")) for p in pd
                           if isinstance(p, dict)] + [-1]) + 1
                pal = {"id": nid}
                for i in range(1, len(row) - 1, 2):
                    if isinstance(row[i], str):
                        pal[row[i]] = row[i + 1]
                pd.append(pal)
                deltas.append({"who": "palaceData", "attr": "新宫殿", "to": nid})
        elif op == 32:
            # 原 R32：ArrayRandom(directNonChongData[Asia]) truthy 才造妃。
            sec = _EXAM_CACHE.get('full') or json.loads(
                Path('replica_data/role_creation.json').read_text(encoding='utf-8'))
            nc = (deep.get('roleCreation', {}).get('mingfei', {})
                  .get('nanChong_keyongMap')
                  or deep.get('roleCreation', {}).get('mingfei', {})
                  .get('nanchongData')
                  or (sec.get('mingfei', {}).get('own', {})
                      .get('nanChong_keyongMap')))
            pool = []
            if isinstance(nc, list) and len(nc) > 5 and isinstance(nc[5], list):
                pool = [int(x) for x in nc[5] if isinstance(x, (int, float))]
            mid = pool[_rng_static.randrange(len(pool))] if pool else 0
            if mid:
                role = _create_role(deep, 2, culture=5, mingren_id=mid)
                _ctx_state.setdefault('rewardRoleNews', []).append(role)
                deltas.append({"who": role.get("name"), "attr": "入宫",
                               "to": role.get("id")})
            else:
                deltas.append({"who": "秀女", "attr": "无名额",
                               "note": "directNonChongData[Asia] 为空"})
        elif op == 18 and len(row) >= 2:
            mid = row[2] if len(row) > 2 else None
            culture = row[3] if len(row) > 3 and _num(row[3]) > 0 else None
            role = _create_role(deep, row[1], mingren_id=mid, culture=culture)
            from card_effects import object_attr_add
            object_attr_add(deep, role, row[4:])
            _ctx_state.setdefault('rewardRoleNews', []).append(role)
            deltas.append({'who': role.get('name'), 'attr': '新增', 'to': role.get('id')})
        elif op == 40:
            # 有孕属性（最小实装）
            role = _ctx_state["role"]
            if not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            else:
                role["huaiyun"] = 1
                deltas.append({"who": role.get("name"), "attr": "huaiyun", "to": 1})
        elif op == 46:
            # 原 R46：sex=rand(0,2)→HuangZiCreater.create(sex,false)→
            # age=rand(10,14) exclusive→createNewRole→updateRoleType(YANG_ZI=90/YANG_NV=150)。
            sex = _rng_static.randrange(2)          # minAndMaxRandom(0,2) → 0/1
            role = _create_role(deep, 3 if sex == 0 else 7)
            born_age = role.get("age")
            role["age"] = 10 + _rng_static.randrange(4)    # minAndMaxRandom(10,14)
            role["type"] = 90 if sex == 0 else 150
            deltas.append({"who": role.get("name"), "attr": "养子/养女",
                           "to": role.get("id"), "note": f"born {born_age}→adopt {role['age']}"})
        elif op == 116 and len(row) >= 2:
            import street_story
            mid = _num(row[1], -1)
            if street_story.adjust(deep, {mid: 1}):
                deltas.append({"who": "materialBag", "attr": str(mid),
                               "to": street_story.balance(deep, mid)})
        elif op in (102, 113) and len(row) >= 2:
            # 按参数随机珍宝入库：cd_zhenbao 过滤后随机
            zb_rows = _table("cd_zhenbao__zhenbao")
            if not zb_rows:
                zb_rows = _table("cd_zhenBao__zhenbao")
            cond = [_num(x, x) for x in row[2:]]
            cand = [r for r in zb_rows.values()
                    if not cond or _attr_cmp_chain(r, cond)]
            if not cand:
                cand = list(zb_rows.values())
            n_times = _num(row[1], 1) if op == 113 else 1
            it = deep.setdefault("ItemManager", {})
            bag = it.setdefault("zhenBaoBag", [])
            for _ in range(min(n_times, len(cand) or 1)):
                if cand and isinstance(bag, list):
                    pick = cand[_rng_static.randrange(len(cand))]
                    bag.append({"id": pick.get("id")})
                    deltas.append({"who": "zhenBaoBag", "attr": "入库",
                                   "to": pick.get("id")})
        elif op == 47 and len(row) >= 3:
            # 移城：[47, fromCountry, 0(全), toCountry]
            src, dst = _num(row[1], -1), _num(row[3 - 1], -1) \
                if len(row) > 2 else -1
            n = 0
            for c in (deep.get("cityMap") or []):
                if isinstance(c, dict) and _num(c.get("guishu"), -2) == src:
                    c["guishu"] = dst
                    n += 1
            deltas.append({"who": f"移城×{n}", "attr": "guishu",
                           "from": src, "to": dst})
        elif op == 145:
            # 入朝为官（ruChaoFunc 最小实装）：上下文角色/路人转大臣
            role = _ctx_state["role"]
            if not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            else:
                old = role.get("type")
                role["type"] = 1
                role.setdefault("guanzhi_name", "赋闲")
                deltas.append({"who": role.get("name"), "attr": "type",
                               "from": old, "to": 1, "note": "入朝"})
        elif op in (70, 87, 107, 112, 31, 67, 66, 71):
            # UI/场景/对白函数类：离线记录请求
            tag = {70: "GuoYunFinalEventUI", 87: "SuoYaoCardUI",
                   107: f"hideUI:{row[1] if len(row) > 1 else ''}",
                   112: "SettingNianHaoUI", 31: "XuanXiuFeiZiTable",
                   67: "resetSceneSkin", 66: f"DialogueFunc:{row[1]}",
                   71: f"runScene:{row[1]}"}.get(op, str(op))
            deltas.append({"who": "ui", "wants_ui": tag})
        elif op == 82:
            wants_dialogue = True
        # ── 第二批 reward 长尾（2026-11-16 源码全量提取后实装）──────────────────
        elif op == 28 and len(row) >= 3:
            # [28, 国A, 国B]：A 的全部领地转给 B（逐城换知府/总兵 + guishu）
            a, b = _country_row(deep, row[1]), _country_row(deep, row[2])
            if a is None or b is None:
                unsupported.append([op, "国缺失"])
            else:
                n = 0
                for c in _country_cities(deep, row[1]):
                    _city_change_owner(deep, c, b)
                    n += 1
                deltas.append({"who": f"{a.get('name')}→{b.get('name')}", "attr": "guishu",
                               "note": f"{n} 城易主"})
        elif op == 30 and len(row) >= 4:
            # [30, 带兵?, 兵力?, 训练?, 名号?]：造将领 + 建军团 + 设训练
            role = _create_role(deep, 1)
            jt = deep.setdefault("userjunTuan", [])
            if isinstance(jt, list):
                jt.append({"id": len(jt) + 1, "leaderId": role.get("id"),
                           "bingzhong": _num(row[1]), "bingli": _num(row[2]),
                           "xunlian": _num(row[3]), "state": 0})
                deltas.append({"who": role.get("name"), "attr": "新建军团",
                               "to": _num(row[3])})
        elif op == 35 and len(row) >= 2:
            # [35, 属性, 值…]：ctx.mingRen 加属性
            mr = _ctx_state.get("mingRen")
            if not isinstance(mr, dict):
                unsupported.append([op, "无上下文名人"])
            else:
                _obj_attr_add(mr, row[1:])
                deltas.append({"who": mr.get("name"), "attr": "名人属性", "note": "op35"})
        elif op == 36 and len(row) >= 2:
            # [36, 事件id]：ctx.args 逐条结算 eventResult；非 1 状态转 CHENG_FAN
            args = _ctx_state.get("args")
            rows_args = args if isinstance(args, list) else []
            for item in rows_args:
                if not isinstance(item, dict):
                    continue
                role = _role_typed(deep, item.get("roleId"))
                if role is None:
                    continue
                item["flag"] = 1
                role["state"] = 4                      # ROLE_STATE.CHENG_FAN
                deltas.append({"who": role.get("name"), "attr": "state",
                               "to": "CHENG_FAN", "note": f"事件{item.get('eventId')}"})
        elif op == 42 and len(row) >= 3:
            # [42, 国A, 国B, 跳过数?, 距离?]：A 城转 B（排除首都）
            a, b = _country_row(deep, row[1]), _country_row(deep, row[2])
            if a is None or b is None:
                unsupported.append([op, "国缺失"])
            else:
                cities = [c for c in _country_cities(deep, row[1], exclude_capital=True)
                          if _num(c.get("id"), -1) != _num(a.get("capital"), -2)]
                skip = _num(row[3], 0) if len(row) > 3 else 0
                if skip:
                    cities = cities[skip:]
                for c in cities:
                    _city_change_owner(deep, c, b)
                deltas.append({"who": f"{a.get('name')}→{b.get('name')}", "attr": "guishu",
                               "note": f"{len(cities)} 城易主(排除首都)"})
        elif op == 43 and len(row) >= 2:
            # [43]：按 ctx.country 文化抽名妃造人
            ctry = _ctx_state.get("country") or {}
            role = _create_role(deep, 2)
            deltas.append({"who": role.get("name"), "attr": "造名妃",
                           "note": f"文化={ctry.get('_wenhua')}"})
        elif op == 45 and len(row) >= 2:
            # [45, 属性, 值…]：ctx.country 加属性
            ctry = _ctx_state.get("country")
            if not isinstance(ctry, dict):
                unsupported.append([op, "无上下文国家"])
            else:
                _obj_attr_add(ctry, row[1:])
                deltas.append({"who": ctry.get("name"), "attr": "国家属性", "note": "op45"})
        elif op == 48 and len(row) >= 3:
            # [48, 国家模板id, 割地数, 分派数?, 名臣id…]：clone 建国 + 割地 + 分派名臣
            _tc = _table("cd_cardevent__country") or {}
            tpl = _tc.get(row[1]) or _tc.get(str(row[1]))
            if not tpl:
                unsupported.append([op, "国家模板缺失"])
            else:
                new_id = max([_num(c.get("idTrue"), 0) for c in (deep.get("shiLiMap") or [])] + [0]) + 1
                row_new = dict(tpl)
                row_new["idTrue"] = new_id
                row_new["id"] = new_id
                deep.setdefault("shiLiMap", []).append(row_new)
                mine = _country_cities(deep, 1, exclude_capital=True)
                take = mine[:_num(row[3], 1)] if len(row) > 3 else mine[:1]
                for c in take:
                    _city_change_owner(deep, c, row_new)
                deltas.append({"who": row_new.get("name"), "attr": "新建国家",
                               "to": new_id, "note": f"割{take.__len__()}城"})
        elif op == 63 and len(row) >= 2:
            # [63, 性别, 类型?, …]：造奴婢（card_1414 门 → 离线按 0 值仍造人）
            role = _create_role(deep, 2 if _num(row[1], 0) else 1)
            role["type_sui"] = "nuli"
            deltas.append({"who": role.get("name"), "attr": "造奴婢", "to": role.get("id")})
        elif op == 65 and len(row) >= 3:
            # [65, ?, 城数?]：args.result != 1 → 失城
            if _num((_ctx_state.get("args") or {}).get("result"), 1) != 1:
                mine = _country_cities(deep, 1, exclude_capital=True)
                n = min(_num(row[2], 1) if len(row) > 2 else 1, len(mine))
                for c in mine[:n]:
                    c["guishu"] = 0
                    deltas.append({"who": c.get("name"), "attr": "guishu",
                                   "from": 1, "to": 0})
        elif op == 72:
            # 皇帝驾崩
            uim["emperorDead"] = 1
            deltas.append({"who": "userInfo", "attr": "emperorDead", "to": 1,
                           "note": "emperorDie()"})
        elif op in (78, 79) and len(row) >= 2:
            # 78：抽名人造人（入 ctx.mingRen/role）；79：按上下文名人的 mingren 再造一人
            if op == 78:
                role = _create_role(deep, _num(row[1], 1))
                src = role
            else:
                mr = _ctx_state.get("mingRen")
                if not isinstance(mr, dict):
                    unsupported.append([op, "无上下文名人"])
                    continue
                role = _create_role(deep, _num(mr.get("type"), 1),
                                    mingren_id=(mr.get("mingren") or [None, {}])[1].get("id")
                                    if isinstance(mr.get("mingren"), list) else None)
                src = mr
            _ctx_state["mingRen"] = src
            _ctx_state["role"] = src
            deltas.append({"who": src.get("name"), "attr": "名人造人",
                           "to": src.get("id")})
        elif op == 80:
            # 随机删一半珍宝
            rows_zb = _zhenbao_rows(deep)
            half = len(rows_zb) // 2
            for zb in rows_zb[:half]:
                bag = ((deep.get("ItemManager") or {}).get("zhenBaoBag"))
                if isinstance(bag, list) and zb in bag:
                    bag.remove(zb)
                deltas.append({"who": "zhenBaoBag", "attr": "删除", "to": zb.get("id")})
        elif op == 83 and len(row) >= 3:
            # [83, 百分比, 国家id…]：随机收复对应比例的城市
            pool = []
            for cid in row[2:]:
                pool.extend(_country_cities(deep, cid))
            take = max(0, -(-len(pool) * _num(row[1], 0) // 100))
            for c in pool[:take]:
                c["guishu"] = 1
                deltas.append({"who": c.get("name"), "attr": "guishu", "to": 1})
        elif op == 85:
            # 董卓剧本任务记录（离线记 jubenTaskRecord）
            role = _ctx_state.get("role") or {}
            rec = uim.setdefault("jubenTaskRecord", {})
            key = str(role.get("mingrenId") or role.get("id") or "dongzhuo")
            rec[key] = {"name": role.get("name")}
            deltas.append({"who": key, "attr": "jubenTaskRecord", "to": "记录"})
        elif op == 90 and len(row) >= 2:
            # daJiData 属性加（运行时全局，存档无 → 记录待落）
            deltas.append({"who": "daJiData", "attr": "op90", "note": "运行时全局，离线无真值"})
        elif op == 100 and len(row) >= 4:
            # [100, hzaoyu阈值, 失城下限, 失城上限]
            mine = _country_cities(deep, 1, exclude_capital=True)
            rebels = [r for r in _roles(deep)
                      if _num(r.get("type"), -1) == 3
                      and _num(r.get("hzaoyu"), 0) == _num(row[1], 0)]
            names = []
            for r in rebels:
                names.append(r.get("name"))
                if r in _roles(deep):
                    ((deep.get("roleManagr") or {}).get("dataMap") or []).remove(r)
                if mine:
                    c = mine.pop(0)
                    c["guishu"] = 0
                    c["zhifu"] = r.get("id")
                    deltas.append({"who": c.get("name"), "attr": "guishu",
                                   "from": 1, "to": 0, "note": "造反夺城"})
            _ctx_state["content"] = "、".join([n for n in names if n])
        elif op == 108:
            # 取一处异域城市入上下文
            pool = [c for c in (deep.get("cityMap") or [])
                    if isinstance(c, dict) and _num(c.get("guishu"), -1) != 1]
            if pool:
                pick = pool[_rng_static.randrange(len(pool))]
                _ctx_state["city"] = pick
                deltas.append({"who": pick.get("name"), "attr": "入上下文城市",
                               "to": pick.get("id")})
        elif op == 110 and len(row) >= 4:
            # [110, 国id, 国A, 国B…]：瓜分该国城市
            cities = _country_cities(deep, row[1])
            owners = [x for x in row[3:] if _country_cities(deep, x)]
            if not owners:
                unsupported.append([op, "无接收国"])
            else:
                per = len(cities) // (len(owners) + 1)
                for i, c in enumerate(cities):
                    tgt = owners[(i // max(1, per)) % len(owners)] if per else owners[0]
                    _city_change_owner(deep, c, _country_row(deep, tgt) or {"id": tgt})
                uim["xianyang_huihe"] = _num(uim.get("huihe"), 0) + 36
                deltas.append({"who": f"国{row[1]}", "attr": "瓜分",
                               "note": f"{len(cities)} 城 → {owners}"})
        elif op == 114 and len(row) >= 2:
            # [114, 国id]：同文化国家称臣
            base = _country_row(deep, row[1]) or {}
            ours = _country_row(deep, 1) or {}
            n = 0
            for c in (deep.get("shiLiMap") or []):
                if not isinstance(c, dict):
                    continue
                if c.get("_wenhua") == ours.get("_wenhua") and _num(c.get("idTrue"), -1) != 1:
                    _waijiao_set(deep, c, 9999, 2)
                    c["_diyi"] = 0
                    n += 1
            deltas.append({"who": base.get("name"), "attr": "称臣", "note": f"{n} 国"})
        elif op == 124 and len(row) >= 2:
            # [124, 成就id]：achieveIds 追加（LocalStorage → 存档字段）
            cur = str(deep.get("achieveIds") or "")
            cur = (cur + "," if cur else "") + str(row[1])
            deep["achieveIds"] = cur
            deltas.append({"who": "achieveIds", "attr": "append", "to": row[1]})
        elif op == 125 and len(row) >= 4:
            # [125, 国A, 国B, 百分比]：A 非首都城的百分比转 B
            a = _country_row(deep, row[1]) or {}
            b = _country_row(deep, row[2]) or {}
            cities = [c for c in _country_cities(deep, row[1])
                      if _num(c.get("id"), -1) != _num(a.get("capital"), -2)]
            n = int(len(cities) * _num(row[3], 0) // 100)
            for c in cities[:n]:
                _city_change_owner(deep, c, b)
            deltas.append({"who": f"{a.get('name')}→{b.get('name')}", "attr": "guishu",
                           "note": f"{n} 城（{row[3]}%）"})
        elif op == 126 and len(row) >= 2:
            # [126, 天灾参数]：失首都 → 迁都到随机领地
            cap = _country_capital(deep, 1)
            c = _city_row(deep, cap)
            if c:
                c["guishu"] = 0
            rest = _country_cities(deep, 1)
            newcap = rest[0].get("id") if rest else None
            ours = _country_row(deep, 1) or {}
            if newcap is not None:
                ours["capital"] = newcap
            uim["capital"] = newcap
            deltas.append({"who": "首都", "attr": "capital", "from": cap, "to": newcap})
        elif op == 127 and len(row) >= 2:
            # [127, 城id]：设该城为首都
            ours = _country_row(deep, 1) or {}
            old = ours.get("capital")
            ours["capital"] = row[1]
            uim["capital"] = row[1]
            deltas.append({"who": "首都", "attr": "capital", "from": old, "to": row[1]})
        elif op == 128 and len(row) >= 2:
            # [128, 条件链…]：合格角色据城失城
            hit = _roles_by_params(deep, [_num(x, x) for x in row[1:]])
            for r in hit:
                c = _city_row(deep, r.get("city"))
                if c:
                    c["guishu"] = 0
                    deltas.append({"who": c.get("name"), "attr": "guishu",
                                   "from": 1, "to": 0, "note": "角色据城失城"})
        elif op == 130 and len(row) >= 1:
            # [130, 每人数?, 条件链…]：王爷分封（每王领若干非首都城）
            per = _num(row[0], 2)
            conds = [_num(x, x) for x in row[1:]] or ["type", 8, 0]
            princes = _roles_by_params(deep, conds)
            pool = _country_cities(deep, 1, exclude_capital=True)
            for p in princes:
                take = pool[:per]
                pool = pool[per:]
                for c in take:
                    c["guishu"] = 0
                    c["zhifu"] = p.get("id")
                    deltas.append({"who": c.get("name"), "attr": "分封",
                                   "to": p.get("name")})
        elif op == 131 and len(row) >= 4:
            # [131, 国id, 下限, 上限]：敌意 1000 扩散到随机若干国
            c = _country_row(deep, row[1])
            if c:
                c["_diyi"] = 1000
            _lo, _hi = _num(row[2], 1), _num(row[3], 1)
            n = _lo + _rng_static.randrange(max(1, _hi - _lo + 1))
            others = [x for x in (deep.get("shiLiMap") or [])
                      if isinstance(x, dict) and _num(x.get("idTrue"), -1) not in (1, _num(row[1], -1))]
            for x in others[:n]:
                x["_diyi"] = 1000
                deltas.append({"who": x.get("name"), "attr": "_diyi", "to": 1000})
        elif op == 132 and len(row) >= 2:
            # [132, 领地数阈值]：阵营内小国称臣
            zy = uim.get("zhenying") or deep.get("zhenying")
            n = 0
            for c in (deep.get("shiLiMap") or []):
                if not isinstance(c, dict) or _num(c.get("idTrue"), -1) == 1:
                    continue
                if zy is not None and c.get("zhenying") not in (None, zy):
                    continue
                if _len_lingdi(deep, c.get("idTrue")) < _num(row[1], 0):
                    _waijiao_set(deep, c, 999999, 2)
                    n += 1
            deltas.append({"who": "称臣", "attr": "阵营小国", "note": f"{n} 国"})
        elif op == 134:
            # [134, 珍宝条件…]：城市知府同姓名人造人 + 随机珍宝
            city = _ctx_state.get("city") or {}
            zhifu = _city_row(deep, city.get("id"))
            xing = ((zhifu or {}).get("zhifu") or {})
            xing_name = xing.get("xing") if isinstance(xing, dict) else None
            role = _create_role(deep, 1)
            if xing_name:
                role["xing"] = xing_name
            _ctx_state["role"] = role
            bag = deep.setdefault("ItemManager", {}).setdefault("zhenBaoBag", [])
            zb_rows = list((_table("cd_zhenbao__zhenbao") or {}).values())
            if zb_rows and isinstance(bag, list):
                pick = zb_rows[_rng_static.randrange(len(zb_rows))]
                bag.append({"id": pick.get("id")})
                deltas.append({"who": "zhenBaoBag", "attr": "入库", "to": pick.get("id")})
        elif op == 135 and len(row) >= 3:
            # [135, 国A, 国B]：互换名号/首都/领地
            a, b = _country_row(deep, row[1]), _country_row(deep, row[2])
            if a is None or b is None:
                unsupported.append([op, "国缺失"])
            else:
                a["name"], b["name"] = b.get("name"), a.get("name")
                a["capital"], b["capital"] = b.get("capital"), a.get("capital")
                for c in _country_cities(deep, row[1]):
                    c["guishu"] = row[2]
                for c in _country_cities(deep, row[2]):
                    c["guishu"] = row[1]
                deltas.append({"who": "两国", "attr": "互换名号首都领地",
                               "note": f"{row[1]}<->{row[2]}"})
        elif op == 136 and len(row) >= 3:
            # [136, 参数1, 参数2]：造蛮族（离线造一条势力行）
            new_id = max([_num(c.get("idTrue"), 0) for c in (deep.get("shiLiMap") or [])] + [0]) + 1
            deep.setdefault("shiLiMap", []).append(
                {"idTrue": new_id, "id": new_id, "name": f"蛮族{row[1]}", "barbarian": 1})
            deltas.append({"who": "蛮族", "attr": "新建", "to": new_id})
        elif op == 137 and len(row) >= 6:
            # [137, 国A, 国B, 属性, 下限, 上限]：A 入 B 的同盟并调敌意
            a, b = _country_row(deep, row[1]), _country_row(deep, row[2])
            if a is None or b is None or _num(b.get("unionId"), -1) == -1:
                unsupported.append([op, "国或同盟缺失"])
            else:
                a["unionId"] = b.get("unionId")
                rel = a.setdefault("relationMap", {})
                if isinstance(rel, dict):
                    for k, v in list(rel.items()):
                        if isinstance(v, dict) and compare(_num(v.get("diyi"), 0),
                                                           _num(row[4], 1), _num(row[5], 0)):
                            v["diyi"] = _num(row[3], 0)
                deltas.append({"who": a.get("name"), "attr": "入盟",
                               "to": b.get("unionId")})
        elif op == 138 and len(row) >= 2:
            deltas.append({"who": "ui", "wants_ui": f"showUI:{row[1]}"})
        elif op == 140 and len(row) >= 5:
            # [140, 国家$, 关系, 国家$, 敌意, …]：批量外交关系
            for i in range(1, len(row) - 3, 4):
                for cid in _split_params(row[i]):
                    c = _country_row(deep, cid)
                    if c is not None:
                        _waijiao_set(deep, c, 999, _num(row[i + 1], 0))
                        deltas.append({"who": c.get("name"), "attr": "关系",
                                       "to": row[i + 1]})
                for cid in _split_params(row[i + 2]):
                    c = _country_row(deep, cid)
                    if c is not None:
                        c["_diyi"] = _num(row[i + 3], 0)
        elif op == 153 and len(row) >= 2:
            # [153, 参数]：大都护府城更新（BeiDiWangManager，离线按地区标记）
            deltas.append({"who": "BeiDiWang", "attr": "dajufashu", "to": row[1],
                           "note": "运行时管理器，离线仅记录"})
        elif op == 166:
            # ctx.city 失城（guishu→0）
            city = _ctx_state.get("city")
            if not isinstance(city, dict):
                unsupported.append([op, "无上下文城市"])
            else:
                old = city.get("guishu")
                city["guishu"] = 0
                deltas.append({"who": city.get("name"), "attr": "guishu",
                               "from": old, "to": 0})
        elif op == 167 and len(row) >= 4:
            # [167, type, name, mingrenId, …]：cdr4.createRoles 三元组批造
            for i in range(1, len(row) - 2, 3):
                r = _create_role(deep, _num(row[i], 1), name=row[i + 1] or None,
                                 mingren_id=row[i + 2] if _num(row[i + 2], -1) != -1 else None)
                deltas.append({"who": r.get("name"), "attr": "造人", "to": r.get("id")})
        elif op == 168 and len(row) >= 2:
            # [168, type, 属性, 值…]：造人后逐对设属性
            role = _create_role(deep, _num(row[1], 1))
            for i in range(2, len(row) - 1, 2):
                if isinstance(row[i], str):
                    role[row[i]] = _num(row[i + 1], 0)
            deltas.append({"who": role.get("name"), "attr": "造人+属性", "to": role.get("id")})
        elif op == 169:
            # 全部在野军团回京
            n = 0
            for j in _jun_tuan_rows(deep):
                if _num(j.get("state"), 0) == 0:
                    j["city"] = None
                    j["backToCapital"] = 1
                    n += 1
            deltas.append({"who": "军团", "attr": "回京", "to": n})
        elif op == 170 and len(row) >= 2:
            deltas.append({"who": "ui", "wants_ui": f"YuJiaQinZheng:{row[1]}"})
        elif op == 176 and len(row) >= 4:
            # [176, 国A, 国B, 国C]：A 城对半分给 B/C
            cities = _country_cities(deep, row[1])
            half = len(cities) // 2
            for c in cities:
                _city_change_owner(deep, c, _country_row(deep, row[2]) or {"id": row[2]})
            for c in cities[:half]:
                _city_change_owner(deep, c, _country_row(deep, row[3]) or {"id": row[3]})
            deltas.append({"who": f"国{row[1]}", "attr": "对半瓜分",
                           "note": f"B={row[2]} C={row[3]}"})
        elif op == 177:
            # 扣 95% 钱；萧氏臣子野心+10；皇子 hzaoyu+20
            money = _num(uim.get("money"), 0)
            uim["money"] = money - int(0.95 * money)
            deltas.append({"who": "userInfo", "attr": "money", "from": money,
                           "to": uim["money"]})
            for r in _roles(deep):
                if _num(r.get("type"), -1) == 1 and str(r.get("xing")) == "萧":
                    r["yexin"] = _num(r.get("yexin"), 0) + 10
                if _num(r.get("type"), -1) == 3:
                    r["hzaoyu"] = _num(r.get("hzaoyu"), 0) + 20
        elif op == 180 and len(row) >= 4:
            # [180, 城市属性, 基数属性, 百分比]：ctx.city 按比例改
            city = _ctx_state.get("city")
            if not isinstance(city, dict):
                unsupported.append([op, "无上下文城市"])
            else:
                base = _num(city.get(row[2]), 0)
                city[row[1]] = int(base * (1 + 0.01 * _num(row[3], 0)))
                deltas.append({"who": city.get("name"), "attr": row[1],
                               "to": city[row[1]]})
        elif op == 181 and len(row) >= 2:
            city = _ctx_state.get("city")
            if not isinstance(city, dict):
                unsupported.append([op, "无上下文城市"])
            else:
                _obj_attr_add(city, row[1:])
                deltas.append({"who": city.get("name"), "attr": "城市属性", "note": "op181"})
        elif op == 182:
            deltas.append({"who": "ui", "wants_ui": "SelectNextHuangDi"})
        elif op == 189 and len(row) >= 2:
            # [189, 官职id…]：逐 id createGuanZhi
            gz = deep.setdefault("guanZhiCreated", [])
            for gid in row[1:]:
                if isinstance(gz, list):
                    gz.append(gid)
                deltas.append({"who": "guanZhi", "attr": "create", "to": gid})
        elif op in (194, 208):
            # 科技/农家/密探 initData（运行时管理器）
            deltas.append({"who": "initData", "attr": str(op),
                           "note": "运行时管理器初始化，离线仅记录"})
        elif op == 220:
            deltas.append({"who": "ui", "wants_ui": "AuctionCity"})
        elif op == 225 and len(row) >= 3:
            # [225, 参数, 参数, 名臣id?]：朱棣靖难
            role = _role_typed(deep, row[3]) if len(row) > 3 else None
            if role is None:
                role = _ctx_state.get("role")
            deltas.append({"who": (role or {}).get("name"), "attr": "startJingNan",
                           "note": "靖难起兵"})
        elif op == 227 and len(row) >= 3:
            # [227, 名人id, 来源, …]：按名人处死
            for i in range(1, len(row) - 1, 2):
                for r in _roles(deep):
                    if (_num(r.get("mingrenId"), -2) == _num(row[i], -1)
                            and _num(r.get("mingren_type"), -2) == _num(row[i + 1], -1)):
                        r["isDead"] = 1
                        r["shouming"] = 0
                        deltas.append({"who": r.get("name"), "attr": "处死",
                                       "to": r.get("id")})
                        break
        elif op == 229 and len(row) >= 2:
            datas = _ctx_state.get("datas")
            if not isinstance(datas, list):
                unsupported.append([op, "无上下文数据组"])
            else:
                for d in datas:
                    if isinstance(d, dict):
                        _obj_attr_add(d, row[1:])
                deltas.append({"who": "datas", "attr": "批量加属性", "to": len(datas)})
        elif op == 230 and len(row) >= 2:
            _obj_attr_add(uim, row[1:])
            deltas.append({"who": "userInfo", "attr": "op230 链", "note": "G_User"})
        elif op == 231 and len(row) >= 3:
            # [231, 条件#, 属性#, 条件#, 属性#…]：筛选角色批量加
            for i in range(1, len(row) - 1, 2):
                cond = _split_params(row[i])
                adds = _split_params(row[i + 1])
                for r in _roles_by_params(deep, cond):
                    _obj_attr_add(r, adds)
                deltas.append({"who": "角色", "attr": "条件批量加", "to": row[i]})
        elif op == 234 and len(row) >= 3:
            # [234, 条件#, 属性#]：国家筛选后批量加
            cond = _split_params(row[1])
            adds = _split_params(str(row[2]).replace('$', '#')) if isinstance(row[2], str) else _split_params(row[2])
            n = 0
            for c in (deep.get("shiLiMap") or []):
                if isinstance(c, dict) and _attr_cmp_chain(c, cond):
                    _obj_attr_add(c, adds)
                    n += 1
            deltas.append({"who": "国家", "attr": "条件批量加", "to": n})
        elif op == 235:
            deltas.append({"who": "ui", "wants_ui": "SelectCulture"})
        elif op == 252 and len(row) >= 3:
            # [252, 名臣id, type, …]：逐城换知府为该名臣
            pool = _country_cities(deep, 1)
            for i in range(1, len(row) - 1, 2):
                role = _role_typed(deep, row[i], row[i + 1])
                if role is None or not pool:
                    continue
                c = pool.pop(0)
                c["zhifu"] = role.get("id")
                deltas.append({"who": c.get("name"), "attr": "zhifu",
                               "to": role.get("name")})
        elif op == 253:
            # 造病毒官员（virus=1）派往上下文国家
            ctry = _ctx_state.get("country") or {}
            role = _create_role(deep, 1)
            role["virus"] = 1
            deltas.append({"who": role.get("name"), "attr": "病毒官员",
                           "note": f"派往国{ctry.get('id')}"})
        elif op == 254:
            # 武林角色转随从 / 造随从
            role = _ctx_state.get("role")
            if not isinstance(role, dict):
                unsupported.append([op, "无上下文角色"])
            elif _num(role.get("type"), -1) == 9:      # ROLE_TYPE.WU_LIN
                role["type_sui"] = "suicong"
                deltas.append({"who": role.get("name"), "attr": "转随从", "to": role.get("id")})
            else:
                r = _create_role(deep, 1)
                r["type_sui"] = "suicong"
                deltas.append({"who": r.get("name"), "attr": "造随从", "to": r.get("id")})
        elif op == 268 and len(row) >= 4:
            # [268, 源字段, 目标字段, 百分比]：百分比转移
            src_v = _num(uim.get(row[1]), 0)
            uim[row[2]] = int(src_v * (1 + 0.01 * _num(row[3], 0)))
            deltas.append({"who": "userInfo", "attr": row[2],
                           "from": src_v, "to": uim[row[2]]})
        else:
            unsupported.append(row)
    return deltas, unsupported, wants_dialogue


class _RngStatic:
    """MathUtils-compatible adapter over the current request's random stream."""

    def random(self):
        source = _RANDOM_SOURCE.get()
        return (source if source is not None else random).random()

    def randrange(self, start, stop=None, step=1):
        if stop is None:
            start, stop = 0, start
        count = len(range(int(start), int(stop), int(step)))
        if count <= 0:
            raise ValueError('empty random range')
        return start + math.floor(self.random() * count) * step

    def randint(self, start, stop):
        return self.randrange(start, stop + 1)

    def choice(self, values):
        if not values:
            raise IndexError('empty random choice')
        return values[self.randrange(len(values))]


_rng_static = _RngStatic()


_EXAM_CACHE = {}


def _exam_pool(deep, kind):
    """MingChenDB/MingFeiDB.getExamChaoDai*Map(Asia, 0) 口径：
    候选人 teshu>=0、未在 finishIdMaps、文化==中原(Asia=5)；
    妃嫔池另按 xingbie 门（xingbie==1 需怜人楼运行时 → 离线按文化门后全留，
    怜人楼依赖记入 unknown 仅当命中男性条目）。"""
    if kind not in _EXAM_CACHE:
        try:
            data = json.loads(Path('replica_data/role_creation.json')
                              .read_text(encoding='utf-8'))
        except Exception:
            data = {}
        _EXAM_CACHE['full'] = data
        for k, sec in (('chen', 'mingchen'), ('fei', 'mingfei')):
            blob = data.get(sec) or {}
            rows = blob.get('data') or []
            done = set(deep.get('roleCreation', {}).get(sec, {})
                       .get('finishIdMaps') or
                       blob.get('own', {}).get('finishIdMaps') or [])
            pool = [int(r['id']) for r in rows
                    if isinstance(r, dict)
                    and _num(r.get('teshu')) == 0
                    and int(_num(r.get('id'), -1)) not in done
                    and _num(r.get('wenhua'), 5) == 5]
            _EXAM_CACHE[k] = pool
    return _EXAM_CACHE.get(kind, [])


def _exam_pool_pick(deep, teshu, kind='chen'):
    """ArrayRandom(pool)；池空返回 0（原 truthy gate → 不造人）。"""
    pool = _exam_pool(deep, kind)
    if not pool:
        return 0
    return pool[_rng_static.randrange(len(pool))]


def _creator(deep, ctx=None):
    from rolegen import Creator
    context = _active_context(ctx)
    return Creator(deep, rng=_rng_static, hooks=context.get('creator_hooks'))


def _create_role(deep, rtype, name=None, mingren_id=None, culture=None,
                 register=True, rng=None, hooks=None):
    """One source-evidenced factory for every reward/card creation entry."""
    from rolegen import create_role
    context = _active_context()
    return create_role(deep, rtype, name=name, mingren_id=mingren_id,
                       culture=culture, register=register,
                       rng=rng if rng is not None else _rng_static,
                       hooks=hooks if hooks is not None else context.get('creator_hooks'))


# ── 卡组触发（triggerCardGroup 主流程）────────────────────────────────────────

def _active_card_ids(deep, card_type=None):
    """Return active card ids from CARD(59), with runtime carddatas as override."""
    out = set()
    cm = deep.get("cardManager") or {}
    for card in cm.get("carddatas") or []:
        if not isinstance(card, dict):
            continue
        if card_type is not None and _num(card.get("type")) != int(card_type):
            continue
        if card.get("isActiveCard") or card.get("isUsingCard"):
            cid = _num(card.get("id"), None)
            if cid is not None:
                out.add(int(cid))
    if out or cm.get("carddatas"):
        return out

    rows = (((deep.get("storageData") or {}).get("saveData") or {}).get("59") or {})
    if not isinstance(rows, dict):
        return out
    now = _num((deep.get("UserInfoManager") or {}).get("huihe"))
    for row in rows.values():
        if not isinstance(row, dict):
            continue

        def field(idx, key, default=None):
            return row.get(str(idx), row.get(idx, row.get(key, default)))

        typ = _num(field(2, "type"), None)
        if card_type is not None and typ != int(card_type):
            continue
        start = _num(field(4, "start"), 0)
        end = _num(field(5, "end"), 0)
        huihe = _num(field(8, "huihe"), -1)
        active = (now >= start and end > now) if start else (huihe > now)
        cid = _num(field(1, "id"), None)
        if active and cid is not None:
            out.add(int(cid))
    return out


def _card_gate(card, deep, active_di_cards):
    """Check model and card requirements enforced by cdr6.getTriggerItem."""
    models = card.get("model")
    if isinstance(models, (list, tuple)) and models:
        current_model = _num((deep.get("UserInfoManager") or {}).get("jubenId"), None)
        if current_model is None or current_model not in {_num(x, x) for x in models}:
            return "model"
    required = _num(card.get("cardId", -1), -1)
    if required != -1 and required not in active_di_cards:
        return "card"
    return ""


def trigger_card_group(deep, node, ctx_role=None, rng=None, mode="strict", ctx=None):
    """按原版口径跑一个节点：cd_cardevent__palace[node].type 顺序逐卡。

    返回报告：{node, comment, pool, fired:[…], skipped_rate, skipped_cond,
               skipped_filter, unknown_ops:[…], unsupported:[…], mode}
    计次写进 deep["cardEvent"].triggerTimes / triggerHuiHe（内存，调用方落档）。
    ctx：节点上下文（如 {"args": 按钮id}），供 op14/67/72。
    """
    palace = _table("cd_cardevent__palace")
    cards = _table("cd_cardevent__card")
    row = palace.get(int(node)) or {}
    type_ids = row.get("type") or []
    ce = deep.get("cardEvent")
    ce = ce if isinstance(ce, dict) else {}
    times_map = ce.get("triggerTimes")
    huihe_map = ce.get("triggerHuiHe")
    times_map = times_map if isinstance(times_map, dict) else {}
    huihe_map = huihe_map if isinstance(huihe_map, dict) else {}
    active_di_cards = _active_card_ids(deep, 0)
    rep = {"node": int(node), "comment": row.get("comment") or "",
           "pool": len(type_ids), "mode": mode, "fired": [],
           "skipped_rate": 0, "skipped_cond": 0, "skipped_filter": 0,
           "unknown_ops": [], "unsupported": [], "ctx": dict(ctx or {})}
    seen_unknown = set()
    for cid in type_ids:
        card = cards.get(int(cid))
        if not isinstance(card, dict):
            continue
        if card.get("filter") == 1:
            rep["skipped_filter"] += 1
            continue
        key = str(card.get("id"))
        if (huihe_map.get(key) or {}).get("isTrigger"):
            rep["skipped_filter"] += 1
            continue
        if _card_gate(card, deep, active_di_cards):
            rep["skipped_filter"] += 1
            continue
        rate = card.get("rate") or 0
        if rate:
            r = (rng.random() if rng else random.random())
            if int(r * 100) >= rate:
                rep["skipped_rate"] += 1
                continue
        unknown = []
        if not card_fires(card, deep, ctx_role, rng=rng, mode=mode,
                          unknown=unknown, ctx=ctx, rate_checked=True):
            rep["skipped_cond"] += 1
            for u in unknown:
                op = u[0]
                if op not in seen_unknown:
                    seen_unknown.add(op)
                    rep["unknown_ops"].append({"op": op, "row": u,
                                               "card": card.get("id")})
            continue
        # 命中：先计次（EVENT_PIPELINE：触发先 ++，再判 times）。
        # 只有真的命中时才物化计数容器，单纯进场景不得产生空改档。
        ce = deep.get("cardEvent")
        if not isinstance(ce, dict):
            ce = deep["cardEvent"] = {}
        times_map = ce.get("triggerTimes")
        if not isinstance(times_map, dict):
            times_map = ce["triggerTimes"] = {}
        huihe_map = ce.get("triggerHuiHe")
        if not isinstance(huihe_map, dict):
            huihe_map = ce["triggerHuiHe"] = {}
        times_map[key] = _num(times_map.get(key)) + 1
        need = card.get("times") or 0
        if need and times_map[key] >= need:
            huihe_map[key] = {"isTrigger": 1}
        deltas, unsupported, wants_dialogue = deal_reward(
            deep, card.get("reward"), ctx_role, ctx=ctx)
        rep["fired"].append({
            "id": card.get("id"), "name": card.get("name") or "",
            "comment": card.get("comment") or "",
            "desc": card.get("desc") or "",
            "desc1": card.get("desc1") or "",
            "deltas": deltas, "wants_dialogue": wants_dialogue,
            "has_dialogue": bool(card.get("dialogue")),
            "dialogue": card.get("dialogue") or 0,
            "times": times_map[key],
        })
        for u in unsupported:
            rep["unsupported"].append({"card": card.get("id"), "reward": u})
    return rep


# ── 召见数值链（RUNTIME_FINDINGS 实测）────────────────────────────────────────

def settle_zhaojian(deep, role_id, advance_time=True):
    """召见结算：大臣 type1 → qinmi+1 / zhongcheng+1 / ext_effectPower+5，皇帝 time+1。

    实测口径：召见链 dealRewards [[3,-1,'qinmi',1,'zhongcheng',1,'ext_effectPower',5],…]；
    皇帝 time 1→2，跨过深夜时由 timesys.elapse 统一结算年月与世界。
    返回结算明细；目标非大臣 → {"ok": False, "reason": ...}。
    """
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
    role = next((r for r in dm if isinstance(r, dict) and r.get("id") == role_id), None)
    if role is None:
        return {"ok": False, "reason": f"名册中查无此人(id={role_id})"}
    if role.get("type") != 1:
        return {"ok": False, "settled": False,
                "reason": "原版召见数值链只考证了大臣（type1）；该角色类型不适用"}
    before = deepcopy(role)
    deltas = {}
    for attr, cap in (("qinmi", 100), ("zhongcheng", 100), ("ext_effectPower", None)):
        cur = _num(role.get(attr))
        new = cur + 1 if attr != "ext_effectPower" else cur + 5
        if cap is not None:
            new = min(cap, new)
        role[attr] = new
        deltas[attr] = {"from": cur, "to": new}
    res = {"ok": True, "settled": True, "role": role.get("name"), "id": role_id,
           "deltas": deltas}
    if advance_time:
        import timesys
        try:
            t = timesys.elapse(deep)
        except Exception:
            role.clear()
            role.update(before)
            raise
        res["时辰"] = {"名": t.get("时辰名"), "今日剩余": t.get("今日剩余"),
                      "跨天": t.get("跨天"), "跨天后": t.get("跨天后")}
        if t.get("月结"):
            res["月结"] = t["月结"]
    return res


# ── 场景 ↔ palace 映射（表内自证：luren_palace.id → palace → description）────
# luren_palace 全 16 行实测：
#   11→palace1「养心殿」(node13)  6→palace5「后宫」   7→palace24「京城」
#   5→palace61「御花园」          12→palace17「郊外」(node19)
#   9→204 东市  10→63 西市  13→32 一品楼  14→47 云湖渡  1→206 鸿胪寺
#   8→76 驿馆   4→67 玉销记  2/3→palace0「紫禁城」 15/16→259/260 无时之阙
SCENE_PALACE = {
    "yangxin": 1,     # 养心殿（同义 key：study）
    "harem": 5,       # 后宫
    "chuxiu": 13,     # 储秀宫，cd_palaceTable__palaces #13
    "baique": 259, "heique": 260,
    "city": 24,       # 京城
    "garden": 61,     # 御花园
    "suburb": 17,     # 郊外
    "hunting": 52,    # 狩猎场（郊外按钮 palaceId=52）
    "dongshi": 204,   # 东市
    "xishi": 63,      # 西市
    "yipinlou": 32,   # 一品楼
    "yunhudu": 47,    # 云湖渡
    "honglu": 206,    # 鸿胪寺
    "yiguan": 76,     # 驿馆
    "yuxiaoji": 67,   # 玉销记
    "zijincheng": 0,  # 紫禁城（通用）
}
SCENE_ALIAS = {"study": "yangxin", "palace": "zijincheng", "west": "xishi",
               "east": "dongshi"}


def scene_key_of(palace_id):
    for k, v in SCENE_PALACE.items():
        if v == palace_id:
            return k
    return None


def palace_id_of(scene):
    scene = str(scene or "").strip()
    if scene in SCENE_ALIAS:
        scene = SCENE_ALIAS[scene]
    if scene in SCENE_PALACE:
        return SCENE_PALACE[scene]
    try:
        return int(scene)
    except (TypeError, ValueError):
        return None


def palace_node(palace_id):
    """palace → card_event 节点（表里有 node 的只有 6 行：1→13、17→19、30→11、70/112/245→2）。"""
    row = _table("cd_palaceTable__palaces").get(int(palace_id)) or {}
    return int(row.get("node") or 0)


def _lp_ids_for_palace(palace_id):
    """palace id → luren_palace 行 id 集合（luren.palace 里存的是这些行 id）。"""
    return {int(k) for k, v in _table("cd_luRen__luren_palace").items()
            if isinstance(v, dict) and v.get("palace") == palace_id}


# ── 场景个体（LuRenManager.createLuRen 口径）─────────────────────────────────

def _role_limit_ok(rows, role, month=None, deep=None):
    """role_limit：外层 OR（多组候选），组内三元组 AND。"""
    rows = [r for r in (rows or []) if isinstance(r, list) and r]
    if not rows:
        return True
    for grp in rows:
        ok = True
        for i in range(0, len(grp) - 2, 3):
            field, val, code = grp[i], grp[i + 1], grp[i + 2]
            actual = _derive_role_field(field, role, deep=deep, month=month)
            if not compare(actual, code, val):
                ok = False
                break
        if ok:
            return True
    return False


def _derive_role_field(field, role, deep=None, month=None):
    """role_limit 里的派生字段（已考证子集）。"""
    if field == "is_birthday":
        m = month
        if m is None:
            m = _num(((deep or {}).get("UserInfoManager") or {}).get("month"))
        bm = role.get("birthMonth")
        return 1 if isinstance(bm, (int, float)) and int(bm) == int(m) else 0
    if not deep:
        return role.get(field)
    if field == 'isMyCountry':
        return int(role.get('guishu') == 1) if 'guishu' in role else role.get(field)
    if field == 'belongEnmity':
        country = _country_row(deep, role.get('guishu')) or {}
        return country.get('_diyi', role.get(field, 0))
    if field == 'jianbao_evt' and isinstance(role.get('jianbao'), dict):
        return int(_num(role['jianbao'].get('huihe')) > _num(deep['UserInfoManager'].get('huihe')))
    if field == 'zhuzi_type' or field.startswith('zhuzi#'):
        master = _find_role(deep, role.get('zhuziId', role.get('zhuzi_id', -1))) or {}
        return master.get(field[6:], role.get(field))
    if field == 'luren_shicong_num':
        return len(story_attendants(deep, role))
    if field == 'zinv#length':
        return len(role.get('zinv') or [r for r in _roles(deep) if r.get('shengmu_id', -1) == role.get('id')])
    if field == 'isSMJiRi':
        mother = _find_role(deep, role.get('shengmu_id', -1))
        if mother and 'jiri' in mother:
            from core.role_state import is_present
            return int(not is_present(mother) and mother['jiri'] == deep['UserInfoManager'].get('month'))
    if field == 'isHuiZeng' and 'huizeng' in role:
        return int(_num(role.get('huizeng')) > _num(deep['UserInfoManager'].get('huihe')))
    return role.get(field)


def story_attendants(deep, master):
    from core.role_state import is_present
    return [r for r in _roles(deep) if r.get('type') == 8 and r.get('state', 0) in (0, 140)
            and r.get('zhuziId', r.get('zhuzi_id', -1)) == master.get('id') and is_present(r)]


def luren_rows_for_palace(palace_id):
    """该场景的全部 luren 行（表口径，不做随机/冷却）。"""
    ids = _lp_ids_for_palace(int(palace_id))
    out = []
    for lid, lr in sorted(_table("cd_luRen__luren").items()):
        if not isinstance(lr, dict):
            continue
        if ids & {int(x) for x in (lr.get("palace") or []) if isinstance(x, (int, str))
                  and str(x).isdigit()}:
            out.append((lid, lr))
    return out


def luren_for_palace(deep, palace_id, rng=None, strict=True, include_ids=None):
    """当前场景该出现的个体。返回 [{luren_id,name,role_id,kind,icon,…}]。

    原版口径：rate（indexRandom(100)<rate；rate>100 视为必过）、
    role_limit 筛存档真人（命中则把 role 绑上）、cool 冷却（首触 cool=回合+表cool）、
    入场按出现场合和人物条件筛选。续读优先，使用原先的角色和段落。
    include_ids：强制包含的 luren（如刚点开的个体——touch 后 cool 生效，正常会筛掉）。
    """
    now = _num((deep.get("UserInfoManager") or {}).get("huihe"))
    month = _num((deep.get("UserInfoManager") or {}).get("month"))
    uim = deep.get("UserInfoManager")
    uim = uim if isinstance(uim, dict) else {}
    touch_map = uim.get("_lurenTouch")
    touch_map = touch_map if isinstance(touch_map, dict) else {}
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
    include_ids = {int(x) for x in (include_ids or [])}
    import encounter_story as stories
    out = []
    for lid, lr in luren_rows_for_palace(palace_id):
        if lr.get("off"):
            continue
        rec = touch_map.get(str(lid)) or {}
        progress = stories.cursor(deep, lid)
        resume = bool(progress.get('active'))
        if not resume and lid not in include_ids:
            if progress.get('done') is not None and (stories.route(lid)['type'] == 1 or progress['done'] == now):
                continue
            rate = lr.get("rate") or 0
            if rate and rate <= 100:
                r = (rng.random() if rng else random.random())
                if int(r * 100) >= rate:
                    continue
            if _num(rec.get("cool_until")) > now:
                continue
        role = None
        if resume:
            role = stories.bound(deep, progress) if 'rid' in progress else None
            if 'rid' in progress and not role:
                continue
        elif lid in (6, 7):
            role = stories.guard(deep, lid)
            if not role or not stories.allowed(deep, lr, role):
                continue
        elif lr.get("role_limit"):
            cands = []
            for r0 in dm:
                if not isinstance(r0, dict) or not r0.get("name"):
                    continue
                if _num(r0.get("shouming"), 1) <= 0:
                    continue
                if (_role_limit_ok(lr["role_limit"], r0, month=month, deep=deep)
                        and stories.allowed(deep, lr, r0)):

                    cands.append(r0)
            cands.sort(key=lambda r0: -_num(r0.get("chongai")))
            if not cands:
                continue
            role = cands[0]
        if not resume and not role and not stories.allowed(deep, lr, role):
            continue
        nm = lr.get("name") or ""
        if "{$v:" in nm:
            nm = (role or progress.get('guest') or {}).get("name") or (
                '外邦贤才' if lid == 5 else '朝贺使臣' if 1 <= lid <= 4 else '宫人')
        out.append({
            "luren_id": lid, "resume": resume,
            "name": nm,
            "kind": "role" if role else "event",
            "role_id": (role or {}).get("id"),
            "role_type": (role or {}).get("type"),
            "icon": (role or {}).get("icon") or lr.get("icon"),
            "juqing": lr.get("juqing") or [],
            "endure": lr.get("endure") or 0,
            "cool": lr.get("cool") or 0,
            "role_limit": lr.get("role_limit") or [],
            "count": _num(rec.get("count")),
        })
    # 同一人物的不同见闻各自保留，由界面对召对按钮去重。
    return sorted(out, key=lambda e: not e['resume'])


def luren_touch(deep, luren_id):
    """触碰记账（setTouchNum 口径）：首触 cool=当前回合+表cool，count++/touch_num++。"""
    lr = _table("cd_luRen__luren").get(int(luren_id)) or {}
    uim = deep.setdefault("UserInfoManager", {})
    now = _num(uim.get("huihe"))
    touch_map = uim.setdefault("_lurenTouch", {})
    rec = touch_map.setdefault(str(luren_id),
                               {"count": 0, "touch_num": 0, "cool_until": 0})
    rec["count"] = _num(rec.get("count")) + 1
    rec["touch_num"] = _num(rec.get("touch_num")) + 1
    if _num(rec.get("cool_until")) <= now:
        rec["cool_until"] = now + _num(lr.get("cool"))
    return dict(rec)


def role_bio(role):
    """存档真人 → 80 字人设卡（bio.bio_card 口径）；失败退回姓名字段。"""
    if not isinstance(role, dict):
        return ""
    try:
        from yzg2_agent.bio import bio_card
        return bio_card(role) or str(role.get("name") or "")
    except Exception:
        return str(role.get("name") or "")


# ── 剧情对白（cd_luRen__luren_juqing，1797 节点）────────────────────────────

_VAR_RE = __import__("re").compile(r"\{\$v:\[([^\]]+)\]\}")


def _role_var(role, key, deep, which="role"):
    """取变量值：which=role 用上下文角色，roleN 用第 N 个角色（暂不支持 → 空）。"""
    if role is None:
        return ""
    if key == "name":
        return str(role.get("name") or "")
    if key == "chenghu":
        t = role.get("type")
        if t in (3, 7):
            return '母皇' if (deep or {}).get('UserInfoManager', {}).get('sex') == 1 else '父皇'
        return {2: "娘娘", 4: "娘娘", 10: "美人", 7: "公主", 5: "太医",
                6: "公公", 1: "大人", 3: "殿下"}.get(t, "足下")
    if key == "weifenName":
        return str(role.get("weifen_name") or role.get("weifenName") or "")
    if key == "guishu_name":
        country = _country_row(deep or {}, role.get('guishu')) or {}
        return str(role.get("guishu_name") or country.get('name') or '')
    if key == "jianbaoName":
        import story_inventory
        item = _load('cd_zhenbao__zhenbao').get(str(story_inventory.requested_id(role))) or {}
        return str(role.get("jianbao_name") or role.get("jianbaoName") or item.get('name') or '')
    if key == "lv":
        return str(role.get('lv') or role.get('shenfen_name') or {3:'皇子', 7:'公主', 8:'侍从'}.get(role.get('type'), ''))
    return str(role.get(key) if role.get(key) is not None else '')


def subst_vars(text, role=None, deep=None):
    """把 {$v:[role:name]} 之类换成本档真值；无值 → 空串（不留花括号）。"""
    def _rep(m):
        spec = m.group(1)
        which, _, key = spec.partition(":")
        if which in ("role", "role1"):
            return _role_var(role, key, deep)
        if which == "userInfo":
            uim = ((deep or {}).get("UserInfoManager") or {})
            return str(uim.get(key) or "")
        return ""
    return _VAR_RE.sub(_rep, str(text or ""))


def juqing_node(node_id):
    return _table("cd_luRen__luren_juqing").get(int(node_id)) or {}


def narrate(deep, luren_id, role=None, node_id=None):
    import encounter_story
    return encounter_story.preview(deep, luren_id, role, node_id)


def walk_node(deep, luren_id, node_id=None, role_id=None):
    import encounter_story
    if node_id is not None:
        return encounter_story.resume(deep, luren_id, node_id)
    return encounter_story.open_story(deep, luren_id, role_id)


def walk_choose(deep, luren_id, node_id, btn_index=-1, selection=None):
    import encounter_story
    return encounter_story.choose(deep, luren_id, node_id, btn_index, selection)


# ── 事由（encounter 的「任务」文本）──────────────────────────────────────────

def task_of(deep, enc):
    """给个体编一条**据实**的事由（只读存档真值，不编数字）。

    优先用 luren 表 juqing 指向的剧情名；真人再叠上他/她此刻的真实处境
    （官职/忠诚/野心、位分/宠爱/真心、抱恙/有孕）。编不出来就退回一句话，
    绝不臆造具体数字。
    """
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
    role = None
    if enc.get("role_id") is not None:
        role = _find_role(deep, enc["role_id"])
    bits = []
    kind = enc.get("kind")
    if kind == "role" and role:
        rtype = role.get("type")
        if rtype in (2, 4, 10, 7):
            if _derive_role_field("is_birthday", role, deep=deep) == 1:
                bits.append("今日正是她生辰")
            if _num(role.get("huaiyun")):
                bits.append("身怀龙裔")
            if _num(role.get("shengbing")):
                bits.append("身子不适")
            ch = _num(role.get("chongai"))
            bits.append("久未蒙召" if ch < 20 else ("颇受眷顾" if ch >= 200 else "位分渐稳"))
        elif rtype == 1:
            gz = role.get("guanzhi_name") or ""
            if gz:
                bits.append(f"现居{gz}")
            zc = _num(role.get("zhongcheng"))
            yx = _num(role.get("yexin"))
            if yx >= 70 and zc < 50:
                bits.append("其心难测")
            elif zc >= 80:
                bits.append("素有忠名")
        elif rtype == 3:
            bits.append(f"年{_num(role.get('age'))}岁")
            mo = role.get("mother_name")
            if mo:
                bits.append(f"生母{mo}")
    if enc.get("kind") == "event":
        nar = narrate(deep, enc["luren_id"])
        txt = (nar.get("text") or "").strip().replace("\n", " ")
        if txt:
            bits.append(txt[:60] + ("…" if len(txt) > 60 else ""))
        else:
            bits.append("此间有事发生")
    lead = "求见" if kind == "role" else "此处有动静"
    return "；".join([lead] + [b for b in bits if b]) or lead


# ── 进入场景（setCurrentScene 等价：73 → 72 → 专有 node）──────────────────────

COMMON_NODES = (73, 72)      # 原版顺序：先 73（通用），再 72（场景通用）


def settle_suburb_activity(deep, activity, ctx=None):
    """按原版活动流程执行一次围猎或垂钓。"""
    import card_effects as ce
    if activity not in ("hunting", "fishing"):
        raise ValueError("unknown suburb activity")
    uim = deep.get('UserInfoManager')
    if not isinstance(uim, dict):
        return {'ok': False, 'message': '未能读取皇帝资料，请重新载入存档。'}
    month=max(0,min(11,int(uim.get("month") or 0)))
    reports=[]
    detail=""
    if activity=="hunting":
        if int(uim.get("tianqi") or 0)==2: return {"ok":False,"message":"道路泥泞，不适合围猎。"}
        if int(uim.get("time") or 0)!=1: return {"ok":False,"message":"围猎只能在晌午进行。"}
        reports.append(trigger_card_group(deep,64,mode="strict",ctx=ctx))
        reports.append(trigger_card_group(deep,21,mode="strict",ctx=ctx))
        stamina=[8,8,8,10,10,10,12,12,12,6,6,6][month]
        ce.set_user_info(deep,"tineng",stamina,add=True,ctx=ctx)
        ce.apply(deep,312,True,ctx=ctx)
        ce.apply(deep,214,True,ctx=ctx)
        ce.apply(deep,198,"weilie",ctx=ctx)
        for ct in (2080,2001,2030,2384): _card_apply(deep,ct,True,factor_attr={"node":26},ctx=ctx)
        sp=ce.apply(deep,593,True,ctx=ctx)
        weights=[15,4,max(0,1+(sp if isinstance(sp,(int,float)) else 0))]
        roll = _rng_static.random() * sum(weights)
        if roll < weights[0]:
            detail = f"围猎完成，体能增加 {stamina}。"
        elif roll < weights[0] + weights[1]:
            gain=_rng_static.choice([200,200,200,500,30,80,100,800,6000,400,300])+200
            uim["qinglufang_jingfei"]=int(uim.get("qinglufang_jingfei") or 0)+gain
            detail=f"猎物材料已送至青炉房，增加 {gain} 银两。"
        else:
            rows=list((_load("cd_danyao1__lianYao") or {}).values())
            if rows:
                item=_rng_static.choice(rows); bag=uim.setdefault("yaoCaiBag",[])
                count=1+int(ce.apply(deep,1944,True,ctx=ctx) or 0)
                found=next((x for x in bag if isinstance(x,dict) and int(x.get("id",-1))==int(item.get("id",-2))),None)
                if found is None: bag.append({"id":item["id"],"num":count})
                else: found["num"]=int(found.get("num") or 0)+count
                detail=f"意外获得稀有药材【{item.get('name','药材')}】。"
        reports.append(trigger_card_group(deep,22,mode="strict",ctx=ctx))
    else:
        if int(uim.get("tianqi") or 0)==2 and not _card_other_attr_entries(deep,2092): return {"ok":False,"message":"天气恶劣，不适合垂钓。"}
        if int(uim.get("tili") or 0)<=5: return {"ok":False,"message":"体力不足，请先休息。"}
        reports.append(trigger_card_group(deep,65,mode="strict",ctx=ctx))
        uim["tili"]=int(uim.get("tili") or 0)-5
        stamina=[6,6,8,8,8,10,10,10,12,12,12,6][month]
        ce.set_user_info(deep,"tineng",stamina,add=True,ctx=ctx)
        ce.apply(deep,198,"diaoyu",ctx=ctx)
        fish=list((_load("cd_diaoyu__fish") or {}).values())
        rate=int((_load("cd_diaoyu__cfg") or {}).get("0",{}).get("rate",20))
        if _rng_static.randrange(100)>=max(0,min(100,rate)): fish=[]
        if fish:
            for row in fish: ce.apply(deep,1499,True,factor={"attrSign":row.get("id")},ctx=ctx)
            weights=[max(0,int(row.get("rate",0))) for row in fish]
            if sum(weights):
                roll=_rng_static.random()*sum(weights)
                row=fish[-1]
                for candidate, weight in zip(fish,weights):
                    if roll<weight:
                        row=candidate
                        break
                    roll-=weight
                book=uim.setdefault("fishTuJian",{})
                rec=book.setdefault(str(row["id"]),{"weight":0,"long":0,"id":row["id"],"num":0})
                rec["weight"]=max(int(rec.get("weight") or 0),_rng_static.randint(*row.get("weight",[5,20])))
                rec["long"]=max(int(rec.get("long") or 0),_rng_static.randint(*row.get("long",[8,20])))
                rec["num"]=int(rec.get("num") or 0)+1
                detail=f"额外获得【{row.get('name','鱼')}】，已加入图鉴。"
        choices=[(4,"钓到一些鱼，分与下人。"),(2,"意外钓上一盒珠宝，分与下人。"),(1,"意外钓上一些珍宝。"),(80,"意外钓上一些稀有药材。")]
        roll=_rng_static.randrange(87); result=choices[-1][1]
        for chance,label in choices:
            if roll<chance: result=label; break
            roll-=chance
        if result=="意外钓上一盒珠宝，分与下人。": uim["qinglufang_jingfei"]=int(uim.get("qinglufang_jingfei") or 0)+_rng_static.choice([30,80,100,200,300,400,500])
        elif result=="意外钓上一些珍宝。":
            import street_story
            data = ((deep.get('ItemManager') or {}).get('materialBag') or {}).get('dataMap') or []
            if isinstance(data, dict):
                data = list(data.values())
            pool = [r for r in (data[6:12] if len(data) >= 12 else data)
                    if isinstance(r, dict) and type(r.get('id')) is int]
            if not pool:
                pool = [r for r in _load('cd_material__item').values() if 6 <= r['id'] < 12]
            item = _rng_static.choice(pool) if pool else None
            if item and street_story.adjust(deep, {item['id']: 1}):
                result += f"【{item['name']}】收入物资所。"
            else:
                result = '钓得材料，物资所账册有误，未能入库。'
        elif result=="意外钓上一些稀有药材。":
            rows=list((_load("cd_danyao1__lianYao") or {}).values())
            if rows:
                item=_rng_static.choice(rows); bag=uim.setdefault("yaoCaiBag",[])
                count=1+int(ce.apply(deep,1944,True,ctx=ctx) or 0)
                found=next((x for x in bag if isinstance(x,dict) and int(x.get("id",-1))==int(item.get("id",-2))),None)
                if found is None: bag.append({"id":item["id"],"num":count})
                else: found["num"]=int(found.get("num") or 0)+count
                result+=f"【{item.get('name','药材')}】。"
        detail=(detail+" " if detail else "")+result
        for ct in (1498,1945): ce.apply(deep,ct,True,ctx=ctx)
        for ct in (2001,2030): _card_apply(deep,ct,True,factor_attr={"node":18},ctx=ctx)
        reports.append(trigger_card_group(deep,27,mode="strict",ctx=ctx))
    uim["time"]=0
    return {"activity":activity,"stamina":stamina,"detail":detail,"message":detail,"reports":reports}

def enter_scene(deep, scene, ctx_role=None, rng=None, mode="strict", ctx=None):
    """进场景：跑通用节点 + 专有节点，出个体 encounter 列表。

    原版 setCurrentScene 顺序 73 → 72 → 专有 node（EVENT_PIPELINE）。
    node73/node15 是空节点（无卡）。返回 {scene, palace, node, cards:[报告…],
    encounters:[…]}；不改档以外的副作用都在 deep 里（调用方落档）。
    ctx：节点上下文（如 {"args": 按钮id}）。
    """
    pid = palace_id_of(scene)
    if pid is None:
        return {"ok": False, "reason": f"未知场景：{scene}"}
    reports = []
    for node in COMMON_NODES:
        rep = trigger_card_group(deep, node, ctx_role=ctx_role, rng=rng,
                                 mode=mode, ctx=ctx)
        if rep["pool"]:
            reports.append(rep)
    node = palace_node(pid)
    if node:
        reports.append(trigger_card_group(deep, node, ctx_role=ctx_role,
                                          rng=rng, mode=mode, ctx=ctx))
    return {"ok": True, "scene": scene, "palace": pid, "node": node,
            "cards": reports, "encounters": scene_encounters(deep, scene, rng=rng)}


def scene_encounters(deep, scene, rng=None):
    """仅重算当下可见的见闻。不触发入场卡组、冷却、触碰或存档提交。"""
    pid = palace_id_of(scene)
    if pid is None:
        return []
    if rng is None:
        user = deep.get('UserInfoManager') or {}
        rng = random.Random(str((pid, user.get('huihe'), user.get('time'))))
    encs = luren_for_palace(deep, pid, rng=rng)
    for e in encs:
        e["task"] = task_of(deep, e)
        if e["kind"] == "event":
            e["narration"] = narrate(deep, e["luren_id"]).get("text") or ""
        else:
            r = _find_role(deep, e["role_id"]) if e.get("role_id") is not None else None
            e["narration"] = role_bio(r)
    import encounter_story
    encs = encounter_story.city_entries(deep, scene) + encs
    if scene == 'yangxin':
        encs = encounter_story.inbox(deep) + encs
    return encs


# ── 落档（唯一写档入口；其他函数只改内存 deep）───────────────────────────────

def commit(mutator, op="plotevent", slot=None, note=None,
           skip_unchanged=False, include_deep=False):
    """在活动档上跑 mutator(state) 并落档（rev+1、留快照）。

    与 /api/turn/advance 同源写法：decode → 改 → compress → encode → save。
    """
    import save_store as ss
    import state_decoder as sd
    slot = slot or ss.active_slot() or ss.DEFAULT_SLOT
    doc = ss.load(slot)
    if not doc:
        return {"ok": False, "reason": f"档位 {slot} 不存在"}
    arch = doc["arch"]
    dk = ss.data_key_of(arch)
    deep = sd.decode_state(arch[dk])
    before = deepcopy(deep) if skip_unchanged else None
    result = mutator(deep)
    current_rev = int(doc.get("rev") or 0)
    extra = {"deep": deep} if include_deep else {}
    if isinstance(result, dict) and result.get("ok") is False:
        return {"ok": False, "slot": slot, "rev": current_rev, "changed": False,
                "result": result, **extra}
    if skip_unchanged and deep == before:
        return {"ok": True, "slot": slot, "rev": current_rev, "changed": False,
                "result": result, **extra}
    sd.compress_state(deep)
    arch[dk] = sd.encode_state(deep)
    op_doc = dict(arch)
    new_doc = ss.save(slot, op_doc, label=doc.get("label") or "", op=op,
                      expect_rev=int(doc.get("rev") or 0), note=note)
    ss.clear_cache()
    return {"ok": True, "slot": slot, "rev": new_doc.get("rev"), "changed": True,
            "result": result, **extra}


# ── 卡效系统（cdr4.cardToOtherAttrUpdate / dealCardEffectNFunc 离线等价）────────
#
# 口径（game_raw 源码，tmp/cardfx_src*.txt / tmp/cardfx_all.txt）：
# · dealRewardType12Func → cardToOtherAttrUpdate2(type,{params:mode,factor:{attr}})
#   → cardToOtherAttrUpdate(type, mode, …, factor_attr)：
#   无 cd_card.cfg[type] → 0；getOtherAttrByType 聚合在持卡 table.otherAttr 里
#   s[0]==type 的条目（+ otherBuffEffect 运行时 buff），combineTypeFunc 按
#   cfg.combine [mode,start] 合并；合并结果长度>1 时去掉首列派发给
#   dealCardEffect<Type>Func(params, mode, factor_attr)。
# · dealTriggerType48Func → a=cardToOtherAttrUpdate2(type,{params:mode,factor:{attr}})
#   → getFactorToResult(a, thr=e[4]||0, code=e[5]缺省1) 比较。
#
# 持久化边界（如实记录）：离线档无在持卡 —— cardManager.carddatas 不在 deep
# 键集（本档 cardHuiHe=0/ceka_huihe=0/use_card_num=0）；otherBuffEffect 聚合的
# ModelManager/JunShiManager/京城/GM buff 均为运行时对象不落盘。故本档求值恒
# 0/False，与原版行为一致；结构已完整实装，持卡档自动生效。


def _card_cfg_row(ctype):
    return (_load("cd_card__cfg") or {}).get(str(ctype))


def _cards_in_use(deep):
    cm = deep.get("cardManager") or {}
    return [c for c in (cm.get("carddatas") or [])
            if isinstance(c, dict) and c.get("isUsingCard")]


def _card_huihe(deep, ctype):
    """cdr4.getCardHuiHeByType：uim.cardHuiHeKeyType[type]（键 str 化）。"""
    uim = deep.get("UserInfoManager") or {}
    m = uim.get("cardHuiHeKeyType") or {}
    return _num(m.get(str(ctype), m.get(ctype)))


def _set_card_huihe(deep, ctype, v=None, is_add=True):
    """cdr4.setCardHuiHeByType：v 缺省取 1（原版默认一回）；is_add=累加。"""
    uim = deep.setdefault("UserInfoManager", {})
    m = uim.setdefault("cardHuiHeKeyType", {})
    key = str(ctype)
    cur = _num(m.get(key))
    if v is None:
        v = 1
    m[key] = cur + v if is_add else v
    return m[key]


def _other_buff_effect(deep, ctype, ctx=None):
    """otherBuffEffect：运行时 buff 聚合（ModelManager/JunShiManager/京城/G_Global）。
    旧实现恒空是错误口径；现交给 card_effects_aggregation.other_buff_entries。"""
    try:
        from card_effects_aggregation import other_buff_entries
        out = other_buff_entries(deep, ctype, ctx)
    except Exception:
        out = []
    return [list(e) if isinstance(e, (list, tuple)) else e for e in (out or [])]


def _card_other_attr_entries(deep, ctype, factor_attr=None):
    """getOtherAttrByType 的条目收集：在持卡 table.otherAttr 中首列==ctype 的
    条目；888 前缀条目是剧本限定（jubenId 不匹配跳过，命中剥掉前两列）。"""
    entries = []
    juben_id = (deep.get("UserInfoManager") or {}).get("jubenId")
    for card in _cards_in_use(deep):
        row = card.get("table") or {}
        for ent in row.get("otherAttr") or []:
            if not isinstance(ent, (list, tuple)) or not ent:
                continue
            ent = list(ent)
            if ent[0] == 888:
                if len(ent) < 3 or ent[1] != juben_id:
                    continue
                ent = ent[2:]
            if ent and ent[0] == ctype:
                entries.append(ent)
    entries.extend(_other_buff_effect(deep, ctype))
    return entries


def _combine_card_entries(deep, entries, ctype, factor_attr=None):
    """combineTypeFunc：逐条 getZengQiangCardResult（增强卡判定依赖运行时
    isTargetCardUse，离线按恒等处理，注明）→ 多于一条按 cfg.combine 合并
    （mode 0=add 自 start 起逐项加；否则 link 自 start 起拼接）。"""
    rows = [e for e in entries if e]
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]
    cfg = _card_cfg_row(ctype) or {}
    rule = cfg.get("combine") or []
    mode = rule[0] if rule else 0
    start = _num(rule[1], 1) if len(rule) > 1 else 1
    base = list(rows[0])
    for r in rows[1:]:
        if mode == 0:
            for i in range(start, min(len(base), len(r))):
                if isinstance(base[i], (int, float)) and not isinstance(base[i], bool) \
                        and isinstance(r[i], (int, float)) and not isinstance(r[i], bool):
                    base[i] = base[i] + r[i]
        else:
            base = base + r[start:]
    return base


def _card_apply(deep, ctype, mode, factor_attr=None, ctx=None):
    """cardToOtherAttrUpdate 全链 → 真实卡效模块（card_effects.apply）。
    未覆盖的效果不再静默 0：显式记入 mechanism_reports，保持管线可继续。"""
    import card_effects as _ce
    from cardfx_production import attach_production_ctx
    context = ctx if isinstance(ctx, dict) else {}
    context.setdefault('rng', _rng_static)
    context.setdefault('create_role', _create_role)
    attach_production_ctx(deep, context)
    try:
        return _ce.apply(deep, ctype, params=mode, factor=factor_attr, ctx=context)
    except _ce.UnsupportedCardEffect as ex:
        _mechanism_report(context, 'card_effect', [ctype, mode],
                          {'handled': False, 'ok': False, 'status': 'unsupported',
                           'reason': str(ex)})
        return 0


def _fx_note(deep, kind, **kw):
    rec = {"kind": kind}
    rec.update(kw)
    deep.setdefault("cardFxNotes", []).append(rec)


def _fx_juexing(ctype):
    """setJueXingEffect 一族：登记觉醒/技能效果。离线落 cardFxNotes
    （数值语义在战斗/计策系统，本档无从复刻，如实记录）。"""
    def fn(e, t, a, deep, ctx):
        _fx_note(deep, "juexing", type=ctype, mode=t)
        return None
    return fn


def _fx_identity(e, t, a, deep, ctx):
    """1129/965/964/963/967/968/1474：return e[0]（值提供型，cardFlag 比较用）。"""
    return e[0] if e else 0


def _fx_649(e, t, a, deep, ctx):
    if t is None:
        return 0
    if t == "cardFlag":
        return compare(_card_huihe(deep, 649),
                       _num(e[1], 1) if len(e) > 1 else 1, _num(e[0], 0))
    if t == "success":
        n = _num(e[0], 0) if e else 0
        dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
        for _ in range(n):
            fzi = [r for r in dm if isinstance(r, dict) and r.get("type") == 2]
            if not fzi:
                break
            pick = fzi[_rng_static.randrange(len(fzi))]
            dm.remove(pick)
            _fx_note(deep, "delete_feizi", id=pick.get("id"), name=pick.get("name"))
        _set_card_huihe(deep, 649)
        return None
    # 迁都 UI 流（四时捺钵选新都）：离线记录 UI 请求
    _fx_note(deep, "wants_ui", ui="MapUI", tag="cardEffect",
             text="四时捺钵\n请选择新首都")
    return None


def _fx_558(e, t, a, deep, ctx):
    if t == "cardFlag":
        return compare(_card_huihe(deep, 558),
                       _num(e[1], 1) if len(e) > 1 else 1, _num(e[0], 0))
    if t == "success":
        _set_card_huihe(deep, 558)
    return None


def _fx_899(e, t, a, deep, ctx):
    if t is None:
        return 0
    if t == "cardFlag":
        return _card_huihe(deep, 899) > 0
    if t == "huihe":
        _set_card_huihe(deep, 899, -1, is_add=True)
    elif t == "success":
        _set_card_huihe(deep, 899, _num(e[0], 0) if e else 0, is_add=False)
    return None


def _fx_903(e, t, a, deep, ctx):
    if not e:
        return 0
    if e[0] == 2:
        if t == "cardFlag":
            return 1
        _fx_note(deep, "fight_goods_card", mode=t)
        return None
    if t == "cardFlag":
        return _card_huihe(deep, 903)
    if t == "success":
        _set_card_huihe(deep, 903)
    else:
        _fx_note(deep, "fight_goods_card", mode=t)
    return None


def _fx_297(e, t, a, deep, ctx):
    if t == "cardFlag":
        return _card_huihe(deep, 297)
    if t == "success":
        _set_card_huihe(deep, 297)
        uim = deep.setdefault("UserInfoManager", {})
        if e:
            uim["huangwei"] = _num(e[0], uim.get("huangwei"))
        if len(e) > 1:
            uim["daode"] = _num(e[1], uim.get("daode"))
        dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []
        taihou = next((r for r in dm if isinstance(r, dict)
                       and _num(r.get("type")) in (11, 12)), None)
        if taihou is not None:
            px = taihou.get("paixi")
            for r in dm:
                if isinstance(r, dict) and _num(r.get("type")) == 1 \
                        and _num(r.get("guanzhi")) > 2:
                    r["paixi"] = px
        _fx_note(deep, "juexing", type=297)
    return 0


def _fx_298(e, t, a, deep, ctx):
    if t == "cardFlag":
        return _card_huihe(deep, 298)
    if t == "success":
        _set_card_huihe(deep, 298)
        uim = deep.setdefault("UserInfoManager", {})
        uim["daode"] = _num(uim.get("daode")) + (_num(e[0], 0) if e else 0)
        _fx_note(deep, "juexing", type=298)
    return 0


def _fx_299(e, t, a, deep, ctx):
    # t instanceof Role 的分支属战斗上下文，离线无 → 按 0
    if t == "cardFlag":
        return _card_huihe(deep, 299)
    if t == "success":
        uim = deep.setdefault("UserInfoManager", {})
        _set_card_huihe(deep, 299, _num(uim.get("huihe")), is_add=False)
        if e:
            uim["huangwei"] = _num(e[0], uim.get("huangwei"))
        if len(e) > 1 and e[1] not in (None, -1):
            r = _create_role(deep, 1, mingren_id=e[1])   # CHENG_ZI+名人气
            _fx_note(deep, "juexing", type=299, role=r.get("id"))
        return 1
    return 0


def _fx_962(e, t, a, deep, ctx):
    """createMingRenRole(臣子)+属性对：原口径 cardFlag 也会先造人（如实保留）；
    e 不足四元 → 返回 0。三元组 [attr, val, is_abs]。"""
    if t is None:
        return 0
    r = _create_role(deep, 1)
    if len(e) < 4:
        return 0
    for i in range(0, len(e) - 2, 3):
        k = e[i]
        if not isinstance(k, str):
            continue
        if e[i + 2] == 1:
            r[k] = e[i + 1]
        else:
            r[k] = _num(r.get(k)) + _num(e[i + 1])
    return None


def _fx_1203(e, t, a, deep, ctx):
    r = _create_role(deep, 2)          # FEI_ZI + 名人
    r["type"] = 194                    # ROLE_TYPE.CHONG_FEI
    _fx_note(deep, "chongfei", id=r.get("id"), name=r.get("name"))
    return None


def _fx_843(e, t, a, deep, ctx):
    if t is None:
        return 0
    for gid in e:
        _fx_note(deep, "create_guanzhi", id=gid)
    return None


def _fx_218(e, t, a, deep, ctx):
    uim = deep.get("UserInfoManager") or {}
    months = [_num(x, -9999) for x in e]
    if t is not None and _num(uim.get("month"), -9998) in months:
        _fx_note(deep, "wants_ui", ui="MapUI", tag="cardEffect",
                 text="四时捺钵\n请选择新首都", cb="qianDuXunYouFunc")
        return 1
    return None


# setJueXingEffect 一族（~85 个）：登记型效果，统一 _fx_juexing
_JUEXING_TYPES = (
    782, 794, 1098, 1192, 467, 774, 800, 983, 1019, 1080, 1176, 1289, 465,
    559, 560, 562, 476, 477, 565, 572, 627, 625, 650, 656, 657, 693, 703,
    708, 709, 850, 851, 840, 878, 972, 1012, 1054, 1109, 1081, 1092, 1200,
    1201, 1233, 1266, 1312, 1322, 1328, 1508, 1510, 1478, 1517, 1520, 1518,
    1515, 1572, 1584, 1585, 1597, 1617, 1626, 1627, 1632, 1801, 1769, 1775,
    1776, 1874, 1886, 1885, 1992, 1980, 1956, 2008, 2018, 2051, 2106, 2107,
    2114, 2115, 2150, 2151, 2162, 2181,
)

_CARD_EFFECT_FUNCS = {t: _fx_juexing(t) for t in _JUEXING_TYPES}
_CARD_EFFECT_FUNCS.update({
    1129: _fx_identity, 965: _fx_identity, 964: _fx_identity,
    963: _fx_identity, 967: _fx_identity, 968: _fx_identity,
    1474: _fx_identity,
    962: _fx_962, 649: _fx_649, 558: _fx_558, 899: _fx_899,
    903: _fx_903, 297: _fx_297, 298: _fx_298, 299: _fx_299,
    1203: _fx_1203, 843: _fx_843, 218: _fx_218,
})
