# -*- coding: utf-8 -*-
"""core/clock.py —— 游戏内时间的唯一口径

铁律 3 落地处：**任何「每月 / 每日 / 本回合 / 今天还能走几步」判定都读这里**，
不读 `time.strftime`。原版没有墙钟概念——现实换月白送额度的 bug 就是这么来的。

不重复实现推进语义
------------------
推进规则（4 步一天、第 4 步 `time>3` 归 0 并跨天、跨天月份 +1、`month>=12` 归零
进年、`huihe+1`）已经在 `timesys.py` 里逐字对齐过原版，并由
`monthly.run(advance_clock=True)` 做月结算。本模块**只做门面**：
把「现在是什么时候」「这一段的额度键是什么」抽成一处，**不再写第二套推进**。

原版依据（`game_raw/main.min.js`）
--------------------------------
- `DataManager.timeData.time = ["清晨","晌午","晚上","深夜"]`，`UserInfoManager.time` 是下标 0..3
- `setDirTime(e)`：普通 `setUserInfo("time", 1)`（增量）；`"过一天"` 时 +4；
  随后 `if (time > 3) { time = 0; month++; if (month >= 12) { month = 0; year++; age++ } }`
- `getUserTime()` 只是查表，不推进

为什么额度键用 `"Y-M"` 而不是 `"YYYYMM"`
------------------------------------
游戏内年/月从 0 起（真档 `year=1 month=3`），拼成 `%Y%m` 会跟现实月份撞脸，
而且 `2026-11` 这种现实键一旦落进账簿，回放跨年时会全量错配。
`"1-3"` 与 `"0-11"` 都是游戏坐标，不会被墙钟污染。
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import timesys as _ts  # noqa: E402

PHASES = _ts.PHASES          # ("清晨","晌午","晚上","深夜")
PER_DAY = _ts.PER_DAY        # 4

#: 读不到存档时的返回值：调用方必须自己决定怎么办（通常退化成「不计额度」），
#: 而不是偷偷用墙钟换一个新额度周期。
UNKNOWN = ""


def _uim(state_or_uim):
    """吃三种输入：整份 state、`UserInfoManager` 字典、None。"""
    if not isinstance(state_or_uim, dict):
        return {}
    if "UserInfoManager" in state_or_uim or "InfoManager" in state_or_uim:
        return state_or_uim.get("UserInfoManager") or state_or_uim.get("InfoManager") or {}
    return state_or_uim


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


class GameClock:
    """一份状态的时间视图。构造是纯读，`advance()` 才写。"""

    __slots__ = ("uim", "state")

    def __init__(self, state_or_uim=None):
        self.uim = _uim(state_or_uim)
        self.state = (state_or_uim if isinstance(state_or_uim, dict)
                      and "UserInfoManager" in state_or_uim
                      else {"UserInfoManager": self.uim})

    # ---------- 读 ----------

    @property
    def year(self):
        return _int(self.uim.get("year"), 0)

    @property
    def month(self):
        return _int(self.uim.get("month"), 0)

    @property
    def time(self):
        """时段下标 0..3（4 是「刚跨天未归零」的瞬时值）。"""
        return _ts.time_num(self.uim)

    @property
    def huihe(self):
        return _int(self.uim.get("huihe"), 0)

    @property
    def age(self):
        return _int(self.uim.get("age"), 0)

    @property
    def phase(self):
        return _ts.phase(self.uim)

    @property
    def is_night(self):
        return _ts.is_night(self.uim)

    @property
    def steps_left(self):
        return _ts.steps_left(self.uim)

    @property
    def month_key(self):
        """额度周期键：游戏内的 `"年-月"`。读不到年/月返回 `UNKNOWN`。"""
        y, m = self.uim.get("year"), self.uim.get("month")
        if isinstance(y, (int, float)) and isinstance(m, (int, float)):
            return "%d-%d" % (int(y), int(m))
        return UNKNOWN

    @property
    def month_index(self):
        """线性月序号（年 12 个月），方便做「相差几个月」这类比较。"""
        return self.year * 12 + self.month

    @property
    def day_key(self):
        """日内推进键：`"年-月-回合"`。原版 `huihe` 每跨天 +1。"""
        return "%d-%d-%d" % (self.year, self.month, self.huihe)

    def to_dict(self):
        return {
            "年": self.year, "月": self.month, "时辰": self.phase, "时钟": self.time,
            "时辰名": self.phase, "昼夜": "夜" if self.is_night else "昼",
            "今日剩余": self.steps_left, "回合": self.huihe, "年龄": self.age,
            "月键": self.month_key, "日键": self.day_key,
        }

    # ---------- 写（唯一入口） ----------

    def advance(self, mode="", apply=True):
        """推进一个时辰。`mode="过一天"` 时 +4（必定跨天）。

        跨过深夜和「过一天」都统一执行月结。构造时保留完整状态，角色、
        城池和世界事务随同一周期推进。
        """
        return _ts.elapse(self.state, mode=mode, apply=apply)

    def advance_day(self):
        """真正过一天：推 4 步 + 跑月度结算（`monthly.run(advance_clock=True)`）。"""
        return _ts.advance_month(self.state)


# ---------- 无状态便捷入口 ----------

def game_month_key(state_or_uim):
    """额度周期键。给「每月额度」类逻辑用，替代 `time.strftime("%Y%m")`。"""
    return GameClock(state_or_uim).month_key


def game_day_key(state_or_uim):
    return GameClock(state_or_uim).day_key


def same_game_month(a, b):
    """两段状态是否同一个游戏月（读不到就**不算同月**，宁可多给一次也不误合并）。"""
    ka, kb = game_month_key(a), game_month_key(b)
    return bool(ka) and ka == kb


def steps_left(state_or_uim):
    return GameClock(state_or_uim).steps_left


def describe(state_or_uim):
    """给界面/日志用的一行摘要。"""
    c = GameClock(state_or_uim)
    return "%s年%s月·%s（今日剩 %d 步，回合 %d）" % (
        c.year, c.month, c.phase, c.steps_left, c.huihe)
