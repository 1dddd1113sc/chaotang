# -*- coding: utf-8 -*-
"""mapview.py —— 大地图（势力分布 + 军团），原版 MapUI 的离线可行切片

口径说明（重要，别当成「原版有的」）
------------------------------------
原版大地图的**地理布局**在静态资源 `resource/assets/map/<场景>.json`（含 `cityList` 153 城
的 `position/neighbor/culture` 与 `mapList` 3900 地形格）。实测：

  · 本档 `UserInfoManager.mapModelId = -1`，`city.rowIndex/colIndex` 全为 **-1**，`x/y` 全为 0
    —— **存档里没有坐标**；
  · mirror 里只有 `3_yz_mingchengzu.json`（亚洲图，153 城），与本档 92 城（罗马/火罗/上京…）
    的城名**只交集 2 个** —— **不是同一张图**。

故本模块做的是**数据驱动**的势力分布图：按归属国分组城市、并列军团与出征闸门状态。
不做伪地理坐标（那会编造）。

⚠ 更正（原「离线资源亦无本场景地图布局」这句是**错的**）：
`mirror/game/resource/assets/map/3_yz_mingchengzu.json` 确实存在且完整
（78 列 × 50 行 = 3900 格、153 城、neighbor 图连通、17 条有向边）。
所以场景布局**有**数据，只是**不是本档那张图**（城名只交集 2 个）。
布局逻辑已单独落在 `mapgen.py`（格子/城索引、neighbor 图 BFS 寻路、
move_by_step、连通性校验），由 `/api/state/map` 的 `layout` 字段返回。
本模块（`mapview`）仍只管势力/军团视角。

原版出征闸门（`JunTuanManager.isAllowWar` 六道，逐条搬）
--------------------------------------------------------
  ① 有主将            ② 将领数 roles.length >= 2      ③ 三军将领已配
  ④ 战阵兵额 armyNum != 0                              ⑤ isSoldierEnough != 0
  ⑥ 士气 `shiqi > 5`（原文 `getJunTuanAttrValue(t, shiqi) <= 5` → 「士气不足，无法开战」）
回合上限：老模型 `fightTenResult(...,6)` 与专家模型 `fightHuiHeMax` 都写死 **6**。
"""
import os

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))

MAX_FIGHT_ROUNDS = 6        # 原版写死 6 回合
SHIQI_MIN = 5               # 士气 <= 5 禁战


