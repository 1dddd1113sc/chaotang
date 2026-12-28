# -*- coding: utf-8 -*-
"""rumor.py —— 江湖传闻播报（原版 EventLockMap.jiangHuChuanWen）

原版语义（从 mirror/game/main_*.min.js 的 EventLockMap / BangPaiManager 提取）：

  `jiangHuChuanWen` = [{content: "..."}]      ← 由百晓生播报

生成入口有两类：

1) **月度事件传闻** —— `addReason(reason, role)`：
   `if reason.even === 1` 才产传闻，模板取自 `cd_bangPai.reason[..].word2`，
   占位符替换顺序（照原版逐字）：
     {称号} → role.chengHao
     {门派名} → role.bangPai
     {名字} / {名称} → role.name
     {随机人物} → 随机一个**别的**武林人物姓名（仅 reason.id===0 比武用）
   even=0 的（逛街/筹集经费/化缘/路过/买药/找人/买商品/买材料/销赃）**不产传闻**。

2) **系统事件传闻** —— `wuLinEventCreate(text)` 直接推文案，已知三类：
   - 华山论剑夺冠：「听说<门派><职务><称号><姓名>取得了这次华山论剑的胜利…」
     （并把 `shengWangUp += 200`）
   - 祖师秘籍现世：「传闻<门派><职务><称号><姓名>获得了【<珍宝>】…武力+5」
   - 退隐：「 <门派><职务>【<姓名>】年事已高，宣布退出江湖」（wuLinLv>2 才有）

3) **角色死亡**（wuLinLv>2）：从 `cd_roleEvent.dieTip2` 里挑一条（type 含 WU_LIN）

本模块只做**文本生成**，随机性由调用方注入 rng，便于测试复现。
"""
from __future__ import annotations

import json
import os
import random

CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

# 比武模板末尾那个「说明性占位符」：策划用它描述判定规则，
# 原版出文案时会被替换成胜者姓名。用正则兜住，避免遗留花括号。
_RIVAL_RULE = __import__("re").compile(r"\{武力高差[^}]*\}")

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


def reason_table():
    """cd_bangPai.reason：事由 id → {name, even, result, word1, word2}。"""
    return _load("cd_bangPai__reason.json")


def die_tip_table():
    """cd_roleEvent.dieTip2：武林人物死亡播报文案（按 type 过滤）。"""
    return _load("cd_roleEvent__dieTip2.json")


def _pick(names):
    if isinstance(names, list):
        for n in names:
            if isinstance(n, str) and n.strip():
                return n.strip()
    elif isinstance(names, str) and names.strip():
        return names.strip()
    return ""


def _strip_tags(s):
    """存档/模板里带 <font color=...> 标签，播报文本要去掉（前端不吃 HTML）。"""
    out, i = [], 0
    s = s or ""
    while i < len(s):
        if s[i] == "<":
            j = s.find(">", i)
            if j < 0:
                break
            i = j + 1
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def _title_word(role):
    """{称呼}：原版按性别/年龄取 cd_bangPai.cfg[帮派].title 的第 0/1 项。"""
    cfg = _load("cd_bangPai__cfg.json")
    bpid = role.get("bangPaiId")
    rec = cfg.get(bpid if isinstance(bpid, int) else -1) or {}
    titles = rec.get("title")
    if isinstance(titles, list) and titles:
        if len(titles) > 1:
            age = role.get("age")
            idx = 0 if (isinstance(age, (int, float)) and age > 30) else 1
            return str(titles[idx])
        return str(titles[0])
    return ""


def _name_of(role):
    """{名字}/{名称}：武林人物姓名。"""
    return str(role.get("name") or "")


class _Dispatch(str):
    """月结仍接收正文，追加记录时一并保存生成时已知的人物，不反查姓名。"""

    def __new__(cls, text, *roles, status=""):
        item = super().__new__(cls, text)
        item.people = []
        for role in roles:
            if not role or not _name_of(role).strip():
                continue
            rid = _role_id(role.get("id"))
            if rid is not None:
                item.people.append({"id": rid, "name": _name_of(role), "status": status})
        return item


def _role_id(value):
    if isinstance(value, str) and value.isdecimal() and len(value) < 20:
        value = int(value)
    return value if type(value) is int and value > 0 else None


