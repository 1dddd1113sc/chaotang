# -*- coding: utf-8 -*-
"""bio.py —— 人物画像（性格 × 家世 × 小传）

把存档里的一个角色行，拼成一张**人设卡**，供 persona（口吻）与 P2（记忆）复用。

数据来源（全部为游戏原生配置表，逆向自 tables/）
-----------------------------------------------
  cd_xingge.json               38 种性格：中文名 / 大类 / 行为参数 / 谢恩语
  cd_jianjie__family.json      1654 条家世：约 40 类 × 3 档家境（富裕/普通/清贫）
  角色行 jianjie 字段           人物简介（后宫/江湖类为真实生成，名臣类为模板文案）

三维画像
--------
  性格（38 选 1，如「好色」「坚毅」）
  × 家世（如「京城商贾」，约 40 类）
  × 家境（富裕 / 普通 / 清贫）
  → 一句家世小传 + 性格行为参数 + 谢恩语

实测覆盖（存档 414 人）
-----------------------
  性格   414/414 命中 cd_xingge
  家世   412/414 命中 cd_jianjie__family（2 人 jiazu 为空）
  谢恩语 38/38 有 talk1 + talk2

用法
----
    from yzg2_agent.bio import bio_card, xingge_of, family_of
    print(bio_card(row))
    # → "陆发，年三十七，性情随和。出身京城商贾之清贫门户——贫民出身，始学经商，桑户蓬枢。"

设计原则
--------
- 只读，不改存档
- 表缺失/字段异常一律降级（返回空串），绝不抛错打断对话
- 输出**短**：人设卡进 system prompt，控制在 60 字内（防 token 膨胀）
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ============================================================
# 表加载（惰性 + 缓存）
# ============================================================

_TABLES: dict[str, dict] = {}


def _load(name: str) -> dict:
    """加载 tables/<name>.json（带缓存；缺失返回 {}）。"""
    if name not in _TABLES:
        try:
            p = os.path.join(_ROOT, "tables", name)
            _TABLES[name] = json.load(open(p, encoding="utf-8"))
        except Exception:
            _TABLES[name] = {}
    return _TABLES[name]


def clear_cache() -> None:
    _TABLES.clear()


def _xingge_table() -> dict:
    return _load("cd_xingge.json")


def _family_table() -> dict:
    return _load("cd_jianjie__family.json")


def _family_by_id() -> dict:
    """家世表按 id 索引（只含 int id）。"""
    key = "_family_by_id"
    if key not in _TABLES:
        out = {}
        for v in _family_table().values():
            if isinstance(v, dict) and isinstance(v.get("id"), int):
                out[v["id"]] = v
        _TABLES[key] = out
    return _TABLES[key]


# ============================================================
# 性格
# ============================================================

def xingge_of(row: dict) -> dict:
    """角色行 → 性格条目（cd_xingge 的一条）。

    返回 {} 表示取不到（表缺失或 id 异常）。
    """
    if not isinstance(row, dict):
        return {}
    v = row.get("xingge")
    if v is None:
        return {}
    got = _xingge_table().get(str(v))
    return got if isinstance(got, dict) else {}


def xingge_name(row: dict) -> str:
    """性格中文名，如「好色」。取不到返回空串。"""
    return xingge_of(row).get("name") or ""


def xingge_type(row: dict) -> str:
    """性格大类，如「知觉性」。"""
    return xingge_of(row).get("type") or ""


def talk_of(row: dict, 儿臣: bool = False) -> str:
    """谢恩语（游戏原生台词）。

    儿臣=True 取 talk2（皇子对父皇），否则取 talk1（臣对皇上）。
    """
    g = xingge_of(row)
    return (g.get("talk2") if 儿臣 else g.get("talk1")) or ""


def xingge_traits(row: dict) -> dict:
    """性格行为参数（忠诚倾向/魔怔/宫斗偏差等），供行动建议参考。"""
    g = xingge_of(row)
    if not g:
        return {}
    keep = ("name", "type", "zhongcheng", "mojing", "xiuzhengzhi",
            "gongdouPiancha", "youhaoduPiancha", "wodiAdd", "beiwodiAdd")
    return {k: g[k] for k in keep if k in g}


# ============================================================
# 家世
# ============================================================

def family_of(row: dict) -> dict:
    """角色行 → 家世条目。

    jiazu 可能是 int（索引 cd_jianjie__family）或文字直写（如「当地望族」）。
    文字直写时合成一个最小条目（只有 name，title 未知）。
    """
    if not isinstance(row, dict):
        return {}
    j = row.get("jiazu")
    if isinstance(j, int) and not isinstance(j, bool):
        got = _family_by_id().get(j)
        return got if isinstance(got, dict) else {}
    if isinstance(j, str) and j.strip():
        return {"name": j.strip(), "title": "", "content": ""}
    return {}


def family_name(row: dict) -> str:
    """家世类别名，如「京城商贾」。"""
    return family_of(row).get("name") or ""


def family_tier(row: dict) -> str:
    """家境档：富裕 / 普通 / 清贫（取不到为空串）。"""
    return family_of(row).get("title") or ""


def family_story(row: dict) -> str:
    """家世小传，如「贫民出身，始学经商，桑户蓬枢。」"""
    return family_of(row).get("content") or ""


# ============================================================
# 小传
# ============================================================

# 名臣（type=1）等用模板文案，信息量低，不作为画像主体
_TEMPLATE_BIOS = ("来自中原文化圈的名士", "来自欧洲文化圈的名士",
                  "来自野蛮文化圈的名士", "来自西域文化圈的名士",
                  "来自日本文化圈的名士", "来自朝鲜文化圈的名士",
                  "虚构的美人")


def jianjie(row: dict) -> str:
    """人物简介字段（过滤掉无信息量的模板文案）。"""
    s = (row or {}).get("jianjie") or ""
    s = s.strip()
    if not s or s in _TEMPLATE_BIOS:
        return ""
    return s


def parents(row: dict) -> str:
    """父母行，如「父秦蒙若（顺天府尹）」。取不到返回空串。"""
    if not isinstance(row, dict):
        return ""
    f, fz = row.get("fuqin"), row.get("fuqinzhiwu")
    m = row.get("muqin")
    parts = []
    if f:
        parts.append(f"父{f}" + (f"（{fz}）" if fz else ""))
    if m:
        parts.append(f"母{m}")
    return "，".join(parts)


# ============================================================
# 属性
# ============================================================

# (中文标签, 字段名)——顺序即展示顺序
ATTR_FIELDS = (("武", "wuli"), ("智", "zhili"), ("统", "tongshuai"),
               ("政", "zhengzhi"), ("德", "daode"), ("魅", "meili"),
               ("艺", "caiyi"), ("文", "wenxue"))


def attrs_of(row: dict, top: int = 4) -> list[tuple[str, int]]:
    """属性行：取最高的 top 项（去掉 0/缺省），如 [('政', 56), ('武', 52)]。"""
    if not isinstance(row, dict):
        return []
    out = []
    for cn, k in ATTR_FIELDS:
        v = row.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            out.append((cn, int(v)))
    out.sort(key=lambda x: -x[1])
    return out[:top]


def attrs_line(row: dict, top: int = 4) -> str:
    """属性紧凑串，如「政56·武52·德42」。"""
    a = attrs_of(row, top)
    return "·".join(f"{cn}{v}" for cn, v in a)


# ============================================================
# 人设卡
# ============================================================

@dataclass
class Bio:
    """一张人设卡（存档行 → 结构化画像）。"""
    姓名: str = ""
    年岁: int | None = None
    性别: str = ""
    性格: str = ""
    性格大类: str = ""
    家世: str = ""
    家境: str = ""
    家世小传: str = ""
    简介: str = ""
    亲属: str = ""
    属性: str = ""
    谢恩语: str = ""

    def card(self, max_len: int = 80) -> str:
        """紧凑人设卡（进 system prompt 用），控制在 max_len 字内。"""
        parts = []
        who = self.姓名
        if self.年岁 is not None:
            who += f"，年{self.年岁}"
        if self.属性:
            who += f"（{self.属性}）"
        if who:
            parts.append(who + "。")
        if self.性格:
            t = f"{self.性格}"
            if self.性格大类:
                t += f"（{self.性格大类}）"
            parts.append(f"性情{t}。")
        # 家世：类别 + 家境 + 小传
        fam = self.家世
        if fam and self.家境:
            fam = f"{fam}（{self.家境}）"
        if fam:
            seg = f"出身{fam}"
            if self.家世小传:
                seg += f"——{self.家世小传}"
            parts.append(seg)
        if self.简介:
            parts.append(self.简介)
        if self.亲属:
            parts.append(self.亲属 + "。")
        s = "".join(p if p.endswith(("。", "）")) else p + "。" for p in parts)
        return s[:max_len] + ("…" if len(s) > max_len else "")

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v}


def bio_of(row: dict) -> Bio:
    """角色行 → Bio（缺字段自动降级，不抛错）。"""
    if not isinstance(row, dict):
        return Bio()
    sex = row.get("sex")
    return Bio(
        姓名=str(row.get("name") or ""),
        年岁=row.get("age") if isinstance(row.get("age"), int) else None,
        性别={0: "男", 1: "女", 2: "宦"}.get(sex, ""),
        性格=xingge_name(row),
        性格大类=xingge_type(row),
        家世=family_name(row),
        家境=family_tier(row),
        家世小传=family_story(row),
        简介=jianjie(row),
        亲属=parents(row),
        属性=attrs_line(row),
        谢恩语=talk_of(row),
    )


def bio_card(row: dict, max_len: int = 80) -> str:
    """便捷：角色行 → 紧凑人设卡文本。"""
    return bio_of(row).card(max_len)


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import make_brief

    print("=" * 70)
    print("bio.py 自检（离线，读真实存档 + 游戏配置表）")
    print("=" * 70)

    deep, src = make_brief.deep_state()
    print(f"存档：{src}")
    print(f"性格表：{len(_xingge_table())} 条 ｜ 家世表：{len(_family_table())} 条")

    dm = (deep.get("roleManagr") or {}).get("dataMap") or []
    rows = [r for r in dm if isinstance(r, dict) and r.get("name")]
    print(f"角色：{len(rows)} 人")

    # 覆盖率
    n_x = sum(1 for r in rows if xingge_name(r))
    n_f = sum(1 for r in rows if family_name(r))
    n_t = sum(1 for r in rows if talk_of(r))
    print(f"\n覆盖：性格 {n_x}/{len(rows)} ｜ 家世 {n_f}/{len(rows)} ｜ 谢恩语 {n_t}/{len(rows)}")

    print("\n[1] 性格表一览（38 种）：")
    for k in sorted(_xingge_table(), key=lambda x: int(x)):
        v = _xingge_table()[k]
        print("   %2s %-4s %-6s 忠%+d 魔%+d ｜ %s" % (
            v["id"], v["name"], v["type"], v.get("zhongcheng", 0),
            v.get("mojing", 0), v.get("talk1") or ""))

    print("\n[2] 人设卡样例：")
    shown = 0
    for want in ("陆发", "崔言", "龚坚", "潘君兰", "秦瑜煦", "龚肃兴"):
        r = next((x for x in rows if x.get("name") == want), None)
        if r is None:
            continue
        shown += 1
        print(f"\n   【{want}】type={r.get('type')}")
        print(f"     {bio_card(r, 200)}")
    print(f"   （共 {shown} 人）")

    print("\n[3] 同性格不同家世的差异（任取两个同性格角色）：")
    by_x = {}
    for r in rows:
        by_x.setdefault(xingge_name(r), []).append(r)
    for xn, rs in by_x.items():
        fams = {family_name(r) for r in rs}
        if len(rs) >= 6 and len(fams) >= 5:
            print(f"   性格「{xn}」共 {len(rs)} 人，家世 {len(fams)} 种：")
            for r in rs[:3]:
                print(f"     - {bio_card(r, 90)}")
            break

    print("\n[4] 降级路径（空/异常行）：")
    for bad in ({}, {"name": "无名"}, {"name": "X", "xingge": 999, "jiazu": 99999}):
        print(f"   {bad} → {bio_card(bad, 80)!r}")

    assert n_x == len(rows), "性格应全覆盖"
    assert bio_of(rows[0]).姓名 == rows[0]["name"]
    print("\n自检通过 [OK]")
