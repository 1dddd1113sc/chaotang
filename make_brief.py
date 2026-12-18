# -*- coding: utf-8 -*-
"""国情简报器: 聚合 存档元数据/深度状态/名臣表/事件流 -> chancellor_brief.json
被 server.py 在捕获存档通道后调用; 也可手动 python make_brief.py
"""
import glob, json, os, re, time

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
CAP = os.path.join(ROOT, "schema_capture")
OUT = os.path.join(ROOT, "chancellor_brief.json")

def latest(pattern):
    fs = sorted(glob.glob(os.path.join(CAP, pattern)), key=os.path.getmtime)
    return fs[-1] if fs else None

def _slot_name(n):
    """游戏存档槽号 -> 面板档名 (cd_gameArchive.cfg: 本地档 100=本地存档1/99=本地自动档, 服务端 1=自动档, 2-11=云存档1-10)"""
    if n == "100": return "本地存档1"
    if n == "99": return "本地自动档"
    if n.isdigit():
        s = int(n)
        if s == 1: return "自动档(服务端)"
        if 2 <= s <= 11: return "云存档%d" % (s - 1)
    return "槽" + str(n)

def slot_meta():
    """存档槽位元数据 (大势头部): 优先最新 localStorage 转储活动档的 title_<n>(真实游玩档)。
    无转储时退最新 pid24 捕获的服务端槽名;2024 真机种子(义顺·商宋)已隔离进 _seed_quarantine,
    不再作兜底——旧种混用会拿前朝旧号当现朝。"""
    f = latest("local_archives*.json")
    if f:
        try:
            d = json.load(open(f, encoding="utf-8"))
            import state_decoder as sd
            picked = sd.pick_game_archive(d.get("entries") or {})
            if picked:
                slot, arch = picked
                m = re.search(r"_(\d+)$", slot)
                if m:
                    title = json.loads(arch.get("title_" + m.group(1)) or "{}")
                    if title.get("guohao"):
                        keep = ("moshi", "guohao", "time", "nandu", "dachen", "baowu",
                                "danyao", "zhoufu", "fezi", "child", "game_ver")
                        meta = {"槽位": _slot_name(m.group(1)), **{k: title[k] for k in keep if k in title}}
                        st = title.get("s_time")
                        if isinstance(st, (int, float)) and st > 0:
                            meta["存档时间"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(st / 1000))
                        return meta
        except Exception:
            pass
    f = latest("*_pid24.json")
    if f:
        try:
            d = json.load(open(f, encoding="utf-8"))
            resp = d.get("resp") or {}
            fj = (resp.get("data") or {}).get("fileJson")
            if fj:
                slots = json.loads(fj).get("gamedata", {})
                for k, v in slots.items():
                    if isinstance(v, dict) and v.get("guohao"):
                        return {"槽位": _slot_name(k), **v}
        except Exception:
            pass
    return {}

_DS_CACHE = {"fp": None, "val": (None, None)}

def deep_state():
    """尝试从所有捕获里解出深度状态 (含 localStorage 转储的 game_* 本地/云档)。
    按最新捕获文件指纹(mtime+size)做进程内缓存——解档+展开要上百 ms,
    brief/roster/live_diff/rebuild 都走这里,同状态重复解纯属浪费。

    M2 起：**存档权威层优先** —— save_store（本机 core 持有的正式档）有档就用它，
    没有才退回捕获转储。这样御笔写了什么，agent 与面板立刻看到什么。
    """
    import state_decoder as sd
    try:
        import save_store as _ss
        got = _ss.deep_state_from_store()
        if got and got[0] is not None:
            return got
    except Exception:
        pass
    fs = sorted(glob.glob(os.path.join(CAP, "*.json")), key=os.path.getmtime, reverse=True)
    if not fs:
        return None, None
    try:
        st = os.stat(fs[0])
        fp = (fs[0], st.st_mtime_ns, st.st_size)
    except OSError:
        fp = None
    if fp and _DS_CACHE["fp"] == fp:
        return _DS_CACHE["val"]
    for f in fs:
        try:
            cap = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        try:
            b64 = sd._find_b64(cap)
            if b64:
                result = (sd.decode_state(b64), os.path.basename(f))
                if fp:
                    _DS_CACHE.update(fp=fp, val=result)
                return result
        except Exception:
            continue
        # localStorage 转储: 选「活动档」(指针槽优先,多档并存字典序会挑错)
        try:
            picked = sd.pick_game_archive(cap.get("entries") or {})
            if picked:
                slot, arch = picked
                for ak, av in arch.items():
                    if ak.startswith("data_") and isinstance(av, str) and len(av) > 500:
                        result = (sd.decode_state(av), f"{os.path.basename(f)}:{slot}")
                        if fp:
                            _DS_CACHE.update(fp=fp, val=result)
                        return result
        except Exception:
            continue
    return None, None

