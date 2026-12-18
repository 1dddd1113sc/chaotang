# -*- coding: utf-8 -*-
"""深度状态解压器: 解码游戏的 zip_base64 存档 blob 并展开压缩的角色字段
用法: python state_decoder.py <schema_capture/xxx_pid22.json> [输出.json]
      python state_decoder.py --b64 <base64字符串>
来源: main.min.js  DataCompress.zipBase64 (JSZip: DEFLATE-9, 内含单文件 "data")
      SaveManager.getuserInfoStr -> {data_ver, game_ver, gamedata, __compress__:"zip_base64", __compressContent__}
      parseServerData -> roleManagr.dataMap.map(decompressRole)
      DataCompress.compressRoleKey -> cd_role.compress 表 (id->key) 压缩
      DataCompress.compressRole  -> roleKeys 长名表, 键 "_<index>"
"""
import base64, io, json, os, re, sys, zipfile
import io
import zipfile

TS_ROOT = os.path.dirname(os.path.abspath(__file__))
# 键名环册(tables)与游戏底册(mirror)是随代码分发的静资产,须随模块定位;
# 不随 YZG2_ROOT(数据根:转储/快照/暂存)走——测试/运维把根指到临时目录时表册不能跟着丢
TABLES = os.path.join(TS_ROOT, "tables")
# main.js 文件名带构建时间戳,不写死: 取 mirror/game/ 下最新的 main_*.min.js
_MAINS = sorted([f for f in os.listdir(os.path.join(TS_ROOT, "mirror", "game"))
                 if re.match(r"main_.*\.min\.js$", f)]) if os.path.isdir(os.path.join(TS_ROOT, "mirror", "game")) else []
MAIN_JS = os.path.join(TS_ROOT, "mirror", "game", _MAINS[-1]) if _MAINS else ""

def unzip_save(b64: str) -> dict:
    raw = base64.b64decode(b64)
    zf = zipfile.ZipFile(io.BytesIO(raw))
    names = zf.namelist()
    txt = zf.read("data").decode("utf-8") if "data" in names else zf.read(names[0]).decode("utf-8")
    return json.loads(txt)

_RINGS_CACHE = None

def load_role_rings():
    """cd_role__compress: id->key; roleKeys: 代码内长名表 -> "_<idx>":name
    结果静态不变,进程内缓存——实测每次重读表+正则扫 13.6MB main.js 要 90ms,
    decode/compress 每次都调,不缓存则每次工具调用白烧一遍。"""
    global _RINGS_CACHE
    if _RINGS_CACHE is None:
        _RINGS_CACHE = _load_role_rings_impl()
    return _RINGS_CACHE

