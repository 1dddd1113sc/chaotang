# -*- coding: utf-8 -*-
"""状态回写器: 明文状态 -> zip_base64 -> 暂存写回; 快照/回滚/审计
写回通道: 暂存 pending_write.json -> 游戏页同源的 world_write.html 领取并写入 localStorage -> 游戏重载后生效
用法:
  python world_edit.py stage <意图.json>     # 校验+应用+暂存写回
  python world_edit.py pending              # 查看当前暂存
  python world_edit.py rollback [快照文件]   # 回滚到快照并暂存写回
  python world_edit.py encode <解码json> <输出b64文件>   # 手动编码
"""
import base64, contextlib, glob, io, json, os, re, time, uuid, zipfile

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
WRITE_ROOT = os.environ.get("YZG2_WRITE_ROOT") or ROOT
CAP = os.path.join(WRITE_ROOT, "schema_capture")
SNAP = os.path.join(WRITE_ROOT, "snapshots")
PENDING = os.path.join(WRITE_ROOT, "pending_write.json")
QUEUE = os.path.join(WRITE_ROOT, "pending_queue")   # 御案已有一份待批时,后到的暂存排队(先进先出)
JOURNAL = os.environ.get("YZG2_JOURNAL") or os.path.join(WRITE_ROOT, "world_journal.jsonl")
LOCK = os.path.join(WRITE_ROOT, ".pending.lock")    # 御案跨进程互斥(MCP 进程写 vs 8439 服务端弹/读)
for _write_dir in (CAP, SNAP, QUEUE):
    os.makedirs(_write_dir, exist_ok=True)

@contextlib.contextmanager
def pend_mutex(timeout=5.0):
    """御案跨进程文件锁: python MCP 进程(写 PENDING/QUEUE)与 8439 server 进程(弹 QUEUE/读/confirm move)
    对「PENDING 是否存在→写入」的决策必须互斥,否则 server 弹出与 python 直写并发会覆盖丢暂存
    (Windows os.rename 不覆盖既有文件只是碰运气的假保护)。锁同 1 字节: msvcrt 锁当前位置 1 字节,
    lock/unlock 前 seek(0) 保持同一字节;超时退出，禁止在未持锁时改写队列。"""
    import sys
    f = open(LOCK, "a+")
    locked = False
    try:
        deadline = time.time() + timeout
        while True:
            try:
                f.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.time() >= deadline:
                    raise TimeoutError("御案正忙，请稍后重试")
                time.sleep(0.02)
        yield
    finally:
        if locked:
            try:
                f.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()

