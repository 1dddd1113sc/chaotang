# -*- coding: utf-8 -*-
"""save_store.py —— 存档权威层（M2 · Steam 发行形态）

职责
----
1. **唯一真相**：存档文件由本机 core 进程（yzg2_agent）持有，
   游戏前端与 agent 都从这里读写（浏览器 localStorage 只作历史来源）
2. **schema 版本与迁移**：每个档带 ``schema_version``；
   裸 arch（无版本号）视为 v0，自动迁移；**未来版本明确报错**而不是糟蹋存档
3. **原子写 + 快照轮转**：tmp 写全量再 ``os.replace``（沿用 world_edit 口径）；
   覆盖前先存档快照，保留最近 N 份可回滚
4. **rev 乐观并发**：写入须带 ``expect_rev``，不符即拒（防旧快照覆盖新进度）
5. **御笔写回**：把暂存的拟办意图**重新在当前存档上校验并应用**
   （rebase 语义 —— 天然处理"出意图之后档已变"的漂移）

目录解析顺序
------------
1. ``YZG2_SAVE_DIR``（测试/运维覆写）
2. ``%APPDATA%/Chaotang/saves``（Windows）/ ``~/.local/share/Chaotang/saves``
3. ``<YZG2_ROOT>/saves``（退化）

与既有模块的关系：``world_edit`` 仍是"御案"（暂存意图），本模块是"玉牒"（正式落档）。
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import sys
import time
import uuid
import threading
from functools import wraps

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or _HERE
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import state_decoder as sd          # noqa: E402
import actions                      # noqa: E402
from core.paths import save_dir as resolve_save_dir  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_SLOT = "game_100"           # 与游戏活动档同名，便于老档导入
SNAP_KEEP = 10                      # 每档保留快照份数
OP_LOG_MAX = 50
write_lock = threading.RLock()


def _serialized_write(fn):
    """同一服务进程的版本校验、快照和写入共用一把可重入锁。"""
    @wraps(fn)
    def locked(*args, **kwargs):
        with write_lock:
            return fn(*args, **kwargs)
    return locked


class SaveError(Exception):
    """存档层错误基类。"""


class SaveVersionError(SaveError):
    """存档来自更高版本——必须升级游戏，绝不能"尽力而为"地读。"""


class SaveConflict(SaveError):
    """rev 不符：存档已被他处改写。"""


# ============================================================
# 目录与文件
# ============================================================

def save_dir() -> str:
    return str(resolve_save_dir())


def _ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def doc_path(slot: str = DEFAULT_SLOT) -> str:
    return os.path.join(save_dir(), f"{slot}.json")


def snap_dir(slot: str = DEFAULT_SLOT) -> str:
    return os.path.join(save_dir(), "snapshots", slot)


def _atomic_write(path: str, doc: dict) -> None:
    """tmp 写全量再 os.replace：读端要么见旧、要么见新，永不见半截。"""
    _ensure_dir(os.path.dirname(path))
    tmp = path + f".tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    try:
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


# ============================================================
# schema 迁移
# ============================================================

def _migrate_v0_to_v1(doc: dict) -> dict:
    """v0（裸 arch：{uid, title_100, data_100}）→ v1（带信封）。"""
    arch = doc.get("arch")
    if not isinstance(arch, dict):
        # 整个文档就是 arch
        arch = {k: v for k, v in doc.items()
                if k.startswith(("uid", "title_", "data_"))}
    slot = doc.get("slot") or _slot_of_arch(arch) or DEFAULT_SLOT
    return {
        "schema_version": 1,
        "slot": slot,
        "rev": int(doc.get("rev") or 0),
        "saved_at": float(doc.get("saved_at") or time.time()),
        "label": doc.get("label") or label_of(arch),
        "arch": arch,
        "op_log": doc.get("op_log") or [],
    }


MIGRATIONS = {0: _migrate_v0_to_v1}


def migrate(doc: dict) -> dict:
    """按 schema_version 逐级迁移到当前版本。"""
    if not isinstance(doc, dict):
        raise SaveError("存档格式非法（不是对象）")
    v = doc.get("schema_version")
    v = int(v) if isinstance(v, (int, float)) else 0
    if v > SCHEMA_VERSION:
        raise SaveVersionError(
            f"存档 schema v{v} 高于本程序支持的 v{SCHEMA_VERSION}；"
            f"请升级游戏后再读此档（不自动降级，避免损坏）")
    while v < SCHEMA_VERSION:
        fn = MIGRATIONS.get(v)
        if fn is None:
            raise SaveError(f"缺少 v{v} → v{v+1} 的迁移器")
        doc = fn(doc)
        v = int(doc.get("schema_version") or 0)
    return doc


# ============================================================
# 元信息
# ============================================================

def _slot_of_arch(arch: dict) -> str:
    for k in arch:
        if k.startswith("data_"):
            return "game_" + k.split("_", 1)[1]
    return ""


def data_key_of(arch: dict) -> str:
    for k in arch:
        if k.startswith("data_"):
            return k
    raise SaveError("arch 里没有 data_* 数据键")


def label_of(arch: dict) -> str:
    """从 title_<n> 取国号（缺则空串），用于档位显示。"""
    try:
        tk = next(k for k in arch if k.startswith("title_"))
        t = json.loads(arch[tk] or "{}")
        return str(t.get("guohao") or "")
    except Exception:
        return ""


def save_time_of(arch: dict) -> float:
    """存档内记录的游戏存盘时间（毫秒戳），取不到返回 0。"""
    try:
        tk = next(k for k in arch if k.startswith("title_"))
        t = json.loads(arch[tk] or "{}")
        ms = t.get("s_time")
        return float(ms) / 1000.0 if isinstance(ms, (int, float)) and ms > 0 else 0.0
    except Exception:
        return 0.0


# ============================================================
# 读写
# ============================================================

_load_cache: dict = {}


def load(slot: str = DEFAULT_SLOT) -> dict | None:
    """读档（含迁移）。不存在返回 None。"""
    p = doc_path(slot)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        raise SaveError(f"存档读取失败：{e}") from e
    return migrate(raw)


def exists(slot: str = DEFAULT_SLOT) -> bool:
    return os.path.isfile(doc_path(slot))


def list_slots() -> list:
    d = save_dir()
    if not os.path.isdir(d):
        return []
    out = []
    for p in sorted(glob.glob(os.path.join(d, "*.json"))):
        slot = os.path.splitext(os.path.basename(p))[0]
        try:
            doc = load(slot)
        except SaveError as e:
            out.append({"slot": slot, "error": str(e)})
            continue
        if not doc:
            continue
        out.append(meta_of(doc, path=p))
    return out


def meta_of(doc: dict, path: str | None = None) -> dict:
    arch = doc.get("arch") or {}
    return {
        "slot": doc.get("slot"),
        "rev": doc.get("rev"),
        "saved_at": doc.get("saved_at"),
        "label": doc.get("label") or "",
        "schema_version": doc.get("schema_version"),
        "game_time": save_time_of(arch),
        "size": os.path.getsize(path) if path and os.path.isfile(path) else None,
        "path": path,
    }


def snapshots(slot: str = DEFAULT_SLOT) -> list:
    d = snap_dir(slot)
    if not os.path.isdir(d):
        return []
    rows = []
    for p in sorted(glob.glob(os.path.join(d, "*.json"))):
        try:
            with open(p, encoding="utf-8") as stream:
                j = json.load(stream)
        except Exception:
            continue
        rows.append({"name": os.path.basename(p), "rev": j.get("rev"),
                     "t": j.get("t"), "op": j.get("op")})
    return sorted(rows, key=lambda r: r.get("t") or 0, reverse=True)


def _make_snapshot(slot: str, doc: dict, op: str = "") -> str:
    d = _ensure_dir(snap_dir(slot))
    ts = time.strftime("%Y%m%d_%H%M%S")
    name = f"rev{int(doc.get('rev') or 0):04d}_{ts}_{uuid.uuid4().hex[:4]}.json"
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"rev": doc.get("rev"), "t": time.time(), "op": op,
                   "doc": doc}, f, ensure_ascii=False)
    # 轮转：只留最近 SNAP_KEEP 份
    files = sorted(glob.glob(os.path.join(d, "*.json")),
                   key=os.path.getmtime, reverse=True)
    for old in files[SNAP_KEEP:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return name


@_serialized_write
def save(slot: str, arch: dict, label: str = "", op: str = "",
         expect_rev: int | None = None, note: dict | None = None) -> dict:
    """落档：rev+1、快照旧档、原子写。返回新 doc。"""
    if not isinstance(arch, dict):
        raise SaveError("arch 必须是对象")
    data_key_of(arch)                      # 无 data_* 直接报错，别写坏档

    cur = load(slot)
    cur_rev = int(cur.get("rev") or 0) if cur else 0
    if expect_rev is not None and int(expect_rev) != cur_rev:
        raise SaveConflict(
            f"存档已被改写（你基于 rev {expect_rev}，当前 rev {cur_rev}）")

    if cur:                                # 覆盖前留快照
        _make_snapshot(slot, cur, op=op)

    # 普通写入后仍可复核待批折。回退、重开或整档导入后，即使槽名和人选相同，
    # 旧折也不能随页面刷新而重新生效。老档沿用空值，直至第一次重置。
    epoch = (cur or {}).get("approval_epoch")
    if not cur or op in ("new_game", "import") or op.startswith("rollback:"):
        epoch = uuid.uuid4().hex
    doc = {
        "schema_version": SCHEMA_VERSION,
        "slot": slot,
        "rev": cur_rev + 1,
        "approval_epoch": epoch,
        "saved_at": time.time(),
        "label": label or label_of(arch),
        "arch": arch,
        "op_log": ((cur or {}).get("op_log") or [])[-OP_LOG_MAX:],
    }
    # 无编号旧折只存了拟办时间。保留最后一次重置时间，避免操作日志滚动后旧折重新生效。
    if cur and epoch != cur.get("approval_epoch"):
        doc["approval_reset_at"] = doc["saved_at"]
    elif cur and "approval_reset_at" in cur:
        doc["approval_reset_at"] = cur["approval_reset_at"]
    entry = {"rev": doc["rev"], "op": op, "t": doc["saved_at"]}
    if note:
        entry["note"] = note
    doc["op_log"].append(entry)

    _atomic_write(doc_path(slot), doc)
    _load_cache.pop(slot, None)
    return doc


@_serialized_write
def rollback(slot: str = DEFAULT_SLOT, name: str | None = None, *,
             expect_rev: int | None = None) -> dict:
    """回滚到快照（默认最近一份）。rev 继续递增，不回退编号。"""
    rows = snapshots(slot)
    if not rows:
        raise SaveError("没有可回滚的快照")
    target = None
    for r in rows:
        if name is None or r["name"] == name:
            target = r
            break
    if target is None:
        raise SaveError(f"找不到快照 {name}")
    with open(os.path.join(snap_dir(slot), target["name"]),
              encoding="utf-8") as stream:
        snap = json.load(stream)
    old = migrate(snap["doc"])
    return save(slot, old["arch"], label=old.get("label") or "",
                op=f"rollback:{target['name']}", expect_rev=expect_rev)


# ============================================================
# 老档导入（白鹭 localStorage 转储 → 本档）
# ============================================================

def import_from_captures(slot: str = DEFAULT_SLOT, force: bool = False) -> dict | None:
    """从 schema_capture 的 localStorage 转储导入活动档（或指定槽）。"""
    import world_edit as we
    if exists(slot) and not force:
        return None
    try:
        s, arch, src = we.latest_archive(slot if _in_captures(slot) else None)
    except SystemExit:
        return None
    doc = save(slot, arch, label=label_of(arch), op="import",
               note={"from": os.path.basename(src)})
    return doc


def _in_captures(slot: str) -> bool:
    """该槽位在转储里是否存在（决定精确找槽还是按活动档挑）。"""
    import glob as _g
    cap = os.path.join(_ROOT, "schema_capture")
    for f in sorted(_g.glob(os.path.join(cap, "local_archives_*.json")),
                    key=os.path.getmtime, reverse=True):
        try:
            with open(f, encoding="utf-8") as stream:
                ents = json.load(stream).get("entries", {})
        except Exception:
            continue
        if isinstance(ents.get(slot), str):
            return True
    return False


# ============================================================
# 供 runtime 取数（deep_state 同口径）
# ============================================================

# 活动档指针：存档目录下的 `_active` 文件（无 .json 后缀，list_slots 的
# *.json 枚举扫不到它）。原版游戏里 localStorage 有「当前档」指针位，
# 本层用一个小文件复刻同一语义：建号/读档时改写，所有读数接口跟随。
ACTIVE_FILE = "_active"


def _active_path() -> str:
    return os.path.join(save_dir(), ACTIVE_FILE)


def _read_active() -> str | None:
    try:
        with open(_active_path(), encoding="utf-8") as f:
            slot = str(json.load(f).get("active") or "").strip()
        return slot or None
    except Exception:
        return None


@_serialized_write
def set_active(slot: str) -> str:
    """把活动档指针指向 slot（档必须存在）。返回 slot。"""
    slot = str(slot or "").strip()
    if not slot:
        raise SaveError("活动档槽名不可为空")
    if not exists(slot):
        raise SaveError(f"档位不存在：{slot}")
    _atomic_write(_active_path(), {"active": slot, "t": time.time()})
    return slot


def active_slot() -> str | None:
    """当前活动档：指针优先；无指针（老库）退回 DEFAULT_SLOT；再退回最新档。"""
    p = _read_active()
    if p and exists(p):
        return p
    if exists(DEFAULT_SLOT):
        return DEFAULT_SLOT
    rows = [r for r in list_slots() if "error" not in r]
    if rows:
        return max(rows, key=lambda r: r.get("saved_at") or 0)["slot"]
    return None


def deep_state_from_store() -> tuple:
    """→ (state, "save_store:slot@revN")；无档或读失败 → (None, None)。"""
    slot = active_slot()
    if not slot:
        return None, None
    try:
        doc = load(slot)
        if not doc:
            return None, None
        p = doc_path(slot)
        st = os.stat(p)
        fp = (slot, doc.get("rev"), st.st_mtime_ns)
        c = _load_cache.get(slot)
        if c and c["fp"] == fp:
            return c["val"]
        state = sd.decode_state(doc["arch"][data_key_of(doc["arch"])])
        val = (state, f"save_store:{slot}@rev{doc.get('rev')}")
        _load_cache[slot] = {"fp": fp, "val": val}
        return val
    except Exception:
        return None, None


def clear_cache() -> None:
    _load_cache.clear()


# ============================================================
# 删档（G 项）
# ============================================================

@_serialized_write
def delete(slot: str, *, confirm: bool = False,
           keep_snapshots: bool = False) -> dict:
    """删掉一个存档槽（档文件 + 快照目录 + 缓存 + 活动档指针）。

    ⚠ 不可逆。必须显式 ``confirm=True``；调用方（API）另要求请求体带
      ``confirm: <slot 名>``，防误点。

    活动档被删掉时，把指针改指向**剩下的最新档**；一个都不剩就把指针文件
      删掉（``active_slot()`` 会安全返回 None）。
    绝不会顺手删别的槽——只动 ``doc_path(slot)`` 与 ``snap_dir(slot)``。

    返回
    ----
    {"slot", "已删档文件", "已删快照数", "原活动档", "新活动档", "剩余槽数"}
    """
    slot = str(slot or "").strip()
    if not slot:
        raise SaveError("档槽名不可为空")
    if not confirm:
        raise SaveError("删档需显式确认（confirm=True）")
    # 槽名直接进文件路径，必须挡住路径穿越
    if os.sep in slot or "/" in slot or slot in (".", "..") or ":" in slot:
        raise SaveError(f"档槽名非法：{slot!r}")
    if not exists(slot):
        raise SaveError(f"档位不存在：{slot}")

    was_active = _read_active()
    is_active = (was_active == slot) or (was_active is None and active_slot() == slot)

    # 1) 档文件
    p = doc_path(slot)
    removed_file = False
    if os.path.exists(p):
        os.remove(p)
        removed_file = True

    # 2) 快照目录（整目录删；keep_snapshots 时保留）
    removed_snaps = 0
    sdir = snap_dir(slot)
    if not keep_snapshots and os.path.isdir(sdir):
        removed_snaps = len([n for n in os.listdir(sdir) if n.endswith(".json")])
        shutil.rmtree(sdir, ignore_errors=True)

    # 3) 解码缓存
    _load_cache.pop(slot, None)

    # 4) 活动档指针
    new_active = None
    if is_active:
        rows = [r for r in list_slots() if "error" not in r]
        if rows:
            newest = max(rows, key=lambda r: r.get("saved_at") or 0)["slot"]
            new_active = set_active(newest)
        else:
            try:
                os.remove(_active_path())
            except FileNotFoundError:
                pass

    return {
        "slot": slot,
        "已删档文件": removed_file,
        "已删快照数": removed_snaps,
        "原活动档": was_active or (slot if is_active else None),
        "新活动档": new_active,
        "剩余槽数": len([r for r in list_slots() if "error" not in r]),
    }


# ============================================================
# 御笔写回：意图 → 真正落档
# ============================================================

@_serialized_write
def apply_intents(slot: str = DEFAULT_SLOT,
                  intents: list | None = None,
                  expect_rev: int | None = None,
                  agent: str = "") -> dict:
    """把一批拟办意图**在当前存档上重新校验并应用**，然后落档。

    rebase 语义：不采用"出意图时的旧快照"，而是以当前档为底重放——
    天然处理"出意图之后档已变"的漂移（原 world_edit.rebase 的思路）。
    返回 {ok, applied:[...], rejected:[...], rev, slot}
    """
    import world_edit as we
    intents = [it for it in (intents or []) if isinstance(it, dict)]
    if not intents:
        return {"ok": True, "applied": [], "rejected": [], "rev": None, "slot": slot}

    doc = load(slot)
    if not doc:
        raise SaveError(f"档位 {slot} 不存在")
    cur_rev = int(doc.get("rev") or 0)
    if any(it.get("_approval_id") and it.get("_approval_epoch") != doc.get("approval_epoch")
           for it in intents):
        raise SaveConflict("存档已回退或重建，旧奏折已失效，请驳回后重新拟办")
    if expect_rev is not None and int(expect_rev) != cur_rev:
        reason = f"存档已被改写（你基于 rev {expect_rev}，当前 rev {cur_rev}）"
        # 旧页仍须拒批，但能指出具体变更时，直接告知玩家哪位人选或官职已变。
        orders = [it for it in intents if it.get("action") in ("appoint", "dismiss")]
        if orders:
            current = sd.decode_state(doc["arch"][data_key_of(doc["arch"])])
            for order in orders:
                valid, why = actions.VALIDATORS[order["action"]](dict(order), current)
                if not valid:
                    reason += f"。{why}"
                    break
        raise SaveConflict(reason)

    arch = doc["arch"]
    dk = data_key_of(arch)
    state = sd.decode_state(arch[dk])

    applied, rejected = [], []
    with actions.quota_batch(slot=slot):
        for source_intent in intents:
            it = dict(source_intent)
            if agent and not it.get("agent"):
                it["agent"] = agent
            actor = actions.canonical_agent(it.get("agent"), state)
            it["agent"] = actor
            current, why = actions.proposal_current(it, state, slot)
            if not current:
                rejected.append({"intent": it, "reason": why})
                continue
            ok, info = actions.validate(it, state)
            if not ok:
                rejected.append({"intent": it, "reason": info})
                continue
            # 动作执行可能推进游戏时钟，先绑定当前游戏月、朝代和存档。
            actions.stamp_quota_intent(it, state, slot=slot)
            try:
                we._stamp_target(it, state)
            except Exception:
                pass
            try:
                actions.apply(it, state, check=info)
            except Exception as e:
                rejected.append({"intent": it, "reason": f"应用失败：{e}"})
                continue
            actions.track_quota_intent(it, state)
            applied.append(it)

    if not applied:
        return {"ok": True, "applied": [], "rejected": rejected,
                "rev": cur_rev, "slot": slot}

    # 内部记账章只进账簿；游戏存档不接触拟办元数据。

    sd.compress_state(state)
    arch[dk] = sd.encode_state(state)

    new_doc = save(slot, arch, label=doc.get("label") or "",
                   op="apply_intents", expect_rev=cur_rev,
                   note={"applied": len(applied), "rejected": len(rejected),
                         "agent": agent})
    try:
        for it in applied:
            we.journal({"t": time.time(), "op": it.get("action"),
                        "agent": it.get("agent"), "intent": it,
                        "slot": slot, "rev": new_doc["rev"]})
    except Exception:
        pass

    return {"ok": True, "applied": applied, "rejected": rejected,
            "rev": new_doc["rev"], "slot": slot}


# ============================================================
# 自检
# ============================================================

if __name__ == "__main__":
    import tempfile
    print("=" * 62)
    print("save_store.py 自检（临时目录，不碰真实档）")
    print("=" * 62)
    os.environ["YZG2_SAVE_DIR"] = tempfile.mkdtemp(prefix="chaotang_store_")
    print("存档目录:", save_dir())

    # v0 → v1 迁移
    v0 = {"uid": "u1", "title_100": json.dumps({"guohao": "测试国"}), "data_100": "x"}
    d1 = migrate(v0)
    assert d1["schema_version"] == 1 and d1["slot"] == "game_100", d1
    print("迁移 v0→v1 ✓  国号:", d1["label"])

    # 未来版本必须报错
    try:
        migrate({"schema_version": 99})
        raise AssertionError("未来版本应报错")
    except SaveVersionError as e:
        print("未来版本守卫 ✓ ", str(e)[:40], "…")

    print("\n自检通过 [OK]")
