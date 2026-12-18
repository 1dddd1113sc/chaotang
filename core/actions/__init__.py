# -*- coding: utf-8 -*-
"""core.actions -- 权限/描述/路线契约（实现见 contract.py）

    from core.actions import contract
    contract.matrix()
    contract.describe("xiuxi")
    contract.audit()

刻意不在包初始化里 eager import 子模块：`actions` 是重模块，
工具脚本（`py -m worldbook.build` 之类）不该因为 import 了 core 就被拖进来。
"""
from . import contract  # noqa: F401

__all__ = ["contract"]
