# -*- coding: utf-8 -*-
"""history_store.py —— 对话史落盘（P2 续）

解决什么
--------
进程内 `Agent.history` 是**本轮上下文**（注入时还被裁到 6 条）；
同一个角色昨天聊过什么、上上轮说过什么，重启或裁剪后就没了。
本模块把每轮精简落盘，供跨会话召回「上次你与我说…」。

与既有模块的分工
----------------
  Agent.history          本轮对话原文（给 LLM 看，会被裁剪）
  history_store（本模块）长期对话史（落盘，按角色召回）
  court_memory.py        御笔准驳流水（阁臣旧账，全局口径）
  memory.py              关系网（只读存档）

落盘约定（严格照 court_memory.py）
----------------------------------
  位置   YZG2_ROOT/memory/dialogue.jsonl（一行一轮，追加写）
  锁     threading.Lock 保护写
  朝代章 `dy` = 国号|皇帝姓名 —— 换档后旧史不串新朝（与 court_memory 同口径）
  只读失败不抛错，返回空

精简策略（防膨胀）
------------------
  每行只存：t / dy / role / q / a（正文各截断到 MAX_TEXT 字）
  单角色保留最近 KEEP_PER_ROLE 轮，超出按角色裁剪重写
  文件超过 MAX_LINES 行则整体压缩一次
"""
from __future__ import annotations

import json
import os
import threading
import time

ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
MEM_DIR = os.environ.get("YZG2_MEM_DIR") or os.path.join(ROOT, "memory")
STORE = os.path.join(MEM_DIR, "dialogue.jsonl")

_LOCK = threading.Lock()

MAX_TEXT = 160          # 单条正文最大字数
KEEP_PER_ROLE = 60      # 单角色保留轮数
MAX_LINES = 4000        # 文件最大行数，超出触发压缩


# ============================================================
# 朝代章（与 court_memory 同口径）
# ============================================================

def save_scope(deep: dict | None = None, source: str | None = None) -> str | None:
    """Stable save identity independent of revision; protects dialogue history across slots."""
    try:
        source = str(source or (deep or {}).get("_save_source") or "")
        prefix = "save_store:"
        if source.startswith(prefix):
            slot = source[len(prefix):].split("@rev", 1)[0]
            return slot or None
        from save_store import active_slot, DEFAULT_SLOT
        slot = active_slot() or DEFAULT_SLOT
        return str(slot) if slot else None
    except Exception:
        return None


def _dynasty(deep: dict | None = None) -> str | None:
    """当前朝代钥匙：国号|皇帝姓名。

    deep=None → **自动取存档**（保证调用方不传也能分朝，与 court_memory 同口径）；
    deep=False → 显式不分朝（测试/特殊场景用哨兵）；
    坏 deep / 取不到 → None（退全量口径）。
    """
    if deep is False:            # 哨兵：明确不要朝代章
        return None
    try:
        if deep is None:
            import make_brief
            deep, _src = make_brief.deep_state()
        uim = (deep or {}).get("UserInfoManager")
        if not isinstance(uim, dict):
            return None
        guo = uim.get("guohao") or ""
        emp = (uim.get("xing") or "") + (uim.get("name") or "")
        return f"{guo}|{emp}" if (guo or emp) else None
    except Exception:
        return None


# ============================================================
# 写入
# ============================================================

def _clip(s, n: int = MAX_TEXT) -> str:
    s = (s or "").strip().replace("\n", " ")
    return s[:n] + ("…" if len(s) > n else "")