def _atomic_write(path, doc):
    """并发导出各自的暂存文件，读者只能看到完整版本。"""
    tmp = f"{path}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "x", encoding="utf-8") as output:
            json.dump(doc, output, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def latest_archive(slot=None):
    """最新的 localStorage 转储里的活动 game_* 档 -> (slot, 归档dict, 转储文件)
    slot 指定时跨转储(新→旧)精确找该槽位,找不到报错——显式选槽替代"静默挑一个";
    缺省: 每个转储里按 state_decoder.pick_game_archive 选活动档(指针槽优先),
    多档并存(换模式新开/历史槽残留)时字典序会挑错档,故改指针+时间口径"""
    import state_decoder as sd
    for f in sorted(glob.glob(os.path.join(CAP, "local_archives_*.json")), key=os.path.getmtime, reverse=True):
        try:
            ents = json.load(open(f, encoding="utf-8")).get("entries", {})
        except Exception:
            continue
        if slot is not None:
            v = ents.get(slot)
            if not (isinstance(v, str) and v.startswith("{") and len(v) > 1000):
                continue
            try:
                arch = json.loads(v)
            except Exception:
                continue
            if any(a.startswith("data_") for a in arch):
                return (slot, arch, f)
            continue
        picked = sd.pick_game_archive(ents)
        if picked:
            return (picked[0], picked[1], f)
    raise SystemExit(f"槽位 {slot} 在任何转储里都不存在(先开 dump_ls.html 采集)"
                     if slot else "没有可用的 localStorage 存档转储")

def encode_state(state) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("data", json.dumps(state, ensure_ascii=False))
    return base64.b64encode(buf.getvalue()).decode()

def snapshot(slot, arch_raw, label=""):
    os.makedirs(SNAP, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S") + f"_{time.time_ns()}"
    p = os.path.join(SNAP, f"{ts}_{slot}_{label}.json".rstrip("_."))
    json.dump({"slot": slot, "raw": arch_raw, "t": time.time(), "label": label},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p

def stage_write(slot, arch, intent=None, intents=None, queue=False, extras=None):
    """暂存写回: world_write.html 领取后写入 localStorage。
    intent: 产出这条暂存的意图(暂存自描述,rebase 重放靠它);rollback 产物不带(置 None)
    intents: 同批全部意图(批量暂存时面板按它逐条列拟办)
    queue: 新暂存且御案已有一份待批时排队而非顶掉;重放保留原队位，回滚另行排队
    extras: 随案附上的只读附件(如 agent/propose 的 proposal:`hook/schema/id/status`),
            只用于呈御览与审计,apply 一律只读 intent/intents,不认这层"""
    doc = {"slot": slot, "raw": json.dumps(arch, ensure_ascii=False), "t": time.time(),
           "intent": intent}
    if intents:
        doc["intents"] = intents
    if extras:
        for k, v in extras.items():
            if k in ("slot", "raw", "t"):        # 这三个是暂存自己的脊柱,不许被覆盖
                continue
            doc[k] = v
    if queue:
        # 持锁决策: 与 server 端「弹 QUEUE→PENDING」互斥。不锁则 server 刚弹出 q0、
        # 本进程判 PENDING 不存在而直写 → q0 那份被顶掉丢失(MCP 多臣连奏时真实可触发)。
        with pend_mutex():
            if os.path.exists(PENDING):
                return _queue_write(doc)
            _atomic_write(PENDING, doc)
        return PENDING
    _atomic_write(PENDING, doc)
    return PENDING

def _queue_write(doc):
    os.makedirs(QUEUE, exist_ok=True)
    ms = int(time.time() * 1000)
    p = os.path.join(QUEUE, "q%d.json" % ms)
    while os.path.exists(p):
        ms += 1
        p = os.path.join(QUEUE, "q%d.json" % ms)
    _atomic_write(p, doc)
    return p

def journal(entry):
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def stage_intent(intent, slot=None):
    """校验+预演+快照+暂存，确认后落账. 返回 (ok, reason, {slot, snapshot})
    slot: 显式选槽(None=沿用 latest_archive 旧选择)"""
    import actions, state_decoder as sd
    slot, arch, dumpf = latest_archive(slot)
    data_key = next(a for a in arch if a.startswith("data_"))
    state = sd.decode_state(arch[data_key])
    snap = snapshot(slot, json.dumps(arch, ensure_ascii=False), label=intent.get("action", "edit"))
    with actions.quota_batch(slot="browser:" + slot):
        _stamp_browser_intent(intent, state, slot)
        ok, reason = actions.validate(intent, state)
        if not ok:
            return False, reason, {"slot": slot, "snapshot": snap}
        _stamp_target(intent, state)
        actions.apply(intent, state, check=reason)
    sd.compress_state(state)
    arch[data_key] = sd.encode_state(state)
    stage_write(slot, arch, intent=intent, queue=True, extras={"snapshot": snap, "channel": "browser"})
    return True, "", {"slot": slot, "snapshot": snap}

def _stamp_browser_intent(intent, state, slot):
    import actions
    actions.stamp_quota_intent(intent, state, slot="browser:" + slot)
    intent["_proposer"] = actions.proposer_signature(intent.get("agent"), state)


def _stamp_target(intent, state):
    """记账键加固: 落账意图附 target_name+target_office(现职名)——id+名+职任三写,
    换档 id 漂移/重开新朝后,历史账本仍可按人名+职任对读(V2 §4.3.4)。"""
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    r = next((x for x in roles if isinstance(x, dict) and x.get("id") == intent.get("target_role")), None)
    if r:
        intent["target_name"] = r.get("name")
        import agents as _ag
        on = _ag._office_names().get(r.get("guanzhi"))
        if on:
            intent["target_office"] = on

def stage_intents(intents, slot=None):
    """一批意图合成一份暂存: 单次解码+快照,逐条过守门并按序应用。
    原先逐条各写 pending,单槽被同批后条顶掉、只活最后一条——批量合并根治之。
    返回 (staged, rejected, {slot, snapshot});确认后逐意图落账(月度记账口径不变)。"""
    import actions, state_decoder as sd
    intents = [it for it in (intents or []) if isinstance(it, dict)]
    if not intents:
        return [], [], {"slot": None, "snapshot": None}
    slot, arch, dumpf = latest_archive(slot)
    data_key = next(a for a in arch if a.startswith("data_"))
    state = sd.decode_state(arch[data_key])
    snap = snapshot(slot, json.dumps(arch, ensure_ascii=False), label="batch")
    staged, rejected = [], []
    with actions.quota_batch(slot="browser:" + slot):
        for source in intents:
            it = dict(source)
            _stamp_browser_intent(it, state, slot)
            ok, info = actions.validate(it, state)
            if not ok:
                rejected.append({"intent": it, "reason": info})
                continue
            _stamp_target(it, state)
            actions.apply(it, state, check=info)
            actions.track_quota_intent(it, state)
            staged.append(it)
    if staged:
        sd.compress_state(state)
        arch[data_key] = sd.encode_state(state)
        stage_write(slot, arch, intent=staged[0], intents=staged, queue=True,
                    extras={"snapshot": snap, "channel": "browser"})
    return staged, rejected, {"slot": slot, "snapshot": snap}

def browser_order(doc):
    # 重建版的 raw 是未执行的底档，绝不能由浏览器直接写入。
    if doc.get("channel"):
        return doc["channel"] == "browser"
    # 旧浏览器折子一定带已改好的档案。纯意图及带审批编号的旧折由重建版处理。
    return bool(doc.get("raw")) and not any(
        isinstance(it, dict) and it.get("_approval_id")
        for it in doc.get("intents") or [doc.get("intent")])


def _browser_head():
    """调用方持锁。两套入口共用目录，各读自己的第一件。"""
    for path in [PENDING, *sorted(glob.glob(os.path.join(QUEUE, "q*.json")))]:
        try:
            with open(path, encoding="utf-8") as source:
                doc = json.load(source)
        except FileNotFoundError:
            continue
        if browser_order(doc):
            return path, doc
    return None, None


def browser_pending():
    with pend_mutex():
        return _browser_head()[1]


def _checked_browser_order(slot, expect_t):
    path, doc = _browser_head()
    if not doc or doc.get("t") != expect_t or doc.get("slot") != slot:
        raise ValueError("御案上的本子已更换，请重新核看")
    if not isinstance(slot, str) or not re.fullmatch(r"game_[0-9]+", slot):
        raise ValueError("无效的浏览器档位")
    return path, doc


def finish_browser_order(slot, expect_t, approve, raw=None):
    import court_memory
    with pend_mutex():
        path, doc = _checked_browser_order(slot, expect_t)
        if approve and (not raw or raw != doc.get("raw")):
            raise ValueError("回执与奏折档案不符")
        # 将已批底稿存入快照，陈旧网页不能再次消费同一件。
        receipts = os.path.join(SNAP, "receipts")
        os.makedirs(receipts, exist_ok=True)
        dst = os.path.join(receipts, f"{time.time_ns()}_{slot}_{'confirm' if approve else 'discard'}.json")
        os.replace(path, dst)
        if path == PENDING:
            queued = sorted(glob.glob(os.path.join(QUEUE, "q*.json")))
            if queued:
                os.replace(queued[0], PENDING)
        result = {"ok": True, "slot": slot, "t": expect_t}
        try:
            for it in doc.get("intents") or [doc.get("intent")]:
                if it:
                    journal({"t": time.time(), "op": it.get("action") if approve else "reject",
                             "agent": it.get("agent"), "intent": it, "slot": slot, "snapshot": dst})
            court_memory.record("准" if approve else "驳", doc, scope="browser:" + slot)
        except Exception as exc:
            result["warning"] = f"批阅已完成，附记失败：{exc}"
        return result


def rebase(slot, raw, expect_t=None):
    """锁内重放整批，按新档逐笔复核。批准回执到达时再计入月额。"""
    import actions, state_decoder as sd
    with pend_mutex():
        try:
            path, pend = _checked_browser_order(slot, expect_t)
            intents = pend.get("intents") or ([pend["intent"]] if pend.get("intent") else [])
            if not intents:
                return False, "旧快照没有可重放的意图", {}
            arch = json.loads(raw)
            data_key = next(k for k in arch if k.startswith("data_"))
            state = sd.decode_state(arch[data_key])
            with actions.quota_batch(slot="browser:" + slot):
                for it in intents:
                    if it.get("_dynasty") and it["_dynasty"] != list(actions.dynasty_key(state)):
                        return False, "朝代已变，请重新拟办", {}
                    if it.get("_proposer") and it["_proposer"] != actions.proposer_signature(it.get("agent"), state):
                        return False, "拟办人或职务已变，请重新拟办", {}
                    if it.get("target_name") and it.get("target_role") is not None:
                        _, role = actions._find_role(state, actions._num(it.get("target_role")))
                        if not role or role.get("name") != it["target_name"]:
                            return False, "目标人物已变，请重新拟办", {}
                    it.pop("结算", None)
                    _stamp_browser_intent(it, state, slot)
                    ok, info = actions.validate(it, state)
                    if not ok:
                        return False, f"重放被守门驳回: {info}", {}
                    actions.apply(it, state, check=info)
                    actions.track_quota_intent(it, state)
            sd.compress_state(state)
            arch[data_key] = sd.encode_state(state)
        except Exception as exc:
            return False, str(exc) or "无法重放该档", {}
        snap = snapshot(slot, raw, label="rebase")
        pend.update(t=time.time(), intent=intents[0], intents=intents, channel="browser",
                    raw=json.dumps(arch, ensure_ascii=False), snapshot=snap)
        _atomic_write(path, pend)
        return True, "", {"slot": slot, "snapshot": snap, "t": pend["t"], "raw": pend["raw"]}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "pending":
        doc = browser_pending()
        print(json.dumps(doc.get("intents") or doc.get("intent"), ensure_ascii=False) if doc else "无暂存")
    elif cmd == "rollback":
        snaps = sorted(glob.glob(os.path.join(SNAP, "*.json")), key=os.path.getmtime, reverse=True)
        p = sys.argv[2] if len(sys.argv) > 2 else (snaps[0] if snaps else None)
        if not p or not os.path.exists(p):
            raise SystemExit("快照不存在")
        s = json.load(open(p, encoding="utf-8"))
        stage_write(s["slot"], json.loads(s["raw"]), queue=True, extras={"channel": "browser"})
        journal({"t": time.time(), "op": "rollback", "snapshot": p})
        print(f"已回滚并暂存: {p} (slot={s['slot']})")
    elif cmd == "encode":
        state = json.load(open(sys.argv[2], encoding="utf-8"))
        open(sys.argv[3], "w").write(encode_state(state))
        print("已编码 →", sys.argv[3])
    elif cmd == "stage":
        args = list(sys.argv[2:])
        slot = None
        if "--slot" in args:
            i = args.index("--slot")
            slot = args[i + 1]
            del args[i:i + 2]
        intent = json.load(open(args[0], encoding="utf-8"))
        ok, reason, info = stage_intent(intent, slot=slot)
        if not ok:
            raise SystemExit(f"校验拒绝: {reason}")
        print(f"已预演并暂存，待御批: {intent.get('action')} (slot={info['slot']}, 快照={os.path.basename(info['snapshot'])})")
        print("下一步: 游戏页打开 /game/world_write.html 写入 localStorage, 然后重载游戏读档")

import sys
if __name__ == "__main__":
    main()
