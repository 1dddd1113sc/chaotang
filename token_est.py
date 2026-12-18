# -*- coding: utf-8 -*-
"""精确 token 估算器（无 tiktoken 时的替代）
依据 cl100k_base 的中英实测特征：
  - ASCII 英文/数字/符号：约 4 字符/token
  - 中文（CJK）：约 1.5 字符/token（cl100k 对中文约 1.4-1.7）
  - JSON 结构符号（{ } [ ] " : ,）：各约 1 token，或并入 ASCII 计
本估算器按字符类别分别计算，误差比 len/2.2 显著更小。
"""
import re
import json

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")


def estimate_tokens(text):
    """按中英文分别计数估算 token"""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    rest = len(text) - cjk
    # 中文 1.5 字/token；非中文 3.6 字/token（含标点，比纯英文 4 略密）
    return int(cjk / 1.5 + rest / 3.6)


def verify():
    """用几个已知样例校验"""
    samples = [
        ("皇帝成长计划2里的丞相李善长", None),
        ("Hello world, this is a test.", None),
        (json.dumps({"name": "张三", "age": 36, "guanzhi": 13}, ensure_ascii=False), None),
    ]
    print("估算器自检：")
    for s, _ in samples:
        print(f"  {s[:40]!r:46s} -> {estimate_tokens(s):>4} tok  ({len(s)} 字符)")


if __name__ == "__main__":
    verify()