def record(role: str, question: str, reply: str,
           deep: dict | None = None, enabled: bool = True,
           scope: str | None = None, observation: dict | None = None) -> bool:
    """记一轮对话。失败返回 False（绝不抛错，不影响对话主流程）。

    ⚠️ 环境变量 `YZG2_NO_HISTORY=1` 可全局关闭落盘（测试/压测用，防污染生产档）。
    """
    if not enabled or not role:
        return False
    if os.environ.get("YZG2_NO_HISTORY") in ("1", "true", "True"):
        return False
    try:
        os.makedirs(MEM_DIR, exist_ok=True)
        row = {"t": time.time(), "role": str(role),
               "q": _clip(question), "a": _clip(reply)}
        if observation is not None:
            row["observation"] = observation
        dy = _dynasty(deep)
        if dy:
            row["dy"] = dy
        scope = scope if scope is not None else save_scope(deep)
        if scope:
            row["scope"] = str(scope)
        with _LOCK:
            with open(STORE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


# ============================================================
# 读取
# ============================================================

def _read_all() -> list[dict]:
    """读全量（失败返回 []）。"""
    try:
        if not os.path.isfile(STORE):
            return []
        out = []
        with open(STORE, encoding="utf-8", errors="ignore") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    if isinstance(r, dict) and r.get("role"):
                        out.append(r)
                except Exception:
                    continue
        return out
    except Exception:
        return []


def _filter(rows: list[dict], role: str | None = None,
            dy: str | None = None, deep: dict | None = None,
            scope: str | None = None) -> list[dict]:
    """按真人 / 朝代 / 存档槽过滤；指定槽后只读明确属于本槽的记录。"""
    if dy is None and deep is not None:
        dy = _dynasty(deep)
    if scope is None and deep is not None:
        scope = save_scope(deep)
    out = rows
    if role:
        out = [r for r in out if r.get("role") == role]
    if dy:
        out = [r for r in out if r.get("dy") in (None, dy)]
    if scope:
        out = [r for r in out if r.get("scope") == scope]
    return out


def recent(role: str, k: int = 3, deep: dict | None = None,
           scope: str | None = None) -> list[dict]:
    """该角色最近 k 轮（时间正序）。"""
    rows = _filter(_read_all(), role=role, deep=deep, scope=scope)
    rows.sort(key=lambda r: r.get("t") or 0)
    return rows[-max(k, 0):] if k else []


def search(role: str, keywords: list[str], k: int = 3,
           deep: dict | None = None, scope: str | None = None) -> list[dict]:
    """按关键词在问题+回答里检索该角色的历史（新→旧），取 k 条。"""
    if not keywords:
        return []
    rows = _filter(_read_all(), role=role, deep=deep, scope=scope)
    hits = []
    for r in reversed(rows):          # 新的优先
        blob = f"{r.get('q','')}{r.get('a','')}"
        if any(kw and kw in blob for kw in keywords):
            hits.append(r)
            if len(hits) >= k:
                break
    return hits


def recall_line(role: str, query: str = "", k: int = 2,
                deep: dict | None = None, budget: int = 140,
                scope: str | None = None) -> str:
    """召回一段「上次你说过…」文本（预算内）。无记录返回空串。

    有问句 → 先按关键词搜（问句 2-4 字片段），搜不到退最近 k 轮；
    无问句 → 直接给最近 k 轮。
    """
    if not role:
        return ""
    if query:
        toks = [s for s in _tokens(query) if len(s) >= 2]
        # 只拿较长的片段当关键词，避免噪音命中
        cand = sorted({t for t in toks if len(t) >= 2}, key=len, reverse=True)[:8]
        rows = search(role, cand, k=k, deep=deep, scope=scope)
        if not rows:
            rows = recent(role, k=k, deep=deep, scope=scope)
    else:
        rows = recent(role, k=k, deep=deep, scope=scope)
    if not rows:
        return ""
    # 统一「最近在前」：先说上次，再说更早
    rows = sorted(rows, key=lambda r: r.get("t") or 0, reverse=True)
    out = []
    used = 0
    for r in rows:
        when = time.strftime("%m-%d", time.localtime(r.get("t") or 0))
        seg = f"（{when}）陛下曾问「{_clip(r.get('q'), 30)}」"
        if used + len(seg) > budget:
            break
        out.append(seg)
        used += len(seg)
    return "；".join(out) + "。" if out else ""


def _tokens(text: str) -> set[str]:
    """中文 2-4 字片段（与 memory.py 同口径）。"""
    import re
    toks = set()
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                toks.add(seg[i:i + n])
    return toks


# ============================================================
# 维护
# ============================================================

def count(role: str | None = None, deep: dict | None = None,
          scope: str | None = None) -> int:
    rows = _filter(_read_all(), role=role, deep=deep, scope=scope)
    return len(rows)


def prune(deep: dict | None = None) -> dict:
    """裁剪：单角色只留最近 KEEP_PER_ROLE 轮；文件超 MAX_LINES 则整体压缩。

    返回 {"原行数", "现行数", "删除"}。
    """
    rows = _read_all()
    before = len(rows)
    if not rows:
        return {"原行数": 0, "现行数": 0, "删除": 0}

    # 各存档槽与朝代角色分别保留，避免一个槽的聊天挤掉另一个槽。
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r.get("scope"), r.get("dy"), r.get("role")), []).append(r)
    keep = []
    for key, grp in groups.items():
        grp.sort(key=lambda r: r.get("t") or 0)
        keep.extend(grp[-KEEP_PER_ROLE:])
    keep.sort(key=lambda r: r.get("t") or 0)
    # 文件级兜底
    if len(keep) > MAX_LINES:
        keep = keep[-MAX_LINES:]

    try:
        with _LOCK:
            tmp = STORE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in keep:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, STORE)
    except Exception as e:
        return {"原行数": before, "现行数": before, "删除": 0, "错误": str(e)[:60]}
    return {"原行数": before, "现行数": len(keep), "删除": before - len(keep)}


