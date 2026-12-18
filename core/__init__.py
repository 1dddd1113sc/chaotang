# -*- coding: utf-8 -*-
"""core —— 状态与规则层。

这里放「游戏怎么算」，不放「模型怎么说」。
铁律：`core/*` 不 import `yzg2_agent`、`agents`、`gateway` 等对话侧模块；
agent 想改世界，只能产出 proposal，经御笔确认后调用 core 的动作。
"""
from .state import GameState, GameStateError, load, default_save_path  # noqa: F401
from .clock import (GameClock, UNKNOWN, game_month_key, game_day_key,  # noqa: F401
                    same_game_month, describe as describe_clock)
from . import tick  # noqa: F401  （月结外壳：一步一跑/指纹/重放；import 只带 monthly 一层）

__all__ = ["GameState", "GameStateError", "load", "default_save_path",
           "GameClock", "UNKNOWN", "game_month_key", "game_day_key",
           "same_game_month", "describe_clock", "tick"]