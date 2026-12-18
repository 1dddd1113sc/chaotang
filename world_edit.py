# -*- coding: utf-8 -*-
"""状态回写器: 明文状态 -> zip_base64 -> 暂存写回; 快照/回滚/审计
写回通道: 暂存 pending_write.json -> 游戏页同源的 world_write.html 领取并写入 localStorage -> 游戏重载后生效
用法:
  python world_edit.py stage <意图.json>     # 校验+应用+暂存写回
  python world_edit.py pending              # 查看当前暂存
  python world_edit.py rollback [快照文件]   # 回滚到快照并暂存写回
  python world_edit.py encode <解码json> <输出b64文件>   # 手动编码
"""
import base64, contextlib, glob, io, json, os, shutil, time, zipfile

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
    lock/unlock 前 seek(0) 保持同一字节;超时放行——御案机制以可用为先,竞态本就低频。"""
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
                    break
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
    """tmp 写全量再 os.replace: 浮层 3s 轮询 GET 读 PENDING 时,要么旧要么新、永不半截。
    replace 目标恰被读端持句柄时(Windows)退回直写——读端在锁内,正常走不到这里。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    try:
        os.replace(tmp, path)
    except OSError:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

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
    ts = time.strftime("%m%d_%H%M%S")
    p = os.path.join(SNAP, f"{ts}_{slot}_{label}.json".rstrip("_."))
    json.dump({"slot": slot, "raw": arch_raw, "t": time.time(), "label": label},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p

def stage_write(slot, arch, intent=None, intents=None, queue=False, extras=None):
    """暂存写回: world_write.html 领取后写入 localStorage。
    intent: 产出这条暂存的意图(暂存自描述,rebase 重放靠它);rollback 产物不带(置 None)
    intents: 同批全部意图(批量暂存时面板按它逐条列拟办)
    queue: 新暂存且御案已有一份待批时排队而非顶掉;rebase/rollback 重写同一份,不排队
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
    with open(p, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return p

def journal(entry):
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def stage_intent(intent, slot=None):
    """校验+应用+快照+暂存+落账. 返回 (ok, reason, {slot, snapshot})
    slot: 显式选槽(None=沿用 latest_archive 旧选择)"""
    import actions, state_decoder as sd
    slot, arch, dumpf = latest_archive(slot)
    data_key = next(a for a in arch if a.startswith("data_"))
    state = sd.decode_state(arch[data_key])
    actions.stamp_quota_intent(intent, state, slot=slot)
    # 快照 (存原始串, 回滚零风险; 校验拒绝也留快照,与既有 CLI 语义一致)
    snap = snapshot(slot, json.dumps(arch, ensure_ascii=False), label=intent.get("action", "edit"))
    ok, reason = actions.validate(intent, state)
    if not ok:
        return False, reason, {"slot": slot, "snapshot": snap}
    _stamp_target(intent, state)
    actions.apply(intent, state)
    sd.compress_state(state)
    arch[data_key] = sd.encode_state(state)
    stage_write(slot, arch, intent=intent, queue=True)
    journal({"t": time.time(), "op": intent.get("action"), "agent": intent.get("agent"),
             "intent": intent, "snapshot": snap, "slot": slot})
    return True, "", {"slot": slot, "snapshot": snap}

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
    返回 (staged, rejected, {slot, snapshot});落账仍逐意图一条(月度记账口径不变)。"""
    import actions, state_decoder as sd
    intents = [it for it in (intents or []) if isinstance(it, dict)]
    if not intents:
        return [], [], {"slot": None, "snapshot": None}
    slot, arch, dumpf = latest_archive(slot)
    data_key = next(a for a in arch if a.startswith("data_"))
    state = sd.decode_state(arch[data_key])
    snap = snapshot(slot, json.dumps(arch, ensure_ascii=False), label="batch")
    staged, rejected = [], []
    with actions.quota_batch(slot=slot):
        for source in intents:
            it = dict(source)
            actions.stamp_quota_intent(it, state, slot=slot)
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
        stage_write(slot, arch, intent=staged[0], intents=staged, queue=True)
        for it in staged:
            journal({"t": time.time(), "op": it.get("action"), "agent": it.get("agent"),
                     "intent": it, "snapshot": snap, "slot": slot})
    return staged, rejected, {"slot": slot, "snapshot": snap}

def rebase(slot, raw, expect_t=None):
    """基线漂移重放: 以浏览器当前档为新基线 → 重新快照 → 重放暂存意图(重过守门) → 新暂存。
    返回 (ok, reason, info)。旧暂存缺 intent(老格式/rollback 产物)则要求重新出意图。
    expect_t: 面板送来卡片上的暂存时间戳,与御案上的不符=其间有新拟办进来,拒绝重放免串本。
    月度记账不双计重放(actions._monthly_used 跳过 op=rebase)。
    全程持 pend_mutex(20260919): 读御案→重放→重写暂存之间若不锁,MCP 进程的 stage_write
    决策(判 PENDING 存在与否)会插进来与本写互撞——暂存丢/串都在这一窗口。锁内重活(解码
    压缩)若超他方 5s 等待,他方按既定口径超时放行,不致死锁。"""
    import actions, state_decoder as sd
    with pend_mutex():
        if not os.path.exists(PENDING):
            return False, "无暂存可重放", {}
        try:
            pend = json.load(open(PENDING, encoding="utf-8"))
        except Exception as e:
            return False, f"御案读取失败: {e}", {}
        if expect_t is not None and pend.get("t") != expect_t:
            return False, "御案上的本子已更换(其间有新的拟办进来),请重新核看", {}
        intents = pend.get("intents") or ([pend["intent"]] if pend.get("intent") else [])
        if not intents:
            return False, "旧暂存无意图记录(rollback 产物或老格式),请重新出意图", {}
        try:
            arch = json.loads(raw)
            data_key = next(a for a in arch if a.startswith("data_"))
        except Exception as e:
            return False, f"浏览器档解析失败: {e}", {}
        state = sd.decode_state(arch[data_key])
        snap = snapshot(slot, raw, label="rebase")   # 新基线快照(存原始串,回滚落点)
        for it in intents:
            ok, info = actions.validate(it, state)
            if not ok:
                return False, f"重放被守门驳回: {info}", {"snapshot": snap}
            actions.apply(it, state, check=info)
        sd.compress_state(state)
        arch[data_key] = sd.encode_state(state)
        stage_write(slot, arch, intent=intents[0], intents=intents)   # queue=False 不再入锁,无重入死锁
        journal({"t": time.time(), "op": "rebase", "agent": intents[0].get("agent"),
                 "intent": intents[0], "intents": intents, "snapshot": snap, "slot": slot})
        return True, "", {"slot": slot, "snapshot": snap}

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "pending":
        print(open(PENDING, encoding="utf-8").read()[:300] if os.path.exists(PENDING) else "无暂存")
    elif cmd == "rollback":
        snaps = sorted(glob.glob(os.path.join(SNAP, "*.json")), key=os.path.getmtime, reverse=True)
        p = sys.argv[2] if len(sys.argv) > 2 else (snaps[0] if snaps else None)
        if not p or not os.path.exists(p):
            raise SystemExit("快照不存在")
        s = json.load(open(p, encoding="utf-8"))
        stage_write(s["slot"], json.loads(s["raw"]))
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
        print(f"已应用并暂存写回: {intent.get('action')} (slot={info['slot']}, 快照={os.path.basename(info['snapshot'])})")
        print("下一步: 游戏页打开 /game/world_write.html 写入 localStorage, 然后重载游戏读档")

import sys
if __name__ == "__main__":
    main()