def clear(role: str | None = None, deep: dict | None = None) -> int:
    """清除对话史（指定角色或全部）。返回删除条数。"""
    rows = _read_all()
    if role or deep:
        drop = set(id(r) for r in _filter(rows, role=role, deep=deep))
        keep = [r for r in rows if id(r) not in drop]
    else:
        keep = []
    removed = len(rows) - len(keep)
    try:
        with _LOCK:
            tmp = STORE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in keep:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, STORE)
    except Exception:
        return 0
    return removed


# ============================================================
# 与 runtime 的接口
# ============================================================

def recall_for(role: str, query: str = "", k: int = 2,
               deep: dict | None = None, budget: int = 140,
               scope: str | None = None) -> dict:
    """runtime._recall 用的入口：返回 {"对话史": "…"} 或 {}。"""
    line = recall_line(role, query, k=k, deep=deep, budget=budget, scope=scope)
    return {"对话史": line} if line else {}


# ============================================================
# 自检（离线，用临时目录，不碰真实记忆档）
# ============================================================

if __name__ == "__main__":
    import tempfile

    print("=" * 68)
    print("history_store.py 自检（离线，临时目录）")
    print("=" * 68)

    tmp = tempfile.mkdtemp(prefix="yzg2_hist_")
    MEM_DIR = tmp
    STORE = os.path.join(tmp, "dialogue.jsonl")
    globals()["MEM_DIR"] = MEM_DIR
    globals()["STORE"] = STORE

    print(f"临时档：{STORE}")

    # 写入
    n = 0
    for i in range(5):
        if record("role:2", f"第{i}问：爱妃可好？", f"第{i}答：臣妾安好。", enabled=True):
            n += 1
    record("role:32", "掌印何在？", "奴婢在。")
    print(f"\n[1] 写入 {n} + 1 条 → 落盘 {count()} 条")
    assert count() == 6, count()

    # 最近
    print("\n[2] 最近 2 轮（role:2）：")
    for r in recent("role:2", 2):
        print(f"   {r['q'][:20]} → {r['a'][:20]}")

    # 召回（有问句，关键词命中）
    line = recall_line("role:2", "爱妃可好？")
    print(f"\n[3] 关键词召回：{line}")

    # 召回（无问句 → 最近）
    line2 = recall_line("role:2", "")
    print(f"[4] 无问句召回：{line2}")

    # 角色隔离
    print(f"\n[5] 角色隔离：role:32 只看到自己 → {recall_line('role:32', '')}")
    assert "臣妾" not in recall_line("role:32", "")

    # 裁剪
    for i in range(100):
        record("role:2", f"灌水{i}", f"应答{i}")
    before = count()
    info = prune()
    print(f"\n[6] 裁剪：{before} → {info['现行数']}（删 {info['删除']}）")

    # 清除
    removed = clear("role:32")
    print(f"[7] 清除 role:32：删 {removed} 条 → 剩 {count()}")

    # 降级
    globals()["STORE"] = os.path.join(tmp, "不存在的目录", "x.jsonl")
    print(f"[8] 坏路径：recent={recent('role:2')}  record={record('r','q','a')}")
    print(f"     recall_line={recall_line('role:2','')!r}（应为空，不抛错）")

    print("\n自检通过 [OK]")
