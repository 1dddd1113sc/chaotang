# -*- coding: utf-8 -*-
"""history.py —— 历史模式（帝卡选帝）

原版链路（逆向实证）
--------------------
1. **皇帝档案** `tables/cd_huangdi.json`（35 张）
   字段：name / introduction / level(1-5) / tiaojianId[] / imgUrl / type

2. **帝卡** `tables/cd_card__zdyz.json`（262 张，type 全为 0）
   字段：
     name          卡名（多数与 cd_huangdi 同名）
     lv            卡等级
     isHistory     是否历史卡（190 张）
     buff[]        挂载 buff id（cd_Buff__buff.json）
     itemAttr[]    开局属性指令（见下）
     roles[]       开局人物 [888, 4, 职类, 职级, 名臣id]
     qishu         气数
     desc1         完整效果说明（HTML 富文本，含【历史】【历史觉醒】段落）
     longTimeType[] 长期效果类型

3. **国家阵容** `tables/cd_card_country__<拼音>.json`（217 张）
   阵容里 id=1 是我方国家，含 _lingdi(城池id) / capital / _jundui / huangdi(国王名) …
   另有叛军(id=0) 与各国。

4. **城市表** `tables/cd_card_city__<朝代>.json`
   字段：id / name / position / neighbor / culture / type

5. **解锁条件** `tables/cd_tiaojian__tiaojian.json`（22 条）
   按 type 判定（民心/治安/灭国/统一/年龄/才艺…）

itemAttr 的语义（对照 desc1 明文核实）
--------------------------------------
  [1, key, val]                 设置 UserInfoManager[key] = val
  [888, 4, 前后缀, key, val]    带条件的设置（本版记录为条件项，不强解）

  已核实的 key：
    43 → money（国库银两）    32 → huangwei（皇威）
    25 → kuaile（快乐）        45 → daode（道德）
    29/30/31 → 城池农业/商业/矿业
    50 → 名臣率               24/26/28 → 其它加成
"""
from __future__ import annotations

import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or _HERE
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_TABLES = os.path.join(_ROOT, "tables")

# itemAttr key → UserInfoManager 字段（已核实项）
ATTR_KEY_MAP = {
    43: "money",
    32: "huangwei",
    25: "kuaile",
    45: "daode",
    29: "nongye",
    30: "shangye",
    31: "kuangye",
    50: "mingchenrate",
    24: "wenxue",
    26: "wuli",
    28: "caiyi",
}

# 解锁条件 type → 说明（cd_tiaojian__tiaojian.json 的 type 列）
TIAOJIAN_TYPES = {
    1: "大臣平均智慧 > 平均武力",
    2: "平均农业 ≥ 平均商业",
    3: "某属性 ≥ 阈值",
    6: "某兵种数量 ≥ 阈值",
    7: "第 N 年统一",
    8: "第一个灭的国家是 X",
    10: "名将数量 ≥ N",
    11: "使用了某张卡",
    12: "年龄到达 N 岁",
    13: "统一",
    14: "在位时间 < N 年",
    16: "才艺 > 文学、武术",
    19: "某属性 ≤ 阈值",
    22: "拥有男宠",
}


class HistoryError(Exception):
    """历史模式参数/数据错误。"""


_cache = {}


def _load(name):
    if name in _cache:
        return _cache[name]
    path = os.path.join(_TABLES, name)
    if not os.path.exists(path):
        _cache[name] = {}
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _cache[name] = data
    return data


def _strip_html(s):
    """desc1 是 HTML 富文本，转成可读纯文本（保留换行）。"""
    s = str(s or "")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&")
    return s.strip()


def _tiaojian_map():
    d = _load("cd_tiaojian__tiaojian.json")
    return {int(k): v for k, v in d.items() if isinstance(v, dict)}


def _zdyz_cards():
    d = _load("cd_card__zdyz.json")
    return {v.get("name"): v for v in d.values() if isinstance(v, dict) and v.get("name")}


