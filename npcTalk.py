# -*- coding: utf-8 -*-
"""npcTalk.py —— NPC 路人对话（原版 LuRenManager.show / getDialogueByNpcId）

原版链路（从 mirror/game/main_*.min.js 提取，非臆测）：

    npcId ──cd_npcRole.npc[npcId].duihuaIds[]──▶ 随机取一个 d
          ──cd_npcRoleDialogue.cfg[d]──▶ {name, desc, factor, once, types, ...}
          ──cd_npcRoleDialogue[<name>]──▶ 对话节点树 {content, nextID, btns, talkerId}

要点（照原版复刻）：

- `MathUtils.ArrayRandom(duihuaIds)`：**随机挑一个**，不是全跑
- `factor`：非空时要 `isTriggerActiveByParams(factor)` 通过才可用
  → 离线拿不到运行时变量，故**保留 factor 原样报出**，标记「需运行时条件」，
    由调用方决定，不擅自当作通过
- `once`：播过一次就存档（原版 saveFirst / MultiEventManager 记 cd）
- `cd_jingChengNpcDialog` 不是 NPC 对话表！它只装「游者司马氏」的评点
  （`dianping` / `score`）。NPC 对话一律走 `cd_npcRoleDialogue`。

⚠️ 对话节点里 `talkerId` = -1 表示旁白；`type` 0=普通文本，其它见原版
   MultiPeopleDialogueUI。`btns` 是玩家选项 [[文本, next 或 函数名], ...]。
   本模块原样交出，不改写、不脑补缺失分支。
"""
from __future__ import annotations

import json
import os
import random

CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

_TABLES = {}