def render_word2(reason_id, role, others=None, rng=None):
    """按原版 addReason 生成一条传闻正文；该事由 even=0 时返回空串。

    role 直接吃存档行（需 name/bangPaiId/chengHaoId/wuLinLv/age 等）。
    others: 其他武林人物列表（{随机人物} 从中取），只用于 reason 0「比武」。
    """
    rng = rng or random
    tbl = reason_table()
    rec = tbl.get(reason_id) or {}
    if not rec:
        return ""
    if rec.get("even") != 1:
        return ""                                  # 原版：even!==1 不产传闻
    text = rec.get("word2") or ""
    if not text:
        return ""
    # 占位符替换顺序照原版：称号 → 门派名 → 名字 → 名称
    import wulin as _w
    text = text.replace("{称号}", _w.title_of(role) or "")
    text = text.replace("{门派名}", _w.faction_of(role) or "")
    nm = _name_of(role)
    text = text.replace("{名字}", nm).replace("{名称}", nm)
    rival = None
    if "{随机人物}" in text:
        pool = [o for o in (others or [])
                if isinstance(o, dict) and o.get("name") and o.get("name") != role.get("name")]
        rival = rng.choice(pool) if pool else None
        text = text.replace("{随机人物}", str(rival["name"]) if rival else "无名之辈")
        # 原版 reason===0（比武）另算出胜者，并把模板末尾那个**说明性占位**
        # `{武力高差10以内就随机，10以上取高的名字}` 换成胜者姓名。
        # 那串是策划留下的规则说明，不是普通占位符，直接 replace 会漏。
        if reason_id == 0 and rival is not None:
            me = role.get("wuli")
            him = rival.get("wuli")
            if isinstance(me, (int, float)) and isinstance(him, (int, float)):
                if abs(me - him) >= 10:
                    winner = nm if me > him else str(rival.get("name"))
                else:
                    winner = str(rng.choice([nm, rival.get("name")]))
            else:
                winner = str(rng.choice([nm, rival.get("name")]))
            text = _RIVAL_RULE.sub(winner, text)
    return _Dispatch(_RIVAL_RULE.sub("不知何人", _strip_tags(text)), role, rival)


def rumor_for_role(role, others=None, rng=None):
    """给一个武林人物随机挑一个**会产传闻**的事由并生成正文。

    原版是在 createLuRenData 里对 27/28 型 NPC 取 `ArrayRandom(帮派.reasons)`；
    离线这里直接扫 reason 表里 even=1 的项，语义等价。
    """
    rng = rng or random
    tbl = reason_table()
    cands = [k for k, v in tbl.items() if v.get("even") == 1 and v.get("word2")]
    if not any(isinstance(o, dict) and o.get("name") and o.get("name") != role.get("name") for o in others or []):
        cands = [k for k in cands if "{随机人物}" not in tbl[k]["word2"]]
    if not cands:
        return ""
    return render_word2(rng.choice(cands), role, others, rng)


def rumor_huashan(role):
    """华山论剑夺冠传闻（原版 awardHuaShanLunJian，并给 shengWangUp+200）。"""
    import wulin as _w
    return _Dispatch(_strip_tags(
        "听说%s%s%s%s取得了这次华山论剑的胜利，其使用的%s真是登峰造极，"
        "很多江湖上的人都想拜入其门下，一窥%s的风采。"
        % (_w.faction_of(role) or "", _w.office_of(role) or "",
           _w.title_of(role) if _w.title_of(role) != "—" else "",
           _name_of(role), role.get("zhaoShi") or "绝学",
           role.get("zhaoShi") or "绝学")), role)


def rumor_zhenbao(role, treasure_name):
    """祖师秘籍现世传闻（原版给 武力+5）。"""
    import wulin as _w
    return _Dispatch(_strip_tags(
        "传闻%s%s%s%s获得了【%s】，不知会不会再带来江湖的腥风血雨。【%s武力+5】"
        % (_w.faction_of(role) or "", _w.office_of(role) or "",
           _w.title_of(role) if _w.title_of(role) != "—" else "",
           _name_of(role), treasure_name, _name_of(role))), role)


def rumor_retire(role):
    """退隐传闻（原版 retire：仅 wuLinLv>2 播报）。"""
    import wulin as _w
    if (_w.level_of(role) or 0) <= 2:
        return ""
    return _Dispatch(" %s%s【%s】年事已高，宣布退出江湖" % (
        _w.faction_of(role) or "", _w.office_of(role) or "", _name_of(role)), role, status="退隐")


def rumor_death(role, rng=None):
    """武林人物死亡播报：从 dieTip2 里挑 type 含 WU_LIN 的文案。

    ⚠️ dieTip2 的 content 用的是 `{%text}` 这种**非标准占位符**（不是 {0}{1}），
    原版 `HtmlTransformUtil.transfromToString(content, [chengHao, bangPai, zhiwu, name])`
    按出现顺序逐个替换。用 str.format 会抛 KeyError('%text')，必须顺序替换。
    """
    import wulin as _w
    rng = rng or random
    tbl = die_tip_table()
    WU_LIN = 60
    cands = []
    for k, v in tbl.items():
        types = v.get("type")
        if isinstance(types, list) and WU_LIN in types:
            c = v.get("content")
            if isinstance(c, str) and c.strip():
                cands.append(c)
    if not cands:
        return ""
    tpl = rng.choice(cands)
    args = [_w.title_of(role) if _w.title_of(role) != "—" else "",
            _w.faction_of(role) or "", _w.office_of(role) or "", _name_of(role)]
    out = tpl
    # 原版：按 [称号, 门派, 职务, 姓名] 顺序，逐个吃掉一个 {%text}
    for a in args:
        out = out.replace("{%text}", a, 1)
    out = out.replace("{%text}", "")          # 占位符比参数多时不留残渣
    return _Dispatch(_strip_tags(out), role, status="已故")