def _num(v, d=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else d


def _armies(deep):
    """本国军团（guishu==1）列表。"""
    out = []
    for grp in (deep.get("userjunTuan") or []):
        if not isinstance(grp, dict):
            continue
        for item in (grp.get("junTuanMap") or []):
            d = (item or {}).get("data") if isinstance(item, dict) else None
            if not isinstance(d, dict):
                continue
            if _num(d.get("guishu", grp.get("countryId", 1))) != 1:
                continue
            out.append(d)
    return out


def army_brief(a):
    """军团摘要（含出征六闸初判）。

    对齐原版 `JunTuanManager.isAllowWar(config, juntuan)`：
      config  = 战阵配置（generals 阵列，每项 {role, bingzhong, armyNum}）
      juntuan = 军团（jiangling / roles / shiqi / jundui …）

    六闸逐条：
      jiangling 未配                → 「暂未配置主将」
      roles.length < 2             → 「当前已无可用将军」
      isAllocGenerals(config)      → 「请配置三军将领」（任一战阵项无 role）
      任一战阵 armyNum == 0         → 「战阵内未配置足够士兵，请拨给兵力」
      isSoldierEnough 不通过        → 「可用兵力不足」
      shiqi <= 5                   → 「士气不足，无法开战」

    ⚠ 实测修正：本国军团（如吴三桂）的 `bingzhongs` 可以是 **`{}`**，兵力在 `jundui`
      上；原版这道闸看的是**战阵 generals 的 armyNum**，不是 `bingzhongs`。
      旧版以 `bingzhongs` 为空判「战阵兵额未配」，对真实存档是**误判**。
    """
    generals = a.get("generals") or []
    roles = a.get("roles") or []
    bingzhongs = a.get("bingzhongs") or {}
    shiqi = _num(a.get("shiqi"))
    gates = []
    if not (a.get("roleId") or a.get("roleName")):
        gates.append("未配主将")
    if len(roles) < 2:
        gates.append("将领不足（需 ≥2）")
    # 有 generals 时按 generals 判战阵；没有则只要军团本身有兵额/兵力即算配齐
    if generals:
        if any(not (g or {}).get("role") for g in generals):
            gates.append("战阵有未配将领之阵")
        elif all(_num((g or {}).get("armyNum")) == 0 for g in generals):
            gates.append("战阵兵额未配")
    elif not bingzhongs and not _num(a.get("bingzhong")):
        if _num(a.get("jundui")) <= 0:
            gates.append("战阵兵额未配")
    if _num(a.get("jundui")) <= 0:
        gates.append("可用兵力为 0")
    if shiqi <= SHIQI_MIN:
        gates.append(f"士气不足（{shiqi}≤{SHIQI_MIN}）")
    return {
        "id": a.get("id"),
        "名": a.get("name") or a.get("roleName") or "（无名军团）",
        "主将": a.get("roleName") or "",
        "兵力": _num(a.get("jundui")),
        "上限": _num(a.get("maxjundui")),
        "士气": shiqi,
        "军心": _num(a.get("_wending")),
        "训练": _num(a.get("_xunlian")),
        "攻击": _num(a.get("gong")),
        "防御": _num(a.get("fangyu")),
        "移动": _num(a.get("yidong")),
        "行军力": _num(a.get("moveForce")),
        "所在城": a.get("chengshi_id"),
        "目标城": a.get("atkCity") if _num(a.get("atkCity"), -1) >= 0 else None,
        "可战": len(gates) == 0,
        "不可战因": gates,
    }


def cities(deep, limit=None):
    """城池按归属分组。归属国名从 `shiLiMap` 取（guishu=1 即本国）。"""
    deep = deep or {}
    uim = deep.get("UserInfoManager") or {}
    names = {}
    for c in (deep.get("shiLiMap") or []):
        if isinstance(c, dict) and c.get("id") is not None:
            names[c["id"]] = c.get("name") or f"势力{c['id']}"
    groups = {}
    for c in (deep.get("cityMap") or []):
        if not isinstance(c, dict):
            continue
        g = _num(c.get("guishu"), -1)
        row = {
            "id": c.get("id"),
            "名": c.get("name"),
            "类型": c.get("type"),
            "人口": _num(c.get("renkou")),
            "壮丁": _num(c.get("zhuangding")),
            "兵力": _num(c.get("jundui")),
            "兵力上限": _num(c.get("maxjundui")),
            "民心": _num(c.get("_minxin", c.get("minxin"))),
            "治安": _num(c.get("zhian")),
            "练兵": _num(c.get("_xunlian")),
            "城防": _num(c.get("fangyu")),
            "据点": bool(c.get("zhandian")),
            "州": c.get("lalong") or "",
        }
        groups.setdefault(g, []).append(row)
    out = []
    for g, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        rows.sort(key=lambda r: -r["兵力"])
        out.append({
            "归属": g,
            "势力": "本国" if g == 1 else (names.get(g) or f"势力{g}"),
            "本国": g == 1,
            "城数": len(rows),
            "总兵力": sum(r["兵力"] for r in rows),
            "总人口": sum(r["人口"] for r in rows),
            "城": rows[:limit] if limit else rows,
        })
    return out


def map_state(deep):
    """大地图快照（供 /api/state/map 与前端 MapView）。"""
    deep = deep or {}
    uim = deep.get("UserInfoManager") or {}
    arms = [army_brief(a) for a in _armies(deep)]
    grps = cities(deep)
    own = next((g for g in grps if g["本国"]), None)
    return {
        "坐标": {
            "有": False,
            "说明": ("存档无坐标（mapModelId=-1、rowIndex/colIndex=-1）。"
                     "场景地图布局**有**数据（mirror/.../assets/map/，78×50=3900 格 / 153 城），"
                     "但不是本档这张图（城名只交集 2 个），故本档仍按势力分组呈现；"
                     "场景布局见 /api/state/map 的 layout 字段（mapgen.py）"),
        },
        "回合": _num(uim.get("huihe")),
        "inspection": deep.get("inspection"),
        "inspectionResult": deep.get("inspectionResult"),
        "inspectionReport": deep.get("inspectionReport"),
        "军团": arms,
        "上次战报": deep.get("campaignReport"),
        "连续战报": deep.get("campaignHistory") or [],
        "可战军团": len([a for a in arms if a["可战"]]),
        "出征上限回合": MAX_FIGHT_ROUNDS,
        "士气下限": SHIQI_MIN,
        "势力": grps,
        "本国": {"城数": own["城数"] if own else 0,
                 "总兵力": own["总兵力"] if own else 0,
                 "总人口": own["总人口"] if own else 0},
        "天下城数": sum(g["城数"] for g in grps),
    }


if __name__ == "__main__":
    import json
    import sys
    sys.path.insert(0, ROOT)
    import make_brief
    deep, src = make_brief.deep_state()
    print("数据源:", src)
    st = map_state(deep)
    print("本国:", st["本国"], "| 天下城数:", st["天下城数"])
    print("军团:", len(st["军团"]), "可战:", st["可战军团"])
    for a in st["军团"]:
        print(f"   {a['名']} 兵{a['兵力']} 士气{a['士气']} 军心{a['军心']} 训练{a['训练']} "
              f"可战={a['可战']} {a['不可战因']}")
    print("\n势力（前 6）:")
    for g in st["势力"][:6]:
        print(f"   {g['势力']:<10} 城 {g['城数']:>3} 兵 {g['总兵力']:>9,} 人口 {g['总人口']:>10,}")
    print("\n坐标说明:", st["坐标"]["说明"])
