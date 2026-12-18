# -*- coding: utf-8 -*-
"""wulin.py —— 武林人物成长（wuLinLv / ruChaoLv / 门派职务 / 称号）

原版语义（从 mirror/game/main_*.min.js 提取，非臆测）：

  wuLinLv   武林等级 0..5
            - 名望：`mingWang = shengWangUp + wuli + zhili + daode + 100*wuLinLv`
            - 称号 chengHao：`wuLinLv < 3 → "—"`；≥3 才有称号
              （「名人」取 `cd_bangPai.特殊人物[chengHaoId].chengHao`，
                否则 `cd_bangPai[门派名][chengHaoId].chengHao`）
            - 建人公式：`age = 11 + 3*wuLinLv + rand(20)`
                        `shouming = 12*(rand(20) + 30 - 3*wuLinLv)`
              → 等级越高，起始年纪越大、寿命越短

  ruChaoLv  入朝态度 0..4；**未设置时原版取 -1**（表示不适用）
            → `cd_bangPai.qianLi[ruChaoLv]`：
              0「趋之若鹜」gailv 100 / 1「心之所向」75 / 2「犹豫不决」50
              3「较为抵制」25 / 4「绝不当官」0

  zhiWuId   门派职务 id → `cd_bangPai.zhiWu[zhiWuId]`（含 name/lv/zaoYu/addUp/menPai）
  zaoYu     个人遭遇：`cd_bangPai.zhiWu[zhiWuId].zaoYu` 里随机一项

⚠️ 存档实测：`shengWangUp` 在 103 个武林人物里**全部缺席**（0 覆盖），
   故名望按 `wuli+zhili+daode+100*wuLinLv` 口径算，并在返回值里注明用了哪套。
"""
from __future__ import annotations

import json
import os

CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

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


def zhiwu_table():
    """cd_bangPai.zhiWu：门派职务 id → {name:[...], lv, zaoYu:[...], menPai, bangPaiId}。"""
    return _load("cd_bangPai__zhiWu.json")


def qianli_table():
    """cd_bangPai.qianLi：入朝态度 id → {ruChao, ruChaoGaiLv, lv, qianli}。"""
    return _load("cd_bangPai__qianLi.json")


def bangpai_table():
    """cd_bangPai.cfg：门派 id → {name, where, title, title2, ...}。"""
    return _load("cd_bangPai__cfg.json")


def title_table():
    """称号表：chengHaoId → {chengHao, lv, skill, ...}（cd_bangPai.json，64 条）。"""
    return _load("cd_bangPai.json")


def _i(v, default=0):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _pick(names):
    """name 字段是列表，取第一个非空串。"""
    if isinstance(names, list):
        for n in names:
            if isinstance(n, str) and n.strip():
                return n.strip()
    elif isinstance(names, str) and names.strip():
        return names.strip()
    return ""


def is_wulin(role):
    """武林人物判定：职类 60（与原版 ROLE_TYPE.WU_LIN 一致）。

    role 传 None / 非 dict 一律判否，不抛错（调用方多来自存档遍历，脏数据常见）。
    """
    if not isinstance(role, dict):
        return False
    return _i(role.get("type"), -1) == 60


def level_of(role):
    """武林等级 wuLinLv（0..5）。非武林返回 None——不拿 0 冒充「没有」。"""
    if not is_wulin(role):
        return None
    if role.get("wuLinLv") is None:
        return None
    return _i(role.get("wuLinLv"))


def fame_of(role):
    """名望 mingWang。

    原版公式含 `shengWangUp`，但存档实测 103 人全部缺席，
    故按 `wuli+zhili+daode+100*wuLinLv` 计算，并如实报出所用口径。
    """
    if not is_wulin(role):
        return None
    base = _i(role.get("wuli")) + _i(role.get("zhili")) + _i(role.get("daode"))
    up = role.get("shengWangUp")
    lv = level_of(role) or 0
    if isinstance(up, (int, float)) and not isinstance(up, bool):
        return int(up) + base + 100 * lv
    return base + 100 * lv


def fame_note(role):
    """名望口径说明（供展示时避免误解）。"""
    if not is_wulin(role):
        return ""
    if isinstance(role.get("shengWangUp"), (int, float)):
        return "含 shengWangUp"
    return "存档无 shengWangUp，按 武+智+德+100×武林等级 计"


def title_of(role):
    """称号 chengHao。wuLinLv<3 或非武林 → 「—」（对齐原版）。

    原版：`cd_bangPai[门派名][chengHaoId].chengHao`。
    离线实测：`cd_bangPai.json` 就是那张表（64 条，键 = chengHaoId），
    每条带 `chengHao` 与 `lv`（适用等级列表）；存档 `mingren` 字段 0/103 覆盖，
    故不再区分「名人」分支——按 chengHaoId 直查，查不到就如实给「—」。
    """
    if not is_wulin(role):
        return "—"
    lv = level_of(role) or 0
    if lv < 3:
        return "—"
    cid = role.get("chengHaoId")
    if cid is None:
        return "—"
    rec = title_table().get(_i(cid)) or {}
    name = rec.get("chengHao")
    if isinstance(name, str) and name.strip():
        # 该称号若标了适用等级，校验一下（原版 lv 为空表示不限）
        ok_lv = rec.get("lv")
        if isinstance(ok_lv, list) and ok_lv and lv not in ok_lv:
            return name.strip() + "（注：原表该称号标 lv=%s，与本人 lv=%s 不符）" % (
                ok_lv, lv)
        return name.strip()
    return "—"


