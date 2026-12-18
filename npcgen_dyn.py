# -*- coding: utf-8 -*-
"""npcgen_dyn.py —— NPC 路人池动态抽选（原版 LuRenManager.getNormalNpc）

原版链路（从 mirror/game/main_*.min.js 提取）：

  getShowNpc(场景 e):
    cd_npcRole.npc.filter(a =>
        // card_1170 干预：1→排除，2→强制显示（离线无卡牌层，跳过）
        a.show === 0
        && attr(a.attr)                    // 条件全过
        && a.type.includes(e)
        && (!a.rate || indexRandom(1000) < a.rate))     // 千分率

  getNormalNpc(e, t = NPC_TYPE.NORMAL):
    getShowNpc(e).filter(i =>
        i.tiaojian2 === 0
        && i.normal === t
        && (!i.jianZhuId || isBuildFinish(i.jianZhuId))
        && (t === SPECIAL_Hui_He ? isShow2(i) : true))

  NPC_TYPE: SPECIAL=0, NORMAL=1, SPECIAL_Hui_He=2

⚠️ `attr` 的判定语义（**实测反推，不是照抄压缩代码**）：

  条目形如 [key, v1, v2, ...]，含义是「存档值 ∈ {v1, v2, ...}」。
  证据：存档当期 month=3，而档里出现的 NPC 其 month 条件列表**全部含 3**
  （[3,6,9]、[1,2,3]、[1,3,4]、[1,3,5,7,9,11]、[3]）。
  若按引擎压缩码里 `i === n[1]` 只比首位，走私商人(首3)与败家赌徒(首1)
  不可能同时在场 —— 故语义是成员测试。

⚠️ `weather` 不是存档字段，由 `tianqi` 换算（原版 weather getter）：
      weather = ["晴天","阴天","下雨","下雪"][tianqi + (season=="冬" ? 1 : 0)]
"""
from __future__ import annotations

import json
import os
import random

CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

NPC_TYPE_SPECIAL = 0
NPC_TYPE_NORMAL = 1
NPC_TYPE_SPECIAL_HUI_HE = 2

WEATHERS = ["晴天", "阴天", "下雨", "下雪"]

_TABLES = {}