def _chaodai_map():
    d = _load("cd_cardBagShop__chaodai.json")
    return {int(k): v for k, v in d.items() if isinstance(v, dict)}


def list_emperors(level=None, history_only=True, quality=None):
    """列出可选皇帝：**cd_card__zdyz 帝卡**为主表，拼上 cd_cardBagShop__chaodai。

    原版实证（main.min.js ``startGameSelectUI.showDialog``）::

        var a = cd_cardBagShop.chaodai.filter(… mode.indexOf(jubenId) …);
        var n = … || cd_cardBagShop.chaodai[getUseDiCardId()];
        if (n && -1 != n.juqing) t = getContentList(cd_jubenjuqing.lishi, n.juqing);

    即历史开局用的是 **zdyz 帝卡**（id 与 ``chaodai`` 同一套 id 空间，190/190 对齐），
    开局剧情的链头取 ``chaodai[id].juqing``。

    ⚠ 旧实现以 ``cd_huangdi``（35 条**结局称号**：周赧王/汉哀帝/溥仪…）为主表，
      并逐张 ``zdyz.get(name)`` 按**名字**回找帝卡。后果：
        1. 35 条结局称号大半在 zdyz 里没有同名卡 → ``hasCard=False``；
        2. 有同名卡的 id 与 chaodai 完全错位（``cd_huangdi[0]``=周赧王，
           ``chaodai[0]``=明成祖/燕王/洪武）；
        3. 19 张真实帝卡（id≥35）**根本点不出来**（``emperor_of`` 直接抛
           「皇帝档案 id=40 不存在（共 35 位）」），190 张里可用不到 6 张。

    现在 zdyz 为主表，``level`` 仍取自 cd_huangdi 的同名条目（有则填，无则 None）。
    """
    zdyz_raw = _load("cd_card__zdyz.json")
    chao = _chaodai_map()
    hd = _load("cd_huangdi.json")
    tj = _tiaojian_map()
    qm = _quality_map()
    # 结局称号只用来补 level/introduction（同名才补，不参与 id 定位）
    hd_by_name = {v.get("name"): v for v in hd.values()
                  if isinstance(v, dict) and v.get("name")}

    out = []
    for k, card in zdyz_raw.items():
        if not isinstance(card, dict) or not card.get("name"):
            continue
        cid = card.get("id")
        if isinstance(cid, bool) or not isinstance(cid, int):
            try:
                cid = int(k)
            except (TypeError, ValueError):
                continue
        if history_only and not card.get("isHistory"):
            continue
        name = card["name"]
        ref = hd_by_name.get(name) or {}
        lv = ref.get("level")
        if level is not None and lv != level:
            continue
        qlv = card.get("lv")
        if quality is not None and qlv != quality:
            continue
        conds = []
        for jid in (ref.get("tiaojianId") or []):
            c = tj.get(int(jid))
            if c:
                conds.append({"id": int(jid), "desc": c.get("desc") or "",
                              "type": TIAOJIAN_TYPES.get(c.get("type"), str(c.get("type"))),
                              "value": c.get("value")})
        cd = chao.get(cid) or {}
        # 原版卡面素材：立绘走 /assets/card/cardBig/，朝代名条走 /assets/card/
        icon = card.get("icon") or ""
        guishu = card.get("guishuImg") or ""
        out.append({
            "id": cid,
            "name": name,
            "level": lv,
            "quality": qlv,
            "qualityName": qm.get(qlv) if qlv is not None else None,
            "introduction": ref.get("introduction") or "",
            "imgUrl": ref.get("imgUrl") or "",
            # 帝卡数据
            "hasCard": True,
            "cardId": cid,
            "qishu": card.get("qishu"),
            "buff": card.get("buff") or [],
            "itemAttr": card.get("itemAttr") or [],
            "roles": card.get("roles") or [],
            "effect": _strip_html(card.get("desc1")),
            # 历史开局（chaodai：国号/年号/姓氏/朝代/剧情链头）
            "guohao": cd.get("guohao") or "",
            "nianhao": cd.get("nianhao") or "",
            "xing": cd.get("xing") or "",
            "chaodai": cd.get("leixing") or [],
            "juqing": cd.get("juqing") if cd.get("juqing") not in (None, -1) else None,
            # 卡面素材（原版路径，/assets/card/ 下）
            "icon": icon,                                   # zhao*.jpg
            "iconUrl": f"/assets/card/cardBig/{icon}" if icon else "",
            "guishuImg": guishu,                            # chouka_name_*.png
            "guishuUrl": f"/assets/card/{guishu}" if guishu else "",
            "cardFrame": f"/assets/card/chouka_yi{min(qlv or 0, 3)}.png",
            "voice": card.get("yuyin") or "",
            # 历史地图（cd_card_country.cfg 按 cardId 关联）
            "map": map_of_card(cid),
            # 解锁条件
            "tiaojian": conds,
        })
    out.sort(key=lambda x: (-(x["quality"] if x["quality"] is not None else -1),
                            x["level"] or 0, x["id"]))
    return out