def minister_names():
    p = os.path.join(ROOT, "tables", "cd_Actors__mingchen.json")
    if os.path.exists(p):
        try:
            tbl = json.load(open(p, encoding="utf-8"))
            return {str(r.get("id")): r.get("name") for r in map(dict, tbl.values())
                    if isinstance(r, dict) and r.get("name")}
        except Exception:
            pass
    return {}

def events(n=12):
    pm = {}
    try:
        pm = json.load(open(os.path.join(ROOT, "proto_map.json"), encoding="utf-8"))
    except Exception:
        pass
    out = []
    try:
        lines = open(os.path.join(ROOT, "reqlog.txt"), encoding="utf-8", errors="ignore").read().splitlines()
        for ln in reversed(lines[-3000:]):
            m = re.search(r"pid=(\d+)", ln)
            if m:
                pid = m.group(1)
                out.append({"pid": int(pid), "msg": pm.get(pid, ["?"])[0], "raw": ln[:110]})
                if len(out) >= n:
                    break
    except Exception:
        pass
    return out

def court(deep, names):
    """朝堂: 展开后的 dataMap -> 朝臣列表"""
    if not deep:
        return []
    rm = deep.get("roleManagr") or {}
    dm = rm.get("dataMap") or []
    court = []
    for r in dm:
        if not isinstance(r, dict):
            continue
        entry = {k: v for k, v in r.items() if any(t in k for t in ("name", "zhongcheng", "yexin", "guanzhi", "paixi", "shihao", "mingren")) or k == "id"}
        mid = str(r.get("mingren") or r.get("id") or "")
        if mid in names:
            entry.setdefault("表名", names[mid])
        if entry:
            court.append(entry)
    return court[:80]

def recent_events(n=10):
    """进行时近情: live_diff 落的事件流尾部(六百里加急同源)"""
    try:
        lines = open(os.path.join(ROOT, "live_events.jsonl"), encoding="utf-8", errors="ignore").read().splitlines()
        return [json.loads(x) for x in lines[-n:] if x.strip()]
    except Exception:
        return []

def rebuild():
    deep, src = deep_state()
    names = minister_names()
    brief = {
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "数据源": src or "尚无深度状态(仅槽位元数据+事件流)",
        "大势": slot_meta(),
        "事件流": events(),
        "近情": recent_events(),
    }
    if deep:
        uim = deep.get("UserInfoManager")
        if isinstance(uim, dict):
            brief["皇帝"] = {k: uim.get(k) for k in
                             ("xing", "name", "huangwei", "zhili", "wuli", "meili", "jiankang",
                              "kuaile", "money", "year", "season", "month") if k in uim}
        c = court(deep, names)
        brief["朝堂"] = c
        city = deep.get("cityMap")
        if isinstance(city, list):
            brief["城池兵力样例"] = [x for x in city if isinstance(x, dict) and x.get("_zongbing")][:8]
        info = deep.get("InfoManager")
        if isinstance(info, dict):
            brief["InfoManager键"] = list(info.keys())[:20]
    json.dump(brief, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # 各阁臣兜底简报同步刷新(manifest 人设「或读 briefs/<agent>.json」的备选数据源,不能停在上次手动生成)
    if deep:
        try:
            import agents
            for aid in agents.AGENTS:
                agents.write_brief(aid, deep, src)
        except Exception:
            pass
    return brief

if __name__ == "__main__":
    b = rebuild()
    print("chancellor_brief.json 已生成")
    print(json.dumps({k: (v if not isinstance(v, (list, dict)) else f"<{type(v).__name__} len={len(v)}>") for k, v in b.items()}, ensure_ascii=False, indent=1))