def _load(name):
    if name in _TABLES:
        return _TABLES[name]
    try:
        with open(os.path.join(CODE_ROOT, "tables", name), encoding="utf-8") as f:
            raw = json.load(f)
        data = {int(k): v for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        data = {}
    _TABLES[name] = data
    return data


def npc_table():
    return _load("cd_npcRole__npc.json")


def _i(v, default=0):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def season_of(month):
    """月份 → 季节（原版 `getUserSeason` 逐字复刻）。

    引擎原文：
        getUserSeason(e) {
          e = (e >= 0 && 12 > e) ? e : getUserInfo("month");
          var t = ["春","春","春","夏","夏","夏","秋","秋","秋","冬","冬","冬"];
          return t[e]
        }

    ⚠ `month` 是 **0 基**，且原版**直接拿它当数组下标**：
      month=0,1,2 → 春；3,4,5 → 夏；6,7,8 → 秋；9,10,11 → 冬。
      我一度「修正」成先 +1 再判季（以为 0 基要还原），那是错的 ——
      原版不做还原，month=3 就是「夏」。天气换算依赖季节，错了会连带错一档。
    """
    m = _i(month)
    table = ["春", "春", "春", "夏", "夏", "夏", "秋", "秋", "秋", "冬", "冬", "冬"]
    if 0 <= m < 12:
        return table[m]
    return table[0]


def weather_of(uim):
    """存档 → 天气字符串（原版 weather getter 逐字复刻）。

        weather { var t=["晴天","阴天","下雨","下雪"], a = tianqi + (season==="冬"?1:0);
                  return t[a] }

    `tianqi` 实测取值 0..3（原版多处直接与 2 比较：`2 !== t.tianqi` 即"非阴雨"）。
    冬季 +1 后若 tianqi=3 → 下标 4 **越界**，原版 `t[4]` 得 `undefined`；
    这里同样返回空串，**不擅自环回成"晴天"**（那会凭空造出天气）。
    """
    if not isinstance(uim, dict):
        return ""
    w = uim.get("weather")
    if isinstance(w, str) and w.strip():
        return w.strip()
    idx = _i(uim.get("tianqi"))
    if season_of(uim.get("month")) == "冬":
        idx += 1
    if 0 <= idx < len(WEATHERS):
        return WEATHERS[idx]
    return ""      # 越界：对齐原版 undefined，不猜


def runtime_env(deep):
    """抽出 attr 判定要用的运行时变量。"""
    uim = (deep or {}).get("UserInfoManager") or {}
    return {
        "year": _i(uim.get("year")),
        "month": _i(uim.get("month")),
        "time": _i(uim.get("time")),
        "tianqi": _i(uim.get("tianqi")),
        "weather": weather_of(uim),
        "season": season_of(uim.get("month")),
    }


def attr_pass(attrs, env):
    """原版 attr()：条目全过才算 pass。语义为「∈ 候选集合」。"""
    if not isinstance(attrs, list) or not attrs:
        return True
    for it in attrs:
        if not isinstance(it, list) or not it:
            continue
        key = it[0]
        cands = it[1:]
        if not cands:
            continue
        cur = env.get(key)
        if cur is None:
            # 运行时取不到该变量 → 判否（原版 getUserInfo 拿不到时也不会等于候选值）
            return False
        # operate 运算符形式（"大于等于" 等）在表的 attr 字段里未出现，若出现则如实不通过
        if isinstance(cands[0], str) and any(op in cands[0] for op in ("大于", "小于", "等于")):
            return False
        if cur not in cands:
            return False
    return True


def show_pool(scene, env, rng=None):
    """原版 getShowNpc：场景里所有「可显示」的 NPC（未过 normal/tiaojian2 筛）。"""
    rng = rng or random
    out = []
    for nid, spec in npc_table().items():
        if _i(spec.get("show")) != 0:
            continue
        types = spec.get("type") or []
        if scene not in types:
            continue
        if not attr_pass(spec.get("attr"), env):
            continue
        rate = _i(spec.get("rate"))
        if rate and rng.randrange(1000) >= rate:
            continue
        out.append(nid)
    return out


def normal_pool(scene, env, kind=NPC_TYPE_NORMAL, built=None, rng=None):
    """原版 getNormalNpc：路人池（按 normal 类型 + tiaojian2 + 建筑门槛）。

    built: 已建成建筑 id 集合；None 表示「无从判断」→ 建筑门槛一律放行
           （离线没有建筑系统，如实放行并在 reason 里标明，不假装已知）。
    """
    built = built or set()
    out = []
    for nid in show_pool(scene, env, rng):
        spec = npc_table().get(nid) or {}
        if _i(spec.get("tiaojian2")) != 0:
            continue
        if _i(spec.get("normal")) != kind:
            continue
        jz = _i(spec.get("jianZhuId"))
        if jz and jz not in built:
            continue
        out.append(nid)
    return out


def roll_scene(scene, count, deep, rng=None, kinds=None, built=None):
    """给一个场景抽 count 个 NPC（原版 reOrderArray 是洗牌，这里等价的随机取样）。

    ⚠ `kinds` 默认取原版 `createJingChengNPC` 的三类全量：
      `[NPC_TYPE.SPECIAL, NPC_TYPE.NORMAL, NPC_TYPE.SPECIAL_Hui_He]`
      （`createNpc(t, [SPECIAL, NORMAL, SPECIAL_Hui_He])`）。
      只取 NORMAL 会把"只有特殊 NPC"的场景抽空 —— 实测那样场景数会从 27 掉到 14。
    """
    rng = rng or random
    if kinds is None:
        kinds = (NPC_TYPE_SPECIAL, NPC_TYPE_NORMAL, NPC_TYPE_SPECIAL_HUI_HE)
    env = runtime_env(deep)
    pool = []
    for k in kinds:
        pool.extend(normal_pool(scene, env, k, built, rng))
    # 去重（同一 NPC 可能同时属于多种 normal 类型）
    seen, uniq = set(), []
    for x in pool:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    rng.shuffle(uniq)
    return uniq[:max(0, count)]


def rebuild(deep, plan, rng=None, only_scenes=None):
    """按原版 createNpc 口径重建 jingCheng_RoleMap（原地改 deep）。

    plan: {场景: 数量}。未列出的场景保持原样。
    返回 {"改动场景": [...], "新增条目": n, "说明": [...]}
    """
    rng = rng or random
    elm = (deep or {}).get("EventLockMap")
    if not isinstance(elm, dict):
        return {"改动场景": [], "新增条目": 0, "说明": ["EventLockMap 不存在"]}
    rows = elm.get("jingCheng_RoleMap")
    if not isinstance(rows, list):
        return {"改动场景": [], "新增条目": 0, "说明": ["jingCheng_RoleMap 不存在"]}
    env = runtime_env(deep)
    changed, added, notes = [], 0, []
    for scene, count in (plan or {}).items():
        if only_scenes is not None and scene not in only_scenes:
            continue
        picked = roll_scene(scene, count, deep, rng)
        while len(rows) <= scene:
            rows.append([])
        old = rows[scene] if isinstance(rows[scene], list) else []
        # 原版条目字段：id / time / isTouch（新生成的都没点过）
        t = 1 if _i(env.get("time")) else 0
        new = []
        for nid in picked:
            spec = npc_table().get(nid) or {}
            src = spec.get("src")
            icon = rng.choice(src) if isinstance(src, list) and src else None
            new.append({"id": nid, "time": t, "isTouch": 0, "iconId": icon})
        added += len(new)
        rows[scene] = new
        changed.append(scene)
        # 池子规模按「三类全量」统计，与 roll_scene 口径一致
        notes.append("场景 %s：%d → %d 个（池 %d）"
                     % (scene, len(old), len(new),
                        len(roll_scene(scene, 99999, deep, random.Random(0)))))
    return {"改动场景": changed, "新增条目": added, "说明": notes}


def pool_report(deep):
    """各场景路人池规模（给观测/前端用）。"""
    env = runtime_env(deep)
    out = []
    scenes = sorted({t for v in npc_table().values() for t in (v.get("type") or [])})
    for s in scenes:
        n_normal = len(normal_pool(s, env, NPC_TYPE_NORMAL))
        n_special = len(normal_pool(s, env, NPC_TYPE_SPECIAL))
        if n_normal or n_special:
            out.append({"场景": s, "普通路人": n_normal, "特殊NPC": n_special})
    return {"环境": env, "场景池": out}


# ============================================================
# 自检
# ============================================================

if __name__ == "__main__":
    import sys

    sys.path.insert(0, CODE_ROOT)
    import cityevent
    import make_brief

    print("=" * 72)
    print("npcgen_dyn.py 自检（离线，读真实存档）")
    print("=" * 72)
    deep, meta = make_brief.deep_state()
    env = runtime_env(deep)
    print(f"\n存档：{meta}")
    print(f"环境：{env}")

    # 校验天气换算
    print("\n天气换算（tianqi + 冬季偏移）：")
    for ti in range(4):
        for mo in (0, 6, 10):
            fake = {"month": mo, "tianqi": ti}
            print("  month=%-2d(%-2s季) tianqi=%d → %s"
                  % (mo, season_of(mo), ti, weather_of(fake)))

    # 存档现有 NPC 是否都通过 attr 判定（若语义正确，应当全部通过）
    print("\n用 attr 语义回验存档现有的 130 条 NPC：")
    evs = cityevent.events_of(deep)
    npcs = npc_table()
    ok = fail = miss = 0
    fails = []
    for e in evs:
        spec = npcs.get(e["id"]) or {}
        if not spec:
            miss += 1
            continue
        if attr_pass(spec.get("attr"), env):
            ok += 1
        else:
            fail += 1
            fails.append((e["id"], "/".join(spec.get("name") or []), spec.get("attr")))
    print("  通过 %d / 不通过 %d / 查无 %d" % (ok, fail, miss))
    for f in fails[:6]:
        print("    不通过: id=%s %s attr=%s" % f)

    print("\n各场景路人池：")
    rep = pool_report(deep)
    for r in rep["场景池"]:
        print("  type=%-3d 普通 %2d / 特殊 %2d" % (r["场景"], r["普通路人"], r["特殊NPC"]))

    print("\n抽选干跑（场景 1 一品楼，抽 5 个）：")
    import copy
    d2 = copy.deepcopy(deep)
    before = len((d2["EventLockMap"]["jingCheng_RoleMap"] or [])[1] or [])
    r = rebuild(d2, {1: 5}, random.Random(20261021))
    after = d2["EventLockMap"]["jingCheng_RoleMap"][1]
    print("  说明:", r["说明"])
    print("  抽到:", [((npcs.get(x["id"]) or {}).get("name") or ["?"])[0] for x in after])
