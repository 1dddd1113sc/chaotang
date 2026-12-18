# -*- coding: utf-8 -*-
"""core/rules —— 从 tables/ 得来的规则。每条都得能回表复核。

约定：
- 只读 `tables/`，不写任何东西
- 判定顺序必须与运行期代码一致（不是「字段读起来像什么」）
- 每条规则都要有测试钉住数字，数字变了就红
"""
from . import scene  # noqa: F401

__all__ = ["scene"]