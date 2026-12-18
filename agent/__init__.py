# -*- coding: utf-8 -*-
"""agent -- 对话侧（只提案，不改世界）

⚠ 注意与仓库根目录的 `agents.py` 区分：`agents.py` 是**重建版的臣子模型**
（官职、名册、行事风格），是 `core/actions` 的数据源；本包的 `agent/` 是
**对话侧的唯一入口**，对应原版那个点击前置钩子 `CARD_EVENT_NODE77`。

铁律 2 的落点在这里：agent 想改世界，只能 `propose()` → 御笔确认 `approve()`
→ `execute()`，中间没有第二条写路径。`execute()` 之前 proposal 一律 `pending`，
而 `pending` 的 proposal **调不动** `actions.apply`。
"""
from __future__ import annotations

__all__ = ["propose"]
