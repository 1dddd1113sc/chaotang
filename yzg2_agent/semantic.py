# -*- coding: utf-8 -*-
"""semantic.py —— 国情数据语义化层

为什么需要这一层（根因）
------------------------
实测发现：模型会**编造数字**，例如：
    真实国库 money = 4128097（412.8 万两）
    模型答："二百三十七万两" / "八千三百余万两"     ← 两次实验，两次都错

诊断结论（已核实）：
    1. 数据**确实传进了** Prompt —— 不是"没传入"
    2. 但传的是裸字段：`{"money": 4128097}`
       - 键名是英文代号，模型不知 `money` = 国库
       - 没有单位说明（两？文？）
       - 7 位数字，模型**中文换算时会数错零**
    3. 生成后**没有任何校验** —— 错了也没人管

本模块解决第 2 点：把裸字段翻译成**带语义、带单位、带换算**的中文，
让模型"照抄"而不是"心算"。

设计原则
--------
- **只做翻译，不做增减**：数值本身不动，只补充人类可读的说明
- **额外汇算**：7 位数自动附带"约 X 万两"，消除换算负担
- **可扩展**：字段含义表可增补，新字段只需加一行

用法
----
    from yzg2_agent.semantic import semantic_state

    head = {"皇帝": {"money": 4128097, "huangwei": 980}}
    pretty = semantic_state(head)
    # → {"皇帝": {"国库现银": {"值": 4128097, "读作": "约 412.8 万两"},
    #             "皇威": 980}}
"""
from __future__ import annotations

from typing import Any


# ============================================================
# 字段字典：英文代号 → (中文名, 单位, 是否大数换算)
# ============================================================
# 说明：加新字段只需在这里加一行。

FIELD_MAP: dict[str, tuple[str, str, bool]] = {
    # ---- 皇帝 / 财政 ----
    "money":      ("国库现银", "两", True),
    "huangwei":   ("皇威", "", False),
    "renkou":     ("人口", "人", True),
    "shuilv":     ("国税档", "档", False),
    # ---- 时间 ----
    "year":       ("年", "年", False),
    "season":     ("季节", "", False),
    "month":      ("月", "月", False),
    "guohao":     ("国号", "", False),
    "name":       ("姓名", "", False),
    "xing":       ("姓氏", "", False),
    # ---- 皇帝属性 ----
    "zhili":      ("智力", "", False),
    "wuli":       ("武力", "", False),
    "meili":      ("魅力", "", False),
    "jiankang":   ("健康", "", False),
    "kuaile":     ("快乐", "", False),
    # ---- 角色属性（角色 Agent 用）----
    "zhongcheng": ("忠诚", "", False),
    "yexin":      ("野心", "", False),
    "daode":      ("道德", "", False),
    "age":        ("年龄", "岁", False),
    "guanzhi":    ("官职编号", "", False),
    "zhiwu":      ("职任", "", False),
    "paixi":      ("派系编号", "", False),
    "shiling":    ("实权", "", False),
    "gongxun":    ("功勋", "", False),
}

# 大数换算单位（中文习惯：万 / 亿）
WAN = 10_000
YI = 100_000_000


def to_chinese_amount(n: int | float) -> str:
    """把一个数换算成中文可读形式。用于消除模型的换算负担。

    规则：
      >= 1 亿  → "约 X.X 亿"
      >= 1 万  → "约 X.X 万"
      否则     → 原样
    """
    try:
        n = float(n)
    except (TypeError, ValueError):
        return str(n)
    if abs(n) >= YI:
        return f"约 {n / YI:.2f} 亿"
    if abs(n) >= WAN:
        return f"约 {n / WAN:.1f} 万"
    return f"{n:g}"


def semantic_field(key: str, value: Any) -> tuple[str, Any]:
    """翻译单个字段 → (中文键, 语义化值)。

    未登记的键原样返回，保证不丢数据。
    """
    if key not in FIELD_MAP:
        return key, value
    cname, unit, need_scale = FIELD_MAP[key]

    # 大数：附带"读作"
    if need_scale and isinstance(value, (int, float)) and not isinstance(value, bool):
        return cname, {
            "值": value,
            "读作": to_chinese_amount(value) + (unit or ""),
        }
    # 普通标量：单位直接缀进键名，值保持纯数字（便于模型引用）
    if unit and unit not in cname:
        return f"{cname}({unit})", value
    return cname, value


def semantic_state(head: dict) -> dict:
    """把国情头语义化。

    输入形如：{"皇帝": {"money": 4128097, "huangwei": 980},
               "概览": {...}}
    输出形如：{"皇帝": {"国库现银": {"值": 4128097, "读作": "约 412.8 万两"},
                       "皇威": 980},
               "概览": {...}}
    """
    if not isinstance(head, dict):
        return head
    out: dict[str, Any] = {}
    for section, body in head.items():
        if isinstance(body, dict):
            out[section] = {}
            for k, v in body.items():
                ck, cv = semantic_field(k, v)
                out[section][ck] = cv
        else:
            out[section] = body
    return out


def semantic_roster(roles: list) -> list:
    """把 [名, 官职] 錨点列表保持原样（已是中文，无需翻译）。"""
    return roles


def describe() -> str:
    """给模型看的"单位说明"（可注入 Prompt 末尾）。"""
    return (
        "【数据说明】\n"
        "- 「国库现银」单位是「两」，已附「读作」给出中文换算（如：约 412.8 万两）。\n"
        "- 回答涉及钱粮数字时，**直接照抄「读作」字段**，不要自行换算。\n"
        "- 标注「(岁)」「(月)」等的是数量单位，值即为该单位的数量。"
    )


# ============================================================
# 自检
# ============================================================

if __name__ == "__main__":
    import json

    print("=" * 68)
    print("语义化自检")
    print("=" * 68)

    cases = [
        ("money", 4128097),
        ("money", 12345),
        ("money", 123456789),
        ("huangwei", 980),
        ("age", 36),
        ("zhongcheng", 50),
    ]
    for k, v in cases:
        ck, cv = semantic_field(k, v)
        print(f"  {k}={v!r:12} → {ck} = {json.dumps(cv, ensure_ascii=False)}")

    print()
    head = {"皇帝": {"name": "皇帝", "money": 4128097, "huangwei": 980,
                     "year": 1, "season": "夏", "month": 3},
            "概览": {"角色总数": 414}}
    pretty = semantic_state(head)
    print("完整示例：")
    print(json.dumps(pretty, ensure_ascii=False, indent=2))

    print()
    print("单位说明：")
    print(describe())

    # 断言
    assert to_chinese_amount(4128097) == "约 412.8 万"
    assert to_chinese_amount(123456789) == "约 1.23 亿"
    assert semantic_state(head)["皇帝"]["国库现银"]["值"] == 4128097
    print("\n自检通过 [OK]")