def _load_raw(name):
    try:
        with open(os.path.join(CODE_ROOT, "tables", name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _load(name):
    if name in _TABLES:
        return _TABLES[name]
    raw = _load_raw(name)
    data = {int(k): v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
    _TABLES[name] = data
    return data


def dialogue_cfg():
    """cd_npcRoleDialogue.cfg：对话 id → {name, desc, factor, once, types, src}。"""
    return _load("cd_npcRoleDialogue__cfg.json")


def subtree(name):
    """cd_npcRoleDialogue.<name>：对话节点树。name 为空或文件缺失时返回 {}。"""
    if not name:
        return {}
    return _load("cd_npcRoleDialogue__%s.json" % name)


def npc_table():
    return _load("cd_npcRole__npc.json")


def _pick(names):
    if isinstance(names, list):
        for n in names:
            if isinstance(n, str) and n.strip():
                return n.strip()
    elif isinstance(names, str) and names.strip():
        return names.strip()
    return ""


def _i(v, default=0):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def dialogue_entry(npc_id, rng=None):
    """给一个 NPC 挑一条对话配置（原版 ArrayRandom(duihuaIds) → cfg）。

    返回 {对话id, 子表, 说明, 条件, 一次性, 已可用} 或 None。
    """
    rng = rng or random
    spec = npc_table().get(_i(npc_id)) or {}
    ids = [x for x in (spec.get("duihuaIds") or []) if isinstance(x, int)]
    if not ids:
        return None
    cfg = dialogue_cfg()
    usable = [i for i in ids if i in cfg]
    if not usable:
        return None
    d = rng.choice(usable)
    rec = cfg[d]
    factor = rec.get("factor")
    has_factor = isinstance(factor, list) and len(factor) > 0
    return {
        "对话id": d,
        "子表": rec.get("name") or "",
        "说明": rec.get("desc") or "",
        "条件": factor if has_factor else [],
        "一次性": bool(_i(rec.get("once"))),
        "已可用": not has_factor,   # 有条件的一律标「待定」，不假装满足
    }


def play(npc_id, rng=None, entry=None):
    """取一个 NPC 的对话树，按 nextID 走一条路径，产出可播报的台词序列。

    原版是玩家点击按钮驱动交互；离线给 Agent 用，取**一条可达路径**即可。
    返回 {NPC, 说明, 子表, 台词:[{序号, 说话人, 内容, 选项:[...]}], 条件, 一次性}
    """
    rng = rng or random
    spec = npc_table().get(_i(npc_id)) or {}
    npc_name = _pick(spec.get("name"))
    e = entry or dialogue_entry(npc_id, rng)
    if not e:
        return {"NPC": npc_name, "台词": [], "说明": "该 NPC 无可用对话配置"}
    nodes = subtree(e["子表"])
    if not nodes:
        return {"NPC": npc_name, "说明": e["说明"], "子表": e["子表"],
                "台词": [], "备注": "子表缺失或为空"}
    # 从最小 id 起（原版入口）沿 nextID 随机走，直到无后继或已访问
    cur = min(nodes)
    lines, seen = [], set()
    while cur in nodes and cur not in seen and len(lines) < 40:
        seen.add(cur)
        n = nodes[cur]
        content = (n.get("content") or "").strip()
        if content:
            talker = _i(n.get("talkerId"), -1)
            lines.append({
                "序号": cur,
                "说话人": "旁白" if talker == -1 else str(talker),
                "内容": content,
                "选项": [b[0] for b in (n.get("btns") or []) if isinstance(b, list) and b],
            })
        nxt = [x for x in (n.get("nextID") or []) if isinstance(x, int)]
        if not nxt:
            break
        cur = rng.choice(nxt)
    return {
        "NPC": npc_name,
        "说明": e["说明"],
        "子表": e["子表"],
        "条件": e["条件"],
        "一次性": e["一次性"],
        "台词": lines,
    }


def text_of(result):
    """把 play() 结果压成一段纯文本（给 Agent 直接引用）。"""
    if not result or not result.get("台词"):
        return ""
    head = "【%s】" % (result.get("说明") or result.get("NPC") or "路人")
    body = " ".join(x["内容"] for x in result["台词"])
    return head + body


def dialogue_coverage(deep):
    """存档里所有城中 NPC 的对话可达性体检（给观测用）。"""
    import cityevent
    npcs = npc_table()
    cfg = dialogue_cfg()
    out = {"NPC数": 0, "有对话": 0, "无配置": [], "子表缺失": [], "带条件": 0}
    seen = set()
    for g in (((deep or {}).get("EventLockMap") or {}).get("jingCheng_RoleMap") or []):
        if not isinstance(g, list):
            continue
        for x in g:
            if not isinstance(x, dict):
                continue
            nid = _i(x.get("id"))
            if nid in seen:
                continue
            seen.add(nid)
            out["NPC数"] += 1
            spec = npcs.get(nid) or {}
            ids = [i for i in (spec.get("duihuaIds") or []) if isinstance(i, int)]
            ent = [i for i in ids if i in cfg]
            if not ent:
                out["无配置"].append(_pick(spec.get("name")) or str(nid))
                continue
            out["有对话"] += 1
            for i in ent:
                rec = cfg[i]
                if isinstance(rec.get("factor"), list) and rec["factor"]:
                    out["带条件"] += 1
                nm = rec.get("name") or ""
                if nm and not subtree(nm):
                    out["子表缺失"].append("%s(%s)" % (rec.get("desc") or nm, nm))
    out["子表缺失"] = sorted(set(out["子表缺失"]))
    return out


# ============================================================
# 自检
# ============================================================

if __name__ == "__main__":
    import sys

    sys.path.insert(0, CODE_ROOT)
    import make_brief

    print("=" * 72)
    print("npcTalk.py 自检（离线，读真实存档）")
    print("=" * 72)
    deep, meta = make_brief.deep_state()
    print(f"\n存档：{meta}")

    cov = dialogue_coverage(deep)
    print(f"\n城中 NPC {cov['NPC数']} 个 ｜ 有对话配置 {cov['有对话']} ｜ 带运行时条件 {cov['带条件']}")
    print("无对话配置的:", cov["无配置"] or "无")
    print("子表缺失的:", cov["子表缺失"] or "无")

    print("\n样例对话（固定种子）：")
    rng = random.Random(20261021)
    shown = 0
    for nid in (1, 2, 4, 40, 92):
        r = play(nid, rng)
        if r.get("台词"):
            print("  id=%s %s" % (nid, text_of(r)))
            shown += 1
        if shown >= 3:
            break
    if not shown:
        print("  （未取到样例）")
