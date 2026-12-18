# -*- coding: utf-8 -*-
"""memory.py —— 记忆系统（P2）

分阶段交付：**本阶段只做「关系网」**（只读存档，不落盘）。
对话史/君臣旧账 留待验证效果后再决定是否投入。

---- 关系网四源 ----

  1. 派系归属   `paixi`(0/1/2 → 南山/东海/西湖) + `paixi_diwei`(1中/2高/3首领)
                + `paixi_qingmidu`[3]（对三派亲疏）
                覆盖：paixi 400/402，qingmidu 83 人
  2. 与陛下     `chongai`(宠爱 0~492) / `zhenxin`(真心 0~76) / `qinmi`(亲密 0~100)
                覆盖：chongai 123 人 / zhenxin 96 人
  3. 人际关系   `renjiRelation`：[{id, name, friendValue(-97~118), weifen}]
                覆盖：14 人（后宫为主）——**唯一带正负号的真实关系**
  4. 亲族       `zinv`(子女) / `fuqin`+`muqin`(父母) / `qinqi_ids`(亲戚)
                覆盖：zinv 87 人

---- 设计原则（沿四条工程原则）----

- **只读**：数据全部来自存档，不生成、不推测、不落盘
- **召回打分**：不是把关系全塞进 prompt，按「相关性 × 强度」取 top-k
- **预算内**：输出控制在一小段文本（默认 ≤ 300 字），防 token 膨胀
- **可降级**：任何字段缺失/异常都不抛错，取不到就不给

召回打分口径
------------
  相关性 relevance：问句里出现的人名/派系名/亲属称 → 命中加分
  强度   strength ：关系数值的绝对值（friendValue 取 |v|）
  分值 = relevance*10 + strength  → 取 top-k

用法
----
    from yzg2_agent.memory import relations_of, recall
    rel = relations_of(row, deep)        # 该角色的关系网（结构化）
    ctx = recall("朕听说丞相与南山走得近？", row, deep)   # 按问句召回
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import make_brief                      # noqa: E402


# ============================================================
# 常量
# ============================================================

FACTION_NAMES = ("南山", "东海", "西湖")      # paixi 0/1/2
DIWEI_NAMES = {1: "中人", 2: "高位", 3: "首领"}
DIWEI_NAMES_SHORT = {1: "寻常", 2: "颇有分量", 3: "为首"}

# 亲疏分档（qingmidu / chongai / zhenxin 的口径）
CLOSE_TH = 40        # ≥ 亲近
WARM_TH = 20         # ≥ 尚可
COLD_TH = 10         # ≤ 疏淡

# friendValue 分档（可负）
FRIEND_CLOSE = 40
FRIEND_WARM = 10
FRIEND_COLD = -10
FRIEND_ENEMY = -40

DEFAULT_BUDGET = 300     # 召回文本字符上限


# ============================================================
# 结构化关系网
# ============================================================

@dataclass
class Relations:
    """一个角色的关系网。"""
    派系: str = ""                 # 南山/东海/西湖
    派系地位: str = ""
    派对三派: list = field(default_factory=list)   # [(派名, 值, 档)]
    宠爱: int | None = None        # 对陛下的宠爱值
    真心: int | None = None
    亲密: int | None = None
    人际: list = field(default_factory=list)       # [(姓名, 值, 档)]
    子女: list = field(default_factory=list)       # [姓名]
    父母: list = field(default_factory=list)       # [描述]
    亲戚数: int = 0
    同胞: list = field(default_factory=list)       # [姓名]（同父或同母，反查全册）

    def is_empty(self) -> bool:
        return not any((self.派系, self.派对三派, self.人际,
                        self.子女, self.父母, self.同胞,
                        self.宠爱 is not None, self.真心 is not None,
                        self.亲密 is not None))

    def to_dict(self) -> dict:
        d = {}
        if self.派系:
            d["派系"] = self.派系
        if self.派系地位:
            d["派系地位"] = self.派系地位
        if self.派对三派:
            d["对三派亲疏"] = {n: v for n, v, _ in self.派对三派}
        if self.宠爱 is not None:
            d["陛下宠爱"] = self.宠爱
        if self.真心 is not None:
            d["对陛下真心"] = self.真心
        if self.亲密 is not None:
            d["亲密"] = self.亲密
        if self.人际:
            d["人际"] = {n: v for n, v, _ in self.人际}
        if self.子女:
            d["子女"] = list(self.子女)
        if self.父母:
            d["父母"] = list(self.父母)
        return d


def _tier(v: int, close=CLOSE_TH, warm=WARM_TH, cold=COLD_TH) -> str:
    """正向数值分档。"""
    if v >= close:
        return "亲近"
    if v >= warm:
        return "尚可"
    if v <= cold:
        return "疏淡"
    return "平平"


def _tier_signed(v: int) -> str:
    """带符号数值分档（friendValue 可负）。"""
    if v >= FRIEND_CLOSE:
        return "交好"
    if v >= FRIEND_WARM:
        return "友善"
    if v <= FRIEND_ENEMY:
        return "敌对"
    if v <= FRIEND_COLD:
        return "不和"
    return "泛泛"


def _father_office(row: dict, deep: dict | None) -> str:
    """父亲的**真实**官职：优先按 shengfu_id 查在册之父，查不到再退脏字段。

    存档 `fuqinzhiwu` 实测不可信（18 人的父亲被标成「皇帝」），
    而 shengfu_id 指向的那一行有现成的 guanzhi/zhiwu，口径与名册一致。
    """
    sf = row.get("shengfu_id")
    if isinstance(deep, dict) and sf not in (None, -1, 0, ""):
        for x in (((deep.get("roleManagr") or {}).get("dataMap")) or []):
            if isinstance(x, dict) and x.get("id") == sf:
                gz = x.get("guanzhi")
                if gz:
                    try:
                        from .persona import office_name as _on
                        oname, _ = _on(x.get("type"), gz)
                    except Exception:
                        oname = ""
                    if oname and oname != "赋闲":
                        return oname
                return x.get("zhiwu") or ""
    return row.get("fuqinzhiwu") or ""


def relations_of(row: dict, deep: dict | None = None) -> Relations:
    """角色行 → 关系网（缺字段自动降级，绝不抛错）。"""
    r = Relations()
    if not isinstance(row, dict):
        return r

    # ---- 1. 派系 ----
    px = row.get("paixi")
    if isinstance(px, int) and not isinstance(px, bool) and 0 <= px < len(FACTION_NAMES):
        r.派系 = FACTION_NAMES[px]
    dw = row.get("paixi_diwei")
    if isinstance(dw, int) and dw in DIWEI_NAMES_SHORT:
        r.派系地位 = DIWEI_NAMES_SHORT[dw]

    qm = row.get("paixi_qingmidu")
    if isinstance(qm, list):
        for i, v in enumerate(qm[:3]):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                r.派对三派.append((FACTION_NAMES[i], int(v), _tier(int(v))))

    # ---- 2. 与陛下 ----
    for f, attr in (("chongai", "宠爱"), ("zhenxin", "真心"), ("qinmi", "亲密")):
        v = row.get(f)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            setattr(r, attr, int(v))

    # ---- 3. 人际关系 ----
    for x in (row.get("renjiRelation") or []):
        if not isinstance(x, dict):
            continue
        nm, fv = x.get("name"), x.get("friendValue")
        if nm and isinstance(fv, (int, float)) and not isinstance(fv, bool):
            r.人际.append((str(nm), int(fv), _tier_signed(int(fv))))

    # ---- 4. 亲族 ----
    for z in (row.get("zinv") or []):
        if isinstance(z, dict):
            nm = z.get("10") or z.get("name")
            if nm:
                r.子女.append(str(nm))
    for f, label in (("fuqin", "父"), ("muqin", "母")):
        v = row.get(f)
        if v:
            zw = None
            if f == "fuqin":
                # ⚠️ 存档 `fuqinzhiwu` 是脏的：实测 18 人写着「皇帝」，
                #    而其在册之父（shengfu_id）其实是太常寺卿/武官等。
                #    故优先用 shengfu_id 现查真实官职，脏字段只作兜底。
                zw = _father_office(row, deep) or None
            # 措辞：只述名与官，不涉生死（存档无此信息）
            r.父母.append(f"{label}亲{v}" + (f"（{zw}）" if zw else ""))
    qq = row.get("qinqi_ids")
    if isinstance(qq, list):
        r.亲戚数 = len(qq)

    # ---- 5. 同胞（同父或同母，须反查全册） ----
    # 存档只在本人行记「父/母姓名」，没有「兄弟」字段；同族关系必须
    # 扫全册找同一父名/母名的人。实测：不反查时模型只能答
    # 「名册无亲族栏位，臣不知」，同族认知完全缺失。
    if isinstance(deep, dict):
        me_id = row.get("id")
        me_name = row.get("name")
        f_name, m_name = row.get("fuqin"), row.get("muqin")
        rows = [x for x in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
                if isinstance(x, dict) and x.get("id") != me_id]
        sib = []
        for x in rows:
            if not x.get("name") or x.get("name") == me_name:
                continue
            if (f_name and x.get("fuqin") == f_name) or \
               (m_name and x.get("muqin") == m_name):
                sib.append(str(x["name"]))
        r.同胞 = sib[:10]

    return r


# ============================================================
# 召回打分
# ============================================================

def _query_tokens(text: str) -> set[str]:
    """从问句里抽「可能指人的词」：中文 2-4 字连续片段。"""
    t = text or ""
    toks = set()
    # 连续中文串切 2~4 字窗
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", t):
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                toks.add(seg[i:i + n])
    return toks


def _relevance(text_tokens: set[str], *names: str) -> int:
    """命中的相关度：名字越完整命中，分越高。"""
    best = 0
    for nm in names:
        if not nm:
            continue
        if nm in text_tokens:
            best = max(best, len(nm))
        else:
            # 部分命中（2 字以上）
            for t in text_tokens:
                if len(t) >= 2 and (t in nm or nm in t):
                    best = max(best, 1)
    return best


def _keyword_hit(query: str, *keys: str) -> bool:
    """单字/短词直接子串匹配（问句分词只出 2-4 字窗，「族」「亲」会漏）。"""
    q = query or ""
    return any(k and k in q for k in keys)


@dataclass
class Item:
    """一条召回记忆。"""
    文本: str
    分值: int
    类: str


def recall_items(query: str, row: dict, deep: dict | None = None,
                 top: int = 6) -> list[Item]:
    """按问句召回关系条目（已打分排序）。

    打分口径（修正版）：**相关性优先** —— 问句里提到的人/派系/话题才进前排；
    相关为 0 的条目只有「无关条目不足 top 条」时才补位（兜底）。
    同类条目**聚合**（子女合成一条），避免多条同义挤占预算。
    """
    rel = relations_of(row, deep)
    toks = _query_tokens(query)
    items: list[Item] = []

    # ---- 派系归属 ----
    if rel.派系:
        s = _relevance(toks, rel.派系, "派", "党", "党争")
        txt = f"你属{rel.派系}一派" + (f"，在派中{rel.派系地位}" if rel.派系地位 else "")
        items.append(Item(txt, s * 100 + 1, "派系"))

    # ---- 对三派亲疏（聚合成一条）----
    if rel.派对三派:
        hit = sum(_relevance(toks, n, "派", "党") for n, _, _ in rel.派对三派)
        parts = "、".join(f"{n}{v}({t})" for n, v, t in rel.派对三派)
        items.append(Item("你对三派亲疏：" + parts, hit * 100 + 2, "派系"))

    # ---- 与陛下（聚合成一条）----
    seg = []
    hit = _relevance(toks, "陛下", "皇上", "圣恩", "真心", "宠爱", "亲密")
    if rel.宠爱 is not None:
        seg.append(f"陛下对你宠爱{rel.宠爱}（{_tier(rel.宠爱)}）")
    if rel.真心 is not None:
        seg.append(f"你对陛下真心{rel.真心}")
    if rel.亲密 is not None:
        seg.append(f"你与陛下亲密{rel.亲密}")
    if seg:
        items.append(Item("；".join(seg), hit * 100 + 3, "陛下"))

    # ---- 人际（交好/敌对分开聚合）----
    if rel.人际:
        good = [(n, v) for n, v, t in rel.人际 if v > 0]
        bad = [(n, v) for n, v, t in rel.人际 if v < 0]
        good.sort(key=lambda x: -x[1])
        bad.sort(key=lambda x: x[1])

        # 逐人条目（被点名时才高相关）
        for nm, v, tier in rel.人际:
            s = _relevance(toks, nm)
            if s:                       # 只在被提及时单独列
                items.append(Item(f"你与{nm}：{tier}({v:+d})", s * 100 + min(abs(v), 99), "人际"))
        # 聚合条目：问「人际话题」时命中（姊妹/同僚/相处/关系/交情/人际/往来…）
        topic = _relevance(toks, "人际", "关系", "交情", "相处", "往来",
                           "姊妹", "姐妹", "同僚", "同党", "结党", "朋党",
                           "交往", "亲疏", "恩怨", "敌友")
        if good:
            items.append(Item("你与" + "、".join(f"{n}({v:+d})" for n, v in good[:5]) + "交好",
                              topic * 100 + 10 + len(good), "人际"))
        if bad:
            items.append(Item("你与" + "、".join(f"{n}({v:+d})" for n, v in bad[:5]) + "不睦",
                              topic * 100 + 10 + len(bad), "人际"))

    # ---- 子女（聚合一条）----
    if rel.子女:
        s = _relevance(toks, "子", "女", "孩", "儿", "育", "嗣",
                       "家有", "家里", "家中", "亲人", "骨肉")
        s = max(s, sum(_relevance(toks, n) for n in rel.子女[:6]))
        head = f"你育有子女{len(rel.子女)}人" if len(rel.子女) > 1 else "你的子女"
        items.append(Item(f"{head}：{'、'.join(rel.子女[:6])}", s * 100 + 4, "亲族"))

    # ---- 父母（聚合一条）----
    # ⚠️ 存档只记姓名，**不记生死**（deadMap 空、无存活字段、小传也不提）。
    #    故措辞只陈述"父亲名X"这种纯事实，不加「你的」等暗示在世的说法，
    #    也不给"在世/已故"的推断余地（实测模型会自行脑补生死）。
    if rel.父母:
        s = _relevance(toks, "父", "母", "爹", "娘", "出身", "家世",
                       "家里", "家中", "亲人", "族", "父母")
        for p in rel.父母:
            nm = p[1:].split("（")[0]
            s = max(s, _relevance(toks, nm))
        items.append(Item("；".join(rel.父母), s * 100 + 4, "亲族"))

    # ---- 同胞（同父/同母，聚合一条）----
    if rel.同胞:
        s = _relevance(toks, "兄", "弟", "姐", "妹", "兄弟", "姐妹", "同胞",
                       "一家", "家人", "家里人", "亲族", "族人", "宗族",
                       "同族", "房", "族")
        s = max(s, max((_relevance(toks, n) for n in rel.同胞[:8]), default=0))
        if _keyword_hit(query, "族", "亲", "同胞", "同房", "一家子"):
            s = max(s, 2)                     # 单字关键词兜底（分词会漏）
        items.append(Item("你的同父兄弟姊妹："
                          + "、".join(rel.同胞[:8]), s * 100 + 4, "亲族"))

    items.sort(key=lambda x: -x.分值)

    # 相关命中的排前面；命中不足 top 时**只补摘要级条目**（派系/与陛下），
    # 绝不把人际/亲族明细塞给无关问句（实测：问"国库多少银子"曾被塞满人际）。
    hit = [it for it in items if it.分值 >= 100]
    if len(hit) >= top:
        return hit[:max(top, 0)]
    brief = [it for it in items if it.分值 < 100
             and (it.类 in ("派系", "陛下") or "你与陛下" in it.文本
                  or it.文本.startswith("你属") or it.文本.startswith("你对三派"))]
    return (hit + brief)[:max(top, 0)]


def recall(query: str, row: dict, deep: dict | None = None,
           top: int = 6, budget: int = DEFAULT_BUDGET) -> str:
    """按问句召回一段关系网文本（预算内）。取不到返回空串。"""
    items = recall_items(query, row, deep, top=top)
    if not items:
        return ""
    out = []
    used = 0
    for it in items:
        if used + len(it.文本) > budget:
            break
        out.append(it.文本)
        used += len(it.文本)
    return "；".join(out) + "。" if out else ""


def relations_line(row: dict, deep: dict | None = None) -> str:
    """无条件输出的关系摘要（不按问句打分，用于兜底）。"""
    rel = relations_of(row, deep)
    parts = []
    if rel.派系:
        parts.append(f"属{rel.派系}派" + (f"（{rel.派系地位}）" if rel.派系地位 else ""))
    if rel.宠爱 is not None:
        parts.append(f"陛下宠爱{rel.宠爱}（{_tier(rel.宠爱)}）")
    if rel.真心 is not None:
        parts.append(f"真心{rel.真心}")
    if rel.人际:
        good = sorted([x for x in rel.人际 if x[1] > 0], key=lambda x: -x[1])
        bad = sorted([x for x in rel.人际 if x[1] < 0], key=lambda x: x[1])
        if good:
            parts.append("交好：" + "、".join(n for n, _, _ in good[:3]))
        if bad:
            parts.append("不睦：" + "、".join(n for n, _, _ in bad[:3]))
    if rel.子女:
        parts.append(f"子女{len(rel.子女)}人：" + "、".join(rel.子女[:3]))
    return "；".join(parts) + "。" if parts else ""


# ============================================================
# 与 runtime 的接口
# ============================================================

def recall_for(holder: dict | None, query: str = "", deep: dict | None = None,
               top: int = 6, budget: int = DEFAULT_BUDGET) -> dict:
    """runtime._recall 用的入口：返回 {"关系网": ...} 或 {}。

    有问句 → **只给打分召回文本**（已筛过、省 token、无冗余）；
    无问句 → 给一份轻量结构化摘要。
    """
    if not isinstance(holder, dict) or not holder:
        return {}
    rel = relations_of(holder, deep)
    if rel.is_empty():
        return {}

    if query:
        line = recall(query, holder, deep, top=top, budget=budget)
        if line:
            return {"关系网": line}
        # 问句与关系无关：给轻量摘要，别塞满
        brief = relations_line(holder, deep)
        return {"关系网": brief} if brief else {}
    brief = relations_line(holder, deep)
    return {"关系网": brief} if brief else {}


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    print("=" * 72)
    print("memory.py 自检（离线，读真实存档 · 关系网）")
    print("=" * 72)

    deep, src = make_brief.deep_state()
    dm = (deep.get("roleManagr") or {}).get("dataMap") or []
    rows = [r for r in dm if isinstance(r, dict) and r.get("name")]
    print(f"存档：{src} ｜ 角色 {len(rows)} 人")

    # 覆盖率
    n_px = n_rel = n_qm = n_ca = 0
    for r in rows:
        rel = relations_of(r, deep)
        if rel.派系:
            n_px += 1
        if rel.人际:
            n_rel += 1
        if rel.派对三派:
            n_qm += 1
        if rel.宠爱 is not None:
            n_ca += 1
    print(f"覆盖：派系 {n_px} ｜ 对三派亲疏 {n_qm} ｜ 人际 {n_rel} ｜ 宠爱 {n_ca}")

    print("\n[1] 关系摘要样例：")
    for want in ("潘君兰", "秦瑜煦", "李善长", "陆发", "龚肃兴"):
        r = next((x for x in rows if x.get("name") == want), None)
        if r is None:
            continue
        line = relations_line(r, deep)
        print(f"   {want:8s} → {line or '（无关系数据）'}")

    print("\n[2] 按问句召回（打分 top-k）：")
    QS = [
        ("丞相，你与南山一派走得近么？", "李善长"),
        ("爱妃，你与宫中姊妹相处如何？", "潘君兰"),
        ("皇后，你与拓跋绮关系如何？", "秦瑜煦"),
        ("陆卿，你有几个孩儿？", "陆发"),
        ("朕想知道你对朕的真心。", "潘君兰"),
    ]
    for q, want in QS:
        r = next((x for x in rows if x.get("name") == want), None)
        if r is None:
            print(f"   （找不到 {want}）")
            continue
        print(f"\n   Q: {q}")
        items = recall_items(q, r, deep)
        for it in items[:4]:
            print(f"      [{it.分值:>4}] {it.文本}")
        print(f"      → 召回文本：{recall(q, r, deep)}")

    print("\n[3] recall_for 入口：")
    r = next((x for x in rows if x.get("name") == "秦瑜煦"), None)
    print("   有问句:", json.dumps(recall_for(r, "你与潘君兰交情如何？", deep),
                                 ensure_ascii=False)[:200])
    print("   无问句:", json.dumps(recall_for(r, "", deep), ensure_ascii=False)[:200])

    print("\n[4] 降级：")
    for bad in ({}, {"name": "X"}, {"paixi": 99, "paixi_qingmidu": "abc",
                                    "renjiRelation": [None, 1], "zinv": [None]}):
        try:
            print(f"   {bad} → {relations_line(bad, deep)!r}")
        except Exception as e:
            print(f"   !! {bad} 抛错 {type(e).__name__}: {e}")

    assert n_px > 350, "派系应基本全覆盖"
    print("\n自检通过 [OK]")
