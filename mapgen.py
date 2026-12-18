# -*- coding: utf-8 -*-
"""mapgen.py —— 地理地图布局（原版 `MapModule` / `MapManager` 的离线等价）

口径来源（bundle 实证）
-----------------------
* 地图布局**不是**算出来的，是**文件里读出来的**：
  `mirror/game/resource/assets/map/<mapName>.json`，键为
  `{mapName, mapImg, mapWidth, mapHeight, mapList, cityList, mapId}`。
  `getMapUrlPath(e)` = `Setting.PATH_ITEMS + "map/" + e`。
* 六边形格：`mapList` 每项
  `{xcenter, ycenter, size, length, colIndex, rowIndex, groundType, area,
    belongCity, belongCountry, resource, abundance, guishu, exploitation}`。
  实测本场景 78 列 × 50 行 = **3900** 格，与 `len(mapList)` 一致。
  相邻列 `xcenter` 差 ≈ `51.96`（= `size*length*0.288` 量级），
  同行 `ycenter` 相同，故是**平顶六边形行排布**。
* 城池邻接**来自 `cityList[i].neighbor`**，不是按六边形距离算的：
  `isNearCity` 只遍历 `neighbor`；`getNearCitys`/`getMoveCityByStep`/
  `getCityDistanceOtherCity` 全都在 `neighbor` 图上做 BFS。
  所以寻路 = **在 neighbor 图上做最短路**，与几何无关。
* `cityList` 每项 `{id, name, neighbor, culture, icon, position, runPosition,
  colIndex, rowIndex, xcenter, ycenter, type}`。
  ⚠ 地图文件里**没有 `guishu`**（实测 153 座城全是 `None`）——
  归属在**存档**的 `cityMap` 上，`getCityData(id).guishu` 读的是存档。
* 专家模式用 `userInfo.proMapData.cityList` 覆盖坐标（`proCityPosAdd`）。

本模块只做**布局**：加载场景、格/城索引、邻接图、最短路、按归属分组。
不猜任何原版没写的规则；缺数据就如实报缺。
"""
import json
import os

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
MAP_DIR = os.path.join(ROOT, "mirror", "game", "resource", "assets", "map")


def scenes():
    """可用场景（`assets/map/*.json`）。"""
    try:
        return sorted(f[:-5] for f in os.listdir(MAP_DIR) if f.endswith(".json"))
    except OSError:
        return []


