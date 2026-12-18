# -*- coding: utf-8 -*-
"""摘要头锚点：在位重臣 + 官职空缺概览
目标：用最小 token 提供"防杜撰"的关键人工锚点。
"""
import sys, os, json

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
os.environ.setdefault("YZG2_ROOT", _ROOT)


def _office_names():
    """官职号 -> 名（复用 agents._office_names，朝臣表）"""
    try:
        import agents
        return agents._office_names()
    except Exception:
        return {}


def _office_meta():
    """官职号 -> {name, pinji, gongzi}；按俸禄(gongzi)作重要性代理指标"""
    p = os.path.join(os.environ.get("YZG2_ROOT", _ROOT),
                     "tables", "cd_positions__officerGuanZhi.json")
    try:
        with open(p, encoding="utf-8") as f:
            t = json.load(f)
        return {int(k): v for k, v in t.items() if isinstance(v, dict)}
    except Exception:
        return {}


def key_holders(deep, limit=12):
    """在位重臣锚点：按官职俸禄(重要性代理)降序，取前 N 名在职朝臣。
    输出 [名, 官职] 紧凑两元组，token 极省。
    """
    if not deep:
        return []
    meta = _office_meta()
    dm = ((deep.get("roleManagr") or {}).get("dataMap")) or []

    rows = []
    for r in dm:
        if not (isinstance(r, dict) and r.get("guanzhi") and r.get("name")):
            continue
        if r.get("type") != 1:          # 只取朝臣
            continue
        gid = r.get("guanzhi")
        m = meta.get(gid) or {}
        offname = m.get("name") or str(gid)
        pay = m.get("gongzi") or 0
        rows.append((-pay, offname, r.get("name")))

    rows.sort()                         # 俸禄高者在前
    seen = set()
    out = []
    for _pay, offname, nm in rows:
        if offname in seen:
            continue
        seen.add(offname)
        out.append([nm, offname])
        if len(out) >= limit:
            break
    return out


def vacant_brief(deep, limit=8):
    """空缺官职概览：只给数量 + 前 N 个名字"""
    try:
        import agents
        v = agents.vacant_offices(deep, top=limit)
        return v
    except Exception:
        return {}


def chronicle(deep, keys=None):
    """本朝记事（EventLockMap 白名单）：'本朝已 N 次' 的限频闸门。

    只挑有对话意义的键——全量 40 个键进 prompt 纯属浪费；
    '首次/N 次'条件都查这里，agent 知道了就不会重复奏请首开。
    """
    DEFAULT_KEYS = [
        ("keJvNum", "科举"),
        ("xuanXiuNum", "选秀"),
        ("congxingNum", "幸进"),
        ("renCaiNum", "得士"),
        ("totalFightNum", "战事"),
        ("totalDieNum", "逝亡"),
        ("bornHuangsiNum", "皇嗣诞"),
        ("kaoshangNum", "犒赏"),
    ]
    el = (deep or {}).get("EventLockMap") or {}
    if not isinstance(el, dict):
        return {}
    out = {}
    for k, label in (keys or DEFAULT_KEYS):
        v = el.get(k)
        if v is None:
            continue
        if isinstance(v, bool):
            out[label] = "已首开" if v else "未首开"
        else:
            try:
                out[label] = int(v)
            except Exception:
                pass
    return out


def _country_wending(deep):
    """朝局真身：`countryMap[1].wending`（本国）。

    原版考核链：`CountryManager.updateCountryPingJia` 把「皇威 / 中枢臣平均忠诚」
    折成 wending；`setQianChaoBtsStatus` / `setBachaoBumen` 都读它。
    重建版此前用「皇威 + 均忠诚×5」自造近似，那不是原版函数（见 docs/orig_deep/11 §4、14）。
    """
    for c in (deep.get("countryMap") or []):
        if isinstance(c, dict) and c.get("id") == 1:
            w = c.get("wending")
            if isinstance(w, (int, float)) and not isinstance(w, bool):
                return int(w)
    return None


def court_stability(deep):
    """朝局稳定：**优先读原版字段 `countryMap[1].wending`**。

    读不到（老档/剧本未写）才退回近似值，并在结果里标明 `口径`，调用方不会误当原值。
    原版语义（见 docs/orig_deep/11 §4）：
      <800 只是内阁献策池的刷出条件（**不是部门置灰**）
      <500 且 nandu>=2 → setBachaoBumen 随机瘫 pick((500-w)/100) 个部门
      <200 且 nandu>=4 → 特殊国策
    """
    if not deep:
        return {"值": None, "警示": ""}
    uim = deep.get("UserInfoManager") or {}
    hw = uim.get("huangwei")
    w = _country_wending(deep)
    if w is not None:
        est, how = w, "原版字段 countryMap[1].wending"
    else:
        # 本档 `countryMap` 键**整个缺失**。原版此时走
        #   `init_c_wending = getSaveData("2") ?? 1e3`（缺省 **1000**）→ `wending = init_c_wending||0`
        # 即**朝局默认 1000（尚稳）**，而不是 0。
        # ⚠ 此前回退到 0，会误报「朝局崩坏（<200）：可行特殊国策」——方向反了。
        est, how = 1000, "存档无 wending（原版 init_c_wending 缺省 1000）"
    nandu = uim.get("nandu")
    nandu = int(nandu) if isinstance(nandu, (int, float)) and not isinstance(nandu, bool) else 0
    warn = ""
    if est is not None:
        if est < 200:
            # 原版：特殊国策还要求 nandu>=4（card_1845 闸）
            warn = ("朝局崩坏（<200）：可行特殊国策" if nandu >= 4
                    else f"朝局崩坏（<200）：但南渡 {nandu}<4，未触发特殊国策")
        elif est < 500:
            warn = "朝局倾危（<500）：罢朝在即，凡奏请先稳大局"
        elif est < 800:
            warn = "朝局未稳（<800）：内阁献策未开"
        else:
            warn = "朝局尚稳：诸司可照常进言"
    return {"值": est, "口径": how, "皇威": hw, "南渡": nandu, "警示": warn}


def build_anchor(deep, holder_limit=12, vacant_limit=6):
    """组装锚点块（供摘要头使用）"""
    holders = key_holders(deep, holder_limit)
    vac = vacant_brief(deep, vacant_limit)
    out = {"在位重臣": holders}
    if vac and vac.get("空缺职数"):
        out["官职空缺"] = {
            "总数": vac.get("空缺职数"),
            "前几": [x.get("官职") for x in (vac.get("空缺") or [])[:vacant_limit]],
        }
    # 朝局稳定（原游戏 isBan 闸门：wending<800 献策关）
    try:
        cs = court_stability(deep)
        if cs.get("值") is not None:
            out["朝局"] = cs
    except Exception:
        pass
    # 本朝记事（EventLockMap 白名单：本朝已 N 次）
    try:
        cn = chronicle(deep)
        if cn:
            out["本朝记事"] = cn
    except Exception:
        pass
    return out


if __name__ == "__main__":
    import make_brief
    from token_est import estimate_tokens
    deep, src = make_brief.deep_state()
    a = build_anchor(deep)
    s = json.dumps(a, ensure_ascii=False)
    print(json.dumps(a, ensure_ascii=False, indent=1))
    print("\n字符:", len(s), " token:", estimate_tokens(s))
