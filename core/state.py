# -*- coding: utf-8 -*-
"""core/state.py —— 单一 GameState 门面（第一块实现地基）

为什么要有它
------------
现在「游戏状态」散在三处：`arch["data_<slot>"]` 的 base64+zip 串、`state_decoder` 的
展开/压缩函数、以及各 `Manager` 里的字典约定（`roleManagr.dataMap`、
`UserInfoManager`、`cityMap`、`palaceData`…）。任何一处写档，都要自己记得
「先 compress_state 再 encode_state」，漏一步就废档。

本模块把这份契约收口成一个对象：
    gs = GameState.from_save_file(path)      读真档（含 slot/rev/label）
    gs.roles / gs.role(id) / gs.uid / gs.title / gs.city_map
    gs.to_archive()                          写回前重新压缩+编码，永不裸写 JSON

铁律（core 不许 import 任何 agent 代码）
------------------------------------
`core/` 只做状态与规则。agent 的入口是 proposal → 御笔确认 → core 动作。
`tests/test_core_state.py::test_core_has_no_agent_import` 会守这条线。

存档往返的实测约束（写进代码，别再踩）
------------------------------------
1. 写 `data_<slot>` **只能**用 `base64(zip("data": json))`；裸 JSON 写进去
   decode 直接 ValueError（旧 api.py 兜底就这么废过档，231KB → 1.85MB）。
2. decode 展开了 4 处，compress 必须压回 4 处：`roleManagr.dataMap`、
   `UserInfoManager.suicong`、`cityMap[*]._zongbing/_zhifu/_tongpan`、`role.nubi[*]`。
   漏任何一处，往返就膨胀（实测漏 cityMap 差 14,760 条）。
3. 全局字段键名是 `UserInfoManager`（游戏用 ["User","InfoManager"].join("") 拼的），
   不是 `InfoManager`——旧代码写死后者，随从从未被展开过。
4. **解码是有损的，而且必须是**：`cd_role__compress` 只有 355 个 id→key，
   实测 414 个角色里仍残留 **12 种**未映射数字键（`-1`×414、`468`×307、
   `371/372/373`×102、`374`×16、`356`×15、`396`×14、`355`×13、`494`×2、
   `488`×1、`410`×1）——包里没有它们的名字，任何「改名」都是猜。
   它们的正确处置是**原样保留**：不展开、不删除、不改写，否则往返立刻不互斥。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import state_decoder as _sd  # noqa: E402

DEFAULT_SLOT = 100


class GameStateError(Exception):
    """状态层自己的错误类型。调用方不需要猜 KeyError/ValueError。"""


class GameState:
    """一份存档的活体视图。

    构造后 `self.state` 是**已展开**的 dict（角色字段是中文长名键）。
    写回必须走 `to_archive()`，别直接动 `data_<slot>`。
    """

    __slots__ = ("state", "arch", "slot", "rev", "label", "schema_version", "_source")

    def __init__(self, state, arch=None, slot=DEFAULT_SLOT, rev=0, label="",
                 schema_version=None, source=None):
        if not isinstance(state, dict):
            raise GameStateError("state 必须是 dict，收到 %r" % type(state).__name__)
        self.state = state
        self.arch = arch or {}
        self.slot = slot
        self.rev = rev
        self.label = label
        self.schema_version = schema_version
        self._source = source

    # ---------- 构造 ----------

    @classmethod
    def from_blob(cls, b64, **kw):
        """从 `data_<slot>` 的 base64+zip 串直接解。"""
        try:
            state = _sd.decode_state(b64)
        except Exception as e:                      # b64/zip/json 三种烂法统一收口
            raise GameStateError("data_* 解不开：%s: %s" % (type(e).__name__, e)) from e
        return cls(state, **kw)

    @classmethod
    def from_archive(cls, arch, slot=None, **kw):
        """从存档容器里的 `arch` 字典解。缺 `data_<slot>` 时按唯一数字键兜底。"""
        if not isinstance(arch, dict):
            raise GameStateError("arch 必须是 dict")
        slot = _slot_num(slot) if slot is not None else kw.pop("slot_default", DEFAULT_SLOT)
        key = "data_%s" % slot
        if key not in arch:
            cands = [k for k in arch if k.startswith("data_") and isinstance(arch[k], str)]
            if len(cands) != 1:
                raise GameStateError("找不到唯一的 data_* 键：%s" % (cands or "无"))
            key = cands[0]
            slot = _slot_num(key.split("_", 1)[1])
        return cls.from_blob(arch[key], arch=arch, slot=slot, **kw)

    @classmethod
    def from_save_file(cls, path):
        """读 `%APPDATA%\\RoyalLineage\\saves\\game_<slot>.json` 这类整档文件。"""
        with open(path, encoding="utf-8") as f:
            container = json.load(f)
        if not isinstance(container, dict):
            raise GameStateError("存档文件不是 JSON 对象：%s" % path)
        arch = container.get("arch")
        if not isinstance(arch, dict):
            # 兼容裸 arch 形态（旧脚本 dump 出来的）
            arch = container
            container = {}
        slot = container.get("slot") or DEFAULT_SLOT
        return cls.from_archive(arch, slot=_slot_num(slot),
                                rev=container.get("rev", 0),
                                label=container.get("label", ""),
                                schema_version=container.get("schema_version"),
                                source=path)

    # ---------- 元信息 ----------

    @property
    def uid(self):
        return self.arch.get("uid") or self.state.get("uid") or ""

    @property
    def title(self):
        """`title_<slot>` 是字符串化的 JSON（游戏前 3 秒的概要卡读它）。"""
        raw = self.arch.get("title_%s" % self.slot)
        if isinstance(raw, dict):
            return raw
        try:
            return json.loads(raw or "{}")
        except (TypeError, ValueError):
            return {}

    @property
    def user_info(self):
        k = _sd._uim_key(self.state)
        if not k:
            raise GameStateError("存档里既无 UserInfoManager 也无 InfoManager")
        return self.state[k]

    def get(self, key, default=None):
        return self.state.get(key, default)

    # ---------- 角色 ----------

    @property
    def roles(self):
        rm = self.state.get("roleManagr") or {}
        dm = rm.get("dataMap") if isinstance(rm, dict) else None
        return dm if isinstance(dm, list) else []

    @property
    def role_count(self):
        return len(self.roles)

    def role(self, role_id):
        rid = int(role_id)
        for r in self.roles:
            if isinstance(r, dict) and _as_int(r.get("id")) == rid:
                return r
        raise GameStateError("没有角色 id=%s（共 %d 个）" % (role_id, self.role_count))

    def find_role(self, role_id):
        try:
            return self.role(role_id)
        except GameStateError:
            return None

    @property
    def suicong(self):
        return self.user_info.get("suicong") or []

    @property
    def city_map(self):
        return self.state.get("cityMap") or []

    # ---------- 写回 ----------

    def snapshot(self):
        """深拷贝一份未压缩的 state，给「先算再决定是否采纳」的调用方用。"""
        return copy.deepcopy(self.state)

    def to_archive(self):
        """返回新的 arch 副本：`data_<slot>` 已 compress + encode，其余原样。"""
        out = dict(self.arch)
        payload = _sd.compress_state(copy.deepcopy(self.state))
        out["data_%s" % self.slot] = _sd.encode_state(payload)
        if self.uid:
            out["uid"] = self.uid
        return out

    def to_save_file(self, path, rev=None, label=None):
        """按整档格式落盘。原子写（临时文件 + replace），避免写一半废档。"""
        container = {
            "schema_version": self.schema_version,
            "slot": self.slot,
            "rev": self.rev if rev is None else rev,
            "saved_at": _now(),
            "label": self.label if label is None else label,
            "arch": self.to_archive(),
            "op_log": [],
        }
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(container, f, ensure_ascii=False)
        os.replace(tmp, path)
        return container

    # ---------- 自检 ----------

    def roundtrip_ok(self):
        """decode → compress → encode → decode 是否逐值相同。

        唯一真相：写档路径必须严格互逆。任何一处展开点漏压回，这里立刻 False。
        """
        arch2 = {"data_%s" % self.slot: _sd.encode_state(
            _sd.compress_state(copy.deepcopy(self.state)))}
        again = _sd.decode_state(arch2["data_%s" % self.slot])
        return again == self.state

    def __repr__(self):
        return "<GameState slot=%s rev=%s roles=%d uid=%s…>" % (
            self.slot, self.rev, self.role_count, (self.uid or "")[:8])


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _slot_num(v):
    """槽位既可能是 `100`，也可能是整档里那种 `"game_100"` 串。"""
    m = re.search(r"(\d+)\s*$", str(v))
    return int(m.group(1)) if m else DEFAULT_SLOT


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load(path=None):
    """便捷入口：给路径则读档，不给则读当前活动档（game_100）。"""
    return GameState.from_save_file(path or default_save_path())


def default_save_path(slot=DEFAULT_SLOT):
    base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                        "RoyalLineage", "saves")
    return os.path.join(base, "game_%s.json" % slot)