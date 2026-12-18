# -*- coding: utf-8 -*-
"""君臣往来记忆档(本项目自有地界):
- 记账 record(): 御笔准/驳时由 yzg2_agent.api 调,一笔一行落 memory/court_memory.jsonl
- 旧账 digest(): make_brief 调,近笔+本月准驳统计汇成「君臣旧账」注入简报,
  阁臣由此记得陛下批过/驳过什么,奏对能带出「上月陛下曾驳臣此议」
- 开关 autonomy()/set_autonomy(): 主动奏报拨钮状态,存 memory/court_config.json,
  御笔确认页(world_write.html)读写
- 节流 allow_dispatch(role): 主动奏报派活闸,同臣两次至少隔 minGapMin 分钟

铁律: 本模块只读写 YZG2_ROOT/memory/ 下的自家文件,不碰本工程以外的任何目录。"""
import json, math, os, re, threading, time

ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(os.path.abspath(__file__))
MEM_DIR = os.environ.get("YZG2_MEM_DIR") or os.path.join(ROOT, "memory")
MEMORY = os.path.join(MEM_DIR, "court_memory.jsonl")
CONFIG = os.path.join(MEM_DIR, "court_config.json")

_LOCK = threading.Lock()

DEFAULT_CFG = {"enabled": True, "minGapMin": 60, "last": {}}


def _load_cfg():
    try:
        with open(CONFIG, encoding="utf-8") as source:
            c = json.load(source)
    except Exception:
        return dict(DEFAULT_CFG, last={})
    if not isinstance(c, dict):
        return dict(DEFAULT_CFG, last={})
    out = dict(DEFAULT_CFG)
    out.update({k: c[k] for k in ("enabled", "minGapMin") if k in c})
    out["last"] = c.get("last") if isinstance(c.get("last"), dict) else {}
    return out


def _save_cfg(cfg):
    os.makedirs(MEM_DIR, exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    try:
        os.replace(tmp, CONFIG)
    except OSError:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)


def autonomy():
    """开关现状(读快照,不记副作用)"""
    with _LOCK:
        return _load_cfg()


def set_autonomy(patch):
    """拨钮: {enabled:bool} 或 {minGapMin:int},返回新状态"""
    with _LOCK:
        cfg = _load_cfg()
        if isinstance(patch, dict):
            if isinstance(patch.get("enabled"), bool):
                cfg["enabled"] = patch["enabled"]
            n = patch.get("minGapMin")
            if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 1440:
                cfg["minGapMin"] = n
        _save_cfg(cfg)
        return cfg


def allow_dispatch(role, now=None):
    """派活闸(原子判定+落账): 关着→False;同臣距上次不足间隔→False;过闸则记时间戳。
    派活失败不回滚——宁可少奏不可聒噪,失败轮由灰条兜底。"""
    now = now or time.time()
    with _LOCK:
        cfg = _load_cfg()
        if not cfg.get("enabled"):
            return False
        last = (cfg.get("last") or {}).get(role) or 0
        if now - last < (cfg.get("minGapMin") or 60) * 60:
            return False
        cfg.setdefault("last", {})[role] = now
        _save_cfg(cfg)
        return True


def _dynasty(deep=None):
    """当前朝代钥匙: 国号+皇帝姓名,深度档现算(8439 与 MCP 两进程各算各的,同一捕获必同钥)。
    换档/同档新朝 → 钥匙即变,旧账自然分朝;无深度档返回 None → 旧口径(不分朝,全量)。"""
    try:
        if deep is None:
            import make_brief
            deep, _src = make_brief.deep_state()
        uim = (deep or {}).get("UserInfoManager")
        if not isinstance(uim, dict):
            return None
        guo, emp = uim.get("guohao") or "", (uim.get("xing") or "") + (uim.get("name") or "")
        return "%s|%s" % (guo, emp) if (guo or emp) else None
    except Exception:
        return None


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _scope_key(value):
    """存档钥匙不含修订号；不查询当前活动档。"""
    value = _text(value)
    if value.startswith("save_store:"):
        value = value[len("save_store:"):]
    return re.sub(r"@rev\d+$", "", value) or None


def _document_state(doc):
    """只从这份暂存自带的快照取朝代/年月，不把别档活动状态冒充为它。"""
    if "deep" in doc:
        return doc["deep"] if isinstance(doc["deep"], dict) else {}
    raw = doc.get("raw")
    try:
        archive = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(archive, dict):
            return None
        if isinstance(archive.get("UserInfoManager"), dict):
            return archive
        for key, value in archive.items():
            if isinstance(key, str) and key.startswith("title_"):
                info = json.loads(value) if isinstance(value, str) else value
                if isinstance(info, dict):
                    return {"UserInfoManager": info}
        for key, value in archive.items():
            if isinstance(key, str) and key.startswith("data_") and isinstance(value, str):
                from state_decoder import unzip_save
                state = unzip_save(value)
                if isinstance(state, dict):
                    return state
    except (ValueError, TypeError, OSError):
        pass
    return None


def _game_month(deep):
    """只有实际年、月都存在时才记游戏月，沿用 core.clock 的周期键。"""
    if not isinstance(deep, dict):
        return None
    uim = deep.get("UserInfoManager")
    if not isinstance(uim, dict):
        return None
    values = (uim.get("year"), uim.get("month"))
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and (isinstance(v, int) or math.isfinite(v)) for v in values):
        return None
    from core.clock import game_month_key
    return game_month_key(deep) or None