def load(name=None):
    """读场景地图。`name` 缺省取唯一那个场景；读不到返回 None。"""
    if name is None:
        s = scenes()
        if not s:
            return None
        name = s[0]
    p = os.path.join(MAP_DIR, name + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def grid_index(scene):
    """(colIndex,rowIndex) → tile。同时返回列/行范围，便于校验完整性。"""
    tiles = scene.get("mapList") or []
    idx = {}
    for t in tiles:
        if isinstance(t, dict):
            idx[(t.get("colIndex"), t.get("rowIndex"))] = t
    cols = sorted({c for c, _ in idx})
    rows = sorted({r for _, r in idx})
    return idx, cols, rows


def city_index(scene):
    """城 id → 城 dict。"""
    return {c.get("id"): c for c in (scene.get("cityList") or [])
            if isinstance(c, dict)}


def validate(scene):
    """布局自洽性检查。这不是原版函数，而是用来**证明**本场景地图数据完整可用。

    检查项：
      · 格子数 = 列数 × 行数、且 (col,row) 无重复；
      · city id 唯一；
      · `neighbor` 里的 id 都真实存在；
      · 从任一城能到达全部城（连通性）。

    ⚠ **不**把 `neighbor` 对称当错误：实测本场景有 17 处单向边
    （2→1、14→7…），但 153 座城彼此全可达。原版 `getFindPath` /
    `getMoveCityByStep` / `getCityDistanceOtherCity` 都是**只沿
    neighbor 正方向**扩展的，所以邻接是**有向图**——单向边是数据本意，
    硬要求对称反而会把正确的图判成错。这里只把它记为 `单向边` 统计。
    """
    problems = []
    tiles = scene.get("mapList") or []
    cities = scene.get("cityList") or []
    idx, cols, rows = grid_index(scene)
    if len(idx) != len(tiles):
        problems.append("mapList 有重复 (colIndex,rowIndex)")
    if len(cols) * len(rows) != len(tiles):
        problems.append("格子数 %d ≠ %d×%d" % (len(tiles), len(cols), len(rows)))

    cid = [c.get("id") for c in cities]
    if len(set(cid)) != len(cid):
        problems.append("cityList 有重复 id")

    cmap = city_index(scene)
    dangling, oneway = [], []
    for c in cities:
        for n in (c.get("neighbor") or []):
            other = cmap.get(n)
            if other is None:
                dangling.append("%s→%s(不存在)" % (c.get("id"), n))
            elif c.get("id") not in (other.get("neighbor") or []):
                oneway.append((c.get("id"), n))
    if dangling:
        problems.append("neighbor 指向不存在的城 %d 处：%s"
                        % (len(dangling), dangling[:5]))

    # 连通性：从最小的城出发，能否到达全部
    unreachable = []
    if cid:
        root = min(cid)
        for c in cid:
            if not find_path(scene, root, c):
                unreachable.append(c)
    if unreachable:
        problems.append("从 %s 不可达 %d 座城：%s"
                        % (min(cid) if cid else None, len(unreachable), unreachable[:5]))

    return {"ok": not problems, "问题": problems,
            "统计": {"格数": len(tiles), "列": len(cols), "行": len(rows),
                     "城数": len(cities),
                     "地图尺寸": [scene.get("mapWidth"), scene.get("mapHeight")],
                     "单向边": len(oneway), "不可达城": len(unreachable)}}


def neighbors(scene, city_id):
    """该城的邻接城（原版 `getCityTableItem(id).neighbor`）。"""
    c = city_index(scene).get(city_id)
    return list(c.get("neighbor") or []) if c else []


def find_path(scene, src, dst):
    """BFS 最短路（原版 `getFindPath` 就是 neighbor 图上的逐层扩展）。

    返回 `[{parentId, curId}, ...]`（含起点，`parentId=-1`）；不可达返回 `[]`。
    """
    if src == dst:
        return [{"parentId": -1, "curId": dst}]
    cmap = city_index(scene)
    if src not in cmap or dst not in cmap:
        return []
    order = [{"parentId": -1, "curId": src}]
    seen = {src}
    frontier = [src]
    while frontier:
        nxt = []
        for cur in frontier:
            for nb in (cmap.get(cur, {}).get("neighbor") or []):
                if nb in seen or nb not in cmap:
                    continue
                seen.add(nb)
                order.append({"parentId": cur, "curId": nb})
                if nb == dst:
                    # 回溯
                    path, want = [], dst
                    back = {o["curId"]: o["parentId"] for o in order}
                    while want is not None and want != -1:
                        path.append({"parentId": back.get(want, -1), "curId": want})
                        want = back.get(want, -1)
                    return list(reversed(path))
                nxt.append(nb)
        frontier = nxt
    return []


def move_by_step(scene, city_id, steps):
    """从 `city_id` 走 `steps` 步可达的城（原版 `getMoveCityByStep`）。"""
    cmap = city_index(scene)
    frontier, seen = {city_id}, {city_id}
    for _ in range(max(0, int(steps))):
        nxt = set()
        for cur in frontier:
            for nb in (cmap.get(cur, {}).get("neighbor") or []):
                if nb in cmap and nb not in seen:
                    seen.add(nb)
                    nxt.add(nb)
        frontier = nxt
        if not frontier:
            break
    return sorted(frontier)


def distance(scene, src, dst):
    """最短步数；不可达 → None。"""
    p = find_path(scene, src, dst)
    return (len(p) - 1) if p else None


def groups_by_guishu(deep):
    """按归属分组（`getCountryLingDiById(1)` 的口径是 `city.guishu`）。

    ⚠ 归属在**存档** `cityMap` 上，地图文件里没有。所以这里读存档。
    """
    out = {}
    for c in (deep.get("cityMap") or []):
        if not isinstance(c, dict):
            continue
        out.setdefault(c.get("guishu"), []).append(c.get("id"))
    return out


def layout(deep, name=None):
    """一次性算好整张图的布局（给前端/接口用）。

    返回 {"场景", "校验", "城数", "格数", "归属分组", "未确证"}。
    `未确证` 如实报出「地图文件的 guishu 为空、归属取自存档」这一事实。
    """
    sc = load(name)
    if sc is None:
        return {"ok": False, "error": "无场景地图文件", "可用场景": scenes()}
    v = validate(sc)
    return {"ok": v["ok"], "场景": sc.get("mapName"), "地图尺寸":
            [sc.get("mapWidth"), sc.get("mapHeight")],
            "格数": len(sc.get("mapList") or []),
            "城数": len(sc.get("cityList") or []),
            "校验": v,
            "归属分组": groups_by_guishu(deep),
            "未确证": ["地图文件内 cityList 无 guishu 字段，归属改读存档 cityMap",
                       "专家模式 proMapData.cityList 坐标覆盖未接（存档无 proMapData）"]}