def emperor_of(emperor_id):
    """按帝卡 id 取单张历史皇帝（zdyz 帝卡 + chaodai 开局数据）。

    id 空间是 ``cd_card__zdyz`` / ``cd_cardBagShop__chaodai``（190 张历史帝卡，一一对齐），
    不是 ``cd_huangdi`` 的 35 条结局称号。

    ⚠ 原表 id **不连续**：zdyz 的 id 散布在 0–466，中间有 205 个空档
      （如 163–204 整段无卡）。所以「id 存在」不等于「历史帝卡存在」，
      两者要分开报错，否则会误导成表坏了。
    """
    rows = list_emperors(history_only=False)
    for e in rows:
        if e["id"] == int(emperor_id):
            return e
    n_hist = len(list_emperors(history_only=True))
    raise HistoryError(
        f"帝卡 id={emperor_id} 不存在（历史帝卡共 {n_hist} 张，"
        f"id 不连续，散布于 0–{max((x['id'] for x in rows), default=0)}）")


def apply_card_to_uim(uim, card):
    """把帝卡的 itemAttr 落进 UserInfoManager，返回 (applied, 未识别的 key)。

    只处理 [1, key, val] 形式；[888, ...] 形式是条件项，如实上报不臆造语义。
    """
    applied, unknown = {}, []
    for row in (card.get("itemAttr") or []):
        if not isinstance(row, list) or len(row) < 3:
            continue
        if row[0] != 1:
            unknown.append(row)
            continue
        key, val = row[1], row[2]
        field = ATTR_KEY_MAP.get(key)
        if not field:
            unknown.append(row)
            continue
        if field == "money":
            cur = uim.get("money")
            uim["money"] = (int(cur) if isinstance(cur, (int, float)) else 0) + int(val)
        else:
            cur = uim.get(field)
            if isinstance(cur, (int, float)):
                uim[field] = int(cur) + int(val)
            else:
                uim[field] = int(val)
        applied[field] = uim[field]
    return applied, unknown


def starting_roles(card):
    """解析 roles → 开局人物列表 [{'职类','职级','名臣id'}]。

    格式 [888, 4, 职类, 职级, 名臣id]；其它形式（如 [1,0,id]）按「后宫/妃嫔」记录。
    """
    out = []
    for r in (card.get("roles") or []):
        if not isinstance(r, list) or len(r) < 3:
            continue
        if len(r) >= 5 and r[0] == 888:
            out.append({"kind": "chaochen", "zhi_lei": r[2], "zhi_ji": r[3], "mingchen_id": r[4]})
        else:
            out.append({"kind": "other", "raw": r})
    return out