def faction_of(role):
    """门派名。bangPaiId=0 是「江湖」（无门派），照原版表报出。"""
    bp = bangpai_table()
    bpid = _i(role.get("bangPaiId"))
    rec = bp.get(bpid) or {}
    return _pick(rec.get("name"))


def office_of(role):
    """门派职务：cd_bangPai.zhiWu[zhiWuId].name（列表，逗号拼接）。"""
    wid = role.get("zhiWuId")
    if wid is None:
        return ""
    rec = zhiwu_table().get(_i(wid)) or {}
    names = rec.get("name")
    if isinstance(names, list):
        return "、".join(str(x) for x in names if x)
    return _pick(names)


def encounter_of(role):
    """个人遭遇 zaoYu：存档真值优先；缺失时给该职务的候选（不替它选）。"""
    cur = role.get("zaoYu")
    if isinstance(cur, str) and cur.strip():
        return cur.strip()
    wid = role.get("zhiWuId")
    if wid is None:
        return ""
    rec = zhiwu_table().get(_i(wid)) or {}
    cands = rec.get("zaoYu")
    if isinstance(cands, list) and cands:
        return "未定（可选：" + "、".join(str(x) for x in cands[:4]) + "…）"
    return ""


def court_attitude_of(role):
    """入朝态度：ruChaoLv → {等级, 态度, 入朝概率}。未设置照原版返回 -1 档。"""
    if not is_wulin(role):
        return None
    lv = role.get("ruChaoLv")
    if lv is None:
        return {"等级": -1, "态度": "不适用", "入朝概率": 0,
                "说明": "存档未设置 ruChaoLv（原版亦以 -1 表示不适用）"}
    lv = _i(lv)
    rec = qianli_table().get(lv) or {}
    return {
        "等级": lv,
        "态度": rec.get("ruChao") or "未知",
        "入朝概率": rec.get("ruChaoGaiLv", 0),
        "千礼": rec.get("qianli"),
    }


def profile(role):
    """一个武林人物的完整成长画像。非武林返回 None。"""
    if not is_wulin(role):
        return None
    return {
        "姓名": role.get("name"),
        "id": role.get("id"),
        "武林等级": level_of(role),
        "称号": title_of(role),
        "门派": faction_of(role) or "—",
        "职务": office_of(role) or "—",
        "遭遇": encounter_of(role) or "—",
        "名望": fame_of(role),
        "名望口径": fame_note(role),
        "入朝态度": court_attitude_of(role),
    }


def expected_age_range(level):
    """原版建人：age = 11 + 3*lv + rand(20)。返回 (最小, 最大)。"""
    lv = _i(level)
    return (11 + 3 * lv, 11 + 3 * lv + 19)


def expected_life_range(level):
    """原版建人：shouming = 12*(rand(20) + 30 - 3*lv)。返回 (最小, 最大)。"""
    lv = _i(level)
    lo = 12 * (0 + 30 - 3 * lv)
    hi = 12 * (19 + 30 - 3 * lv)
    return (lo, hi)


def level_distribution(deep):
    """全档武林等级分布（给观测/平衡用）。"""
    roles = [r for r in (((deep or {}).get("roleManagr") or {}).get("dataMap")) or []
             if isinstance(r, dict) and r.get("name")]
    wl = [r for r in roles if is_wulin(r)]
    dist = {}
    for r in wl:
        lv = level_of(r)
        dist[lv] = dist.get(lv, 0) + 1
    att = {}
    for r in wl:
        a = court_attitude_of(r)
        if a:
            att[a["态度"]] = att.get(a["态度"], 0) + 1
    return {"总数": len(wl), "等级分布": dict(sorted(dist.items(), key=lambda kv: (kv[0] is None, kv[0]))),
            "入朝态度分布": att}


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import sys

    sys.path.insert(0, CODE_ROOT)
    import make_brief

    print("=" * 72)
    print("wulin.py 自检（离线，读真实存档）")
    print("=" * 72)

    deep, meta = make_brief.deep_state()
    roles = [r for r in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
             if isinstance(r, dict) and r.get("name")]
    d = level_distribution(deep)
    print(f"\n存档：{meta}")
    print(f"武林人物 {d['总数']} 人 ｜ 等级分布 {d['等级分布']}")
    print(f"入朝态度分布 {d['入朝态度分布']}")

    print("\n原版建人公式对照（等级 → 起始年龄 / 寿命）：")
    for lv in sorted(x for x in d["等级分布"] if x is not None):
        a0, a1 = expected_age_range(lv)
        s0, s1 = expected_life_range(lv)
        real = [r.get("age") for r in roles if is_wulin(r) and level_of(r) == lv
                and isinstance(r.get("age"), (int, float))]
        real_s = [r.get("shouming") for r in roles if is_wulin(r) and level_of(r) == lv
                  and isinstance(r.get("shouming"), (int, float))]
        print("  lv=%s  年龄应 %d~%d 实测 %s~%s ｜ 寿命应 %d~%d 实测 %s~%s"
              % (lv, a0, a1, min(real) if real else "-", max(real) if real else "-",
                 s0, s1, min(real_s) if real_s else "-", max(real_s) if real_s else "-"))

    print("\n样例画像：")
    wl = [r for r in roles if is_wulin(r)]
    for r in wl[:3] + [x for x in wl if level_of(x) == 5][:2]:
        p = profile(r)
        print("  %s" % json.dumps(p, ensure_ascii=False))

    print("\n称号规则核对（lv<3 必须为「—」）：")
    bad = [r["name"] for r in wl if (level_of(r) or 0) < 3 and title_of(r) != "—"]
    print("  lv<3 却有称号的:", bad or "无（符合原版）")