def _binding_dynasty(binding):
    parts = binding.get("dynasty")
    if not isinstance(parts, (list, tuple)) or len(parts) != 3:
        return None
    if not all(isinstance(value, str) for value in parts):
        return None
    guo, xing, name = parts
    return f"{guo}|{xing}{name}" if any(parts) else None


def record(kind, doc, deep=None, scope=None):
    """朱批记账: kind='准'/'驳'，逐笔保存原档及落笔时的真人来源。

    deep/scope 可选；显式 deep 不另读活动档。原卡来源只取服务器章，不用
    当前任职者替前任补姓名。旧调用仍可使用活动档的朝代章。
    """
    if kind not in ("准", "驳") or not isinstance(doc, dict):
        return
    its = doc.get("intents") if isinstance(doc.get("intents"), list) else []
    if not its and isinstance(doc.get("intent"), dict):
        its = [doc["intent"]]
    its = [x for x in its if isinstance(x, dict)]
    if not its:
        return
    snapshot = deep if deep is not None else _document_state(doc)
    # 兼容旧调用；显式提供了快照时，即便为空也保留它的未知事实。
    if snapshot is None:
        try:
            import make_brief
            current, source = make_brief.deep_state()
            doc_scope = _scope_key(scope if scope is not None else doc.get("slot"))
            current_scope = _scope_key(source)
            if doc_scope is None or doc_scope == current_scope:
                snapshot = current
        except Exception:
            pass
    dy = _dynasty(snapshot if snapshot is not None else {})
    month = _game_month(snapshot)
    doc_scope = _scope_key(scope if scope is not None else doc.get("slot"))
    if doc_scope is None and scope is None and isinstance(snapshot, dict):
        doc_scope = _scope_key(snapshot.get("_save_source"))
    os.makedirs(MEM_DIR, exist_ok=True)
    with _LOCK:
        with open(MEMORY, "a", encoding="utf-8") as f:
            for it in its:
                binding = it.get("_proposer")
                binding = binding if isinstance(binding, dict) else {}
                proposer_role = _text(it.get("_proposer_role")) or _text(binding.get("role"))
                proposer_name = _text(it.get("_proposer_name")) or _text(binding.get("name"))
                row = {
                    "t": time.time(), "kind": kind, "agent": it.get("agent"),
                    "action": it.get("action"), "target": it.get("target_name") or it.get("target_role"),
                    "delta": it.get("delta"), "verdict": it.get("verdict"),
                    "rationale": str(it.get("rationale") or "")[:60],
                    "note": str(doc.get("note") or "")[:500],
                }
                row_scope = doc_scope or (_scope_key(it.get("_save_slot")) if scope is None else None)
                if row_scope:
                    row["slot"] = row_scope
                row_dy = _binding_dynasty(binding) or dy
                if row_dy:
                    row["dy"] = row_dy
                clock = _text(it.get("_game_clock")) or month
                if clock:
                    row["game_month"] = clock
                if proposer_role:
                    row["proposer_role"] = proposer_role
                if proposer_name:
                    row["proposer_name"] = proposer_name
                if binding:
                    row["proposer"] = dict(binding)
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def digest(top=10, deep=None, scope=None):
    """旧账摘要；显式 scope 严格分档，无 slot 旧行也不混入。

    返回值及近 30 天准驳计数沿用旧口径，游戏月仅作为可追溯来源记录。
    deep 显式给定（含空 dict）时不查询活动档。
    """
    try:
        with open(MEMORY, encoding="utf-8", errors="ignore") as source:
            lines = source.read().splitlines()
        rows = []
        for x in lines[-200:]:
            try:
                row = json.loads(x)
                if isinstance(row, dict):
                    rows.append(row)
            except (ValueError, TypeError):
                continue
    except OSError:
        return {"本月准": 0, "本月驳": 0, "近笔": []}
    if scope is not None:
        key = _scope_key(scope)
        rows = [r for r in rows if key is not None and _scope_key(r.get("slot")) == key]
    dy = _dynasty(deep)
    if dy:   # 分朝口径: 只看本朝之笔;无钥(旧档/未捕获)退全量旧口径
        rows = [r for r in rows if r.get("dy") == dy]
    cutoff = time.time() - 30 * 86400
    recent = [r for r in rows if isinstance(r.get("t"), (int, float))
              and not isinstance(r["t"], bool) and math.isfinite(r["t"]) and r["t"] > cutoff]
    out = []
    for r in rows[::-1][:top]:
        try:
            when = time.strftime("%m-%d", time.localtime(r.get("t") or 0))
        except (TypeError, ValueError, OverflowError, OSError):
            when = "?"
        binding = r.get("proposer") if isinstance(r.get("proposer"), dict) else {}
        who = _text(r.get("proposer_name")) or _text(binding.get("name")) or r.get("agent") or "?"
        act = r.get("action") or "?"
        tgt = r.get("target") or ""
        d = r.get("delta")
        v = r.get("verdict") or ""
        line = f"{when} 陛下{r.get('kind')}·{who}{act}:{tgt}"
        if isinstance(d, int) and not isinstance(d, bool):
            line += f"({d:+d})"
        if v:
            line += f"·{v}"
        if r.get("note"):
            line += f"·朱批：{r['note']}"
        out.append(line)
    return {"本月准": len([r for r in recent if r.get("kind") == "准"]),
            "本月驳": len([r for r in recent if r.get("kind") == "驳"]),
            "近笔": out}