def card_countries(card_id):
    """取某帝卡对应的国家阵容（cd_card_country__<拼音>）—— 需要卡名→拼音的映射，暂缺时返回 None。"""
    return None


def _quality_map():
    """卡牌品质表 cd_cardeditor__quality.json：0白 1绿 2蓝 3紫 4黄 5金。"""
    d = _load("cd_cardeditor__quality.json")
    return {int(k): v.get("name") for k, v in d.items() if isinstance(v, dict)}


def map_of_card(card_id):
    """帝卡 → 历史地图配置。

    原版口径（main.min.js `CountryManager.isModelPingBi`）：
        cd_card_country.cfg.find(t => t.cardId == 帝卡id)
        → `huangshioff == 1` 即「该地图暂未开放」

    返回
    ----
    dict | None：`{map, cityType, desc, proMapFile, huangshioff, countryFile, cityFile,
                   cities, capital, nations}`
    """
    cfg = _load("cd_card_country__cfg.json")
    row = None
    for v in cfg.values():
        if isinstance(v, dict) and v.get("cardId") == card_id:
            row = v
            break
    if row is None:
        return None

    mp = row.get("map") or ""
    ctype = row.get("cityType") or "normal"
    country = _load(f"cd_card_country__{mp}.json") if mp else {}
    cities = _load(f"cd_card_city__{ctype}.json") if ctype else {}

    # 阵容里 id=1 是我方
    mine = {}
    for v in (country.values() if isinstance(country, dict) else []):
        if isinstance(v, dict) and v.get("id") == 1:
            mine = v
            break

    lingdi = mine.get("_lingdi") or []
    return {
        "map": mp,
        "cityType": ctype,
        "desc": row.get("desc") or "",
        "proMapFile": row.get("proMapFile") or "",
        "huangshioff": row.get("huangshioff") or 0,
        "open": (row.get("huangshioff") or 0) != 1,   # 原版判据
        "countryFile": f"cd_card_country__{mp}.json" if mp else None,
        "cityFile": f"cd_card_city__{ctype}.json" if ctype else None,
        "nations": len([v for v in country.values() if isinstance(v, dict)]) if country else 0,
        "cities": len(lingdi),
        "capital": mine.get("capital"),
        "myCountry": mine.get("name"),
        "cityNames": (mine.get("cityNames") or [])[:8],
        "cityTable": len(cities) if isinstance(cities, dict) else 0,
    }


def card_by_id(card_id):
    """按帝卡 id 取 cd_card__zdyz 条目。"""
    d = _load("cd_card__zdyz.json")
    v = d.get(str(card_id)) or d.get(card_id)
    return v if isinstance(v, dict) else None


def enrich_map(emp):
    """给 list_emperors 的条目补上历史地图信息（无帝卡则为 None）。"""
    if not emp.get("hasCard"):
        emp["map"] = None
        return emp
    emp["map"] = map_of_card(emp["cardId"])
    return emp


def list_levels():
    """帝卡品质分组（原版品质词汇：白/绿/蓝/紫/黄），按 zdyz.lv 归组。

    cd_huangdi.level 是另一条轴（皇帝强度档 1 最强…4 最弱，5 为称号进阶版），
    这里分组用玩家看得懂的原版品质词，不强造称号。
    """
    hd = _load("cd_huangdi.json")
    zdyz = _zdyz_cards()
    qm = _quality_map()
    from collections import Counter
    c = Counter()
    for v in hd.values():
        if not isinstance(v, dict) or not v.get("name"):
            continue
        card = zdyz.get(v["name"])
        c[card.get("lv") if card else None] += 1
    out = []
    for lv in sorted([k for k in c if k is not None], reverse=True):
        out.append({"level": lv, "count": c[lv], "name": qm.get(lv, f"品质{lv}")})
    if c.get(None):
        out.append({"level": None, "count": c[None], "name": "无帝卡"})
    return out