def _load_role_rings_impl():
    ring = {}
    p = os.path.join(TABLES, "cd_role__compress.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as table:
            rows = json.load(table)
        for _, row in rows.items():
            if isinstance(row, dict) and "id" in row and "key" in row:
                try:
                    ring[int(row["id"])] = row["key"]
                except Exception:
                    pass
    long_keys = {}
    try:
        with open(MAIN_JS, encoding="utf-8", errors="ignore") as source:
            s = source.read()
        m = re.search(r"this\.roleKeys=\[(.*?)\]", s, re.S)
        if m:
            keys = re.findall(r'"([^"]+)"', m.group(1))
            long_keys = {f"_{i}": k for i, k in enumerate(keys)}
    except Exception:
        pass
    return ring, long_keys

def expand_role(obj: dict, ring: dict, long_keys: dict) -> dict:
    out = {}
    for k, v in obj.items():
        if k in long_keys:
            out[long_keys[k]] = v
        elif isinstance(k, str) and k.lstrip("-").isdigit() and int(k) in ring:
            out[ring[int(k)]] = v
        else:
            out[k] = v
    return out

def pick_game_archive(entries):
    """从 localStorage 转储 entries 里选「游戏当前活动档」。返回 (slot, arch) 或 None。
    选「真实游玩进度」= title_<slot> 里 s_time(存档毫秒戳)最新的档:
    每月自动档(100号)刷新 s_time 但 <uid>_gameArchive 指针不动,指针不再可靠,
    仅在所有档都缺 s_time/date 时才退指针槽,再退第一个。"""
    parsed = {}
    for k, v in (entries or {}).items():
        if not (k.startswith("game_") and isinstance(v, str) and v.startswith("{") and len(v) > 1000):
            continue
        try:
            arch = json.loads(v)
        except Exception:
            continue
        if isinstance(arch, dict) and any(a.startswith("data_") for a in arch):
            parsed[k] = arch
    if not parsed:
        return None
    pointer = None
    for k, v in (entries or {}).items():
        if k.endswith("_gameArchive") or k == "gameArchive":
            slot = "game_" + str(v)
            if slot in parsed:
                pointer = slot

    def tkey(slot, arch):
        m = re.search(r"_(\d+)$", slot)
        if not m:
            return (0, "")
        try:
            t = json.loads(arch.get("title_" + m.group(1)) or "{}")
            st = t.get("s_time")
            if isinstance(st, (int, float)) and st > 0:
                return (2, str(int(st)))
            d = str(t.get("date", ""))
            return (1, d) if d else (0, "")
        except Exception:
            return (0, "")
    best = max(parsed, key=lambda s: tkey(s, parsed[s]))
    if tkey(best, parsed[best])[0] == 0 and pointer:
        return pointer, parsed[pointer]
    return best, parsed[best]

def compress_role(obj: dict, ring: dict, long_keys: dict) -> dict:
    """expand_role 的逆: 长名键 -> 数字压缩键(cd_role.compress 主表), 与游戏存储同构。
    只走 ring 一套(数字键): 角色字段实测为数字键压缩, _N 索引键(roleKeys)与其长名 131 项重叠,
    若两套都逆会非单射回退成 _N; ring 为单位主表, 故据此唯一逆。"""
    ring_inv = {v: str(k) for k, v in ring.items()}
    out = {}
    for k, v in obj.items():
        out[ring_inv.get(k, k)] = v
    return out

def _uim_key(state: dict) -> str | None:
    """存档里这批全局字段的键名是 `UserInfoManager`（游戏用 ["User","InfoManager"].join("") 拼出来）。
    旧代码写死 "InfoManager" —— 实测该键不存在，随从(suicong)从未被展开过。
    这里两个都认，优先 UserInfoManager。"""
    if isinstance(state.get("UserInfoManager"), dict):
        return "UserInfoManager"
    if isinstance(state.get("InfoManager"), dict):
        return "InfoManager"
    return None


# 存进存档的角色引用字段：decode 时展开成长名键，compress 时必须压回去，
# 否则往返会膨胀（实测漏了 cityMap 会造成 14,760 条差异）。
_CITY_ROLE_FIELDS = ("_zongbing", "_zhifu", "_tongpan")

# 角色内**嵌套的角色结构**字段（同一套 cd_role.compress 键空间）。
# 实测 `role.nubi[i]` 是完整角色形态（有 name/age/sex/nubi_id/nuBiIndex/zhuangtai…），
# 内层仍是数字压缩键；只展开外层的话，逻辑与 UI 都读不到中文键。
_NESTED_ROLE_FIELDS = ("nubi", "zinv", "duixiang", "init_duixiang", "xiaoqie", "_xiaoqie")


def _map_nested(obj, fn):
    """对角色内嵌的角色列表逐条应用 fn（list/dict 两种形态都吃）。"""
    if not isinstance(obj, dict):
        return
    for f in _NESTED_ROLE_FIELDS:
        v = obj.get(f)
        if isinstance(v, list):
            obj[f] = [fn(x) if isinstance(x, dict) else x for x in v]
        elif isinstance(v, dict):
            obj[f] = fn(v)


def compress_state(state: dict) -> dict:
    """写回前把 decode_state 展开的角色长名键压回数字键(与游戏存档同构)。

    ⚠ 必须与 decode_state 严格互逆：decode 展开了几处，这里就要压回几处。
    当前展开点：roleManagr.dataMap、UserInfoManager.suicong、
                cityMap[*]._zongbing/_zhifu/_tongpan、role.nubi[*]
    """
    ring, long_keys = load_role_rings()
    def _c(role):
        if not isinstance(role, dict):
            return role
        result = dict(role)
        _map_nested(result, _c)
        return compress_role(result, ring, long_keys)
    _map_state_roles(state, _c)
    return state

def _map_state_roles(state, transform):
    """Apply one recursive role conversion to every documented role root."""
    manager = state.get("roleManagr")
    if isinstance(manager, dict) and isinstance(manager.get("dataMap"), list):
        manager["dataMap"] = [transform(role) for role in manager["dataMap"]]
    info_key = _uim_key(state)
    if info_key and isinstance(state[info_key].get("suicong"), list):
        state[info_key]["suicong"] = [transform(role) for role in state[info_key]["suicong"]]
    cities = state.get("cityMap") or []
    if isinstance(cities, dict):
        cities = cities.values()
    for city in cities:
        if not isinstance(city, dict):
            continue
        for field in _CITY_ROLE_FIELDS:
            if isinstance(city.get(field), dict):
                city[field] = transform(city[field])


def decode_state(b64: str) -> dict:
    state = unzip_save(b64)
    ring, long_keys = load_role_rings()
    def _e(role):
        if not isinstance(role, dict):
            return role
        # Expand the outer keys first, then find and recurse into role fields.
        result = expand_role(role, ring, long_keys)
        _map_nested(result, _e)
        return result
    _map_state_roles(state, _e)
    return state


def encode_state(state: dict) -> str:
    """把解码后的 state 编回游戏可读的存档串（base64(zip("data": json))）。

    ⚠ 这是**唯一正确的写档编码**。此前 `api.py` 等处用
    `hasattr(sd,"encode_state")` 兜底到 `json.dumps(deep)`，会把裸 JSON 写进
    `arch["data_100"]` —— 游戏与原 decode 都按 base64→zip 读，写一次就废档
    （实测档文件 231KB → 1.85MB，decode 直接 ValueError）。
    调用方应先 `compress_state(state)` 再 `encode_state(state)`。
    """
    if hasattr(state, "get") and _uim_key(state):
        pass
    payload = json.dumps(state, ensure_ascii=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("data", payload)
    return base64.b64encode(buf.getvalue()).decode()

def _find_b64(obj, depth=0):
    if depth > 6:
        return None
    if isinstance(obj, str) and len(obj) > 200 and re.fullmatch(r"[A-Za-z0-9+/=\s]+", obj[:512] or ""):
        try:
            base64.b64decode(obj[:256], validate=False)
            return obj
        except Exception:
            return None
    if isinstance(obj, dict):
        if obj.get("__compress__") == "zip_base64" and obj.get("__compressContent__"):
            return obj["__compressContent__"]
        for k in ("fileJson", "str", "__compressContent__"):
            if k in obj:
                r = _find_b64(obj[k], depth + 1)
                if r:
                    return r
        for v in obj.values():
            r = _find_b64(v, depth + 1)
            if r:
                return r
    if isinstance(obj, list):
        for v in obj[:50]:
            r = _find_b64(v, depth + 1)
            if r:
                return r
    return None

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    if sys.argv[1] == "--b64":
        b64 = sys.argv[2]
    else:
        cap = json.load(open(sys.argv[1], encoding="utf-8"))
        b64 = _find_b64(cap)
        if not b64:
            print("该文件里没找到 zip_base64 blob")
            return
    state = decode_state(b64)
    out = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2].endswith(".json") else "deep_state_decoded.json"
    if not os.path.isabs(out):
        out = os.path.join(TS_ROOT, "schema_capture", out)
    json.dump(state, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("解码完成 →", out)
    rm = state.get("roleManagr", {})
    dm = rm.get("dataMap") if isinstance(rm, dict) else None
    if isinstance(dm, list):
        print(f"roleManagr.dataMap: {len(dm)} 个角色")
        for r in dm[:3]:
            print("  样例:", json.dumps(r, ensure_ascii=False)[:200])
    print("顶层键:", list(state.keys())[:20])

if __name__ == "__main__":
    main()