def current_rumors(deep):
    """存档里已有的传闻列表（去掉 HTML 标签）。"""
    arr = ((deep or {}).get("EventLockMap") or {}).get("jiangHuChuanWen") or []
    out = []
    for x in arr:
        if isinstance(x, dict):
            c = x.get("content")
            if isinstance(c, str) and c.strip():
                out.append(_strip_tags(c))
    return out


def rumor_entries(deep):
    """按同一份存档核实名册。旧档纯正文、重复编号、改名均不猜测。"""
    import wulin
    from core.role_state import is_present

    rows = ((deep or {}).get("EventLockMap") or {}).get("jiangHuChuanWen") or []
    roster, latest, entries = {}, {}, []
    for role in ((deep or {}).get("roleManagr") or {}).get("dataMap") or []:
        if isinstance(role, dict) and (rid := _role_id(role.get("id"))) is not None:
            roster[rid] = None if rid in roster else role
    for pos, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("content"), str) or not row["content"].strip():
            continue
        entry = {"index": pos, "text": _strip_tags(row["content"]), "people": []}
        entries.append(entry)
        if not isinstance(row.get("people"), list):
            continue
        for ref in row["people"]:
            if not isinstance(ref, dict):
                continue
            rid, name = _role_id(ref.get("id")), ref.get("name")
            if rid is None or not isinstance(name, str) or not name.strip():
                continue
            entry["people"].append({"id": rid, "name": name})
            status = ref.get("status") if ref.get("status") in ("退隐", "已故") else ""
            latest[rid, name] = (status, entry["text"])
    profiles = {}
    for entry in entries:
        for person in entry["people"]:
            rid, name = person["id"], person["name"]
            role = roster.get(rid)
            status, last = latest[rid, name]
            if not role or role.get("name") != name or not wulin.is_wulin(role):
                status = status or "失联"
            elif not is_present(role):
                status = "已故"
            if status:
                person.update(status=status, last=last)
            else:
                if rid not in profiles:
                    profiles[rid] = wulin.profile(role)
                person["profile"] = {**profiles[rid], "id": rid}
    return entries


def append_rumor(deep, text):
    """往 jiangHuChuanWen 追加一条（原地改 deep）。返回最终条数。"""
    elm = (deep or {}).get("EventLockMap")
    if not isinstance(elm, dict):
        return 0
    arr = elm.get("jiangHuChuanWen")
    if not isinstance(arr, list):
        arr = []
        elm["jiangHuChuanWen"] = arr
    if text:
        row = {"content": str(text)}
        if isinstance(text, _Dispatch) and text.people:
            row["people"] = text.people
        arr.append(row)
    return len(arr)


def clear_rumors(deep):
    """清空传闻（原版 cleanWuLinEvent）。"""
    elm = (deep or {}).get("EventLockMap")
    if isinstance(elm, dict):
        elm["jiangHuChuanWen"] = []
        return True
    return False


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import sys

    sys.path.insert(0, CODE_ROOT)
    import make_brief
    import wulin

    print("=" * 72)
    print("rumor.py 自检（离线，读真实存档）")
    print("=" * 72)

    deep, meta = make_brief.deep_state()
    print(f"\n存档：{meta}")

    old = current_rumors(deep)
    print(f"\n存档现有传闻 {len(old)} 条：")
    for t in old:
        print("  ·", t)

    roles = [r for r in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
             if isinstance(r, dict) and r.get("name")]
    wl = [r for r in roles if wulin.is_wulin(r)]

    print("\n事由表（even=1 才产传闻）：")
    tbl = reason_table()
    for k in sorted(tbl):
        v = tbl[k]
        mark = "产出" if v.get("even") == 1 else "沉默"
        print("  id=%-2d %-8s %s" % (k, v.get("name"), mark))

    print("\n样例生成（固定种子，可复现）：")
    rng = random.Random(20261021)
    seen = set()
    for _ in range(6):
        r = rng.choice(wl)
        txt = rumor_for_role(r, wl, rng)
        if txt and txt not in seen:
            seen.add(txt)
            print("  ·", txt)

    print("\n系统事件传闻：")
    r = wl[0]
    print("  [华山论剑]", rumor_huashan(r))
    print("  [秘籍现世]", rumor_zhenbao(r, "九阴真经"))
    print("  [退隐]", rumor_retire(r))
    print("  [身亡]", rumor_death(r, rng))

    # 写回干跑
    import copy
    d2 = copy.deepcopy(deep)
    n0 = len(current_rumors(d2))
    append_rumor(d2, "【干跑】这是一条测试传闻")
    n1 = len(current_rumors(d2))
    print(f"\nappend 干跑: {n0} → {n1} ({'OK' if n1 == n0 + 1 else '异常'})")
