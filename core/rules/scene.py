# -*- coding: utf-8 -*-
"""core/rules/scene.py —— 场景与按钮的规则层（原版怎么走，就怎么查）

数据源（只读，不许改）
--------------------
- `tables/cd_palaceTable__palaces.json`   261 行，一行 = 一个场景槽（`btns` 是可点按钮 id 列表）
- `tables/cd_systemOpen__buttons.json`    1,150 行按钮：`clazz` / `event` / `palaceId` / `tiaojian*`

判定顺序**照运行期实现**，不照表字段听起来的意思
------------------------------------------------
`PalaceManager._btnClick`（bundle，见 `docs/replica/phase3/EDGE_LEDGER_V2.md`）：

```js
btnClick(e,t,a){ return cdr1.cdr6.isTriggerActiveByParams(e.touch_factor)
  ? void cdr1.cdr6.triggerCardGroup(CARD_EVENT_NODE77,{args:e.id},()=>n._btnClick(e,t,a))
  : cdr1.cdr8.showToast(e.touch_prompt) }

_btnClick(e,t,a){
  if (e.event) { t && t[e.event] ? t[e.event].bind(t) : cdr1.PalaceManager[e.event] }  // ① event
  else if (-1 != e.palaceId) { hideUIWithFireEffect(); showUI(getDefinitionByName(e.clazz), e) }  // ② palaceId
  else if ("" !== e.clazz) { showUI(getDefinitionByName(e.clazz), e) }                  // ③ clazz
}
```

于是三条硬结论（都是踩过的坑）：
1. **`event` 一填，`clazz` 与 `palaceId` 都不再被读**——它们是死字段，不是"还有别的通道"。
2. `palaceId != -1` 才是"换场景"，而且 `clazz` 必须是 `UILayer.BtnPalaceUI`
   （144 个按钮都满足；`palaceId` 有 148 行非 -1，多出来的不是场景边）。
3. `clazz` 指向主包不存在的类 → 运行时 `getDefinitionByName` 返回 null，**点了静默无反应**。
   这些不是"待补机制"，是原版自己就没发的功能（清单见 `DEAD_CLASS_BUTTONS`）。
"""
from __future__ import annotations

import functools
import json
import os

_TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "tables")

SCENE_BTN_CLASS = "UILayer.BtnPalaceUI"

#: `clazz` 指向主包不存在类的按钮（实证 11 个，见 docs/replica/ZZMF_DEAD_ENTRY.md）
DEAD_CLASS_BUTTONS = frozenset({95, 117, 123, 1268, 1507, 1508, 1509,
                                1510, 1511, 1513, 1515})

#: `palaces` 一共 261 个槽；id 0..260 只缺 19，另有 1000
SCENE_COUNT = 261


@functools.lru_cache(maxsize=None)
def _load(name):
    with open(os.path.join(_TABLES, name + ".json"), encoding="utf-8") as f:
        o = json.load(f)
    if isinstance(o, dict) and isinstance(o.get("data"), dict):
        o = o["data"]
    if isinstance(o, dict):
        return {int(k): v for k, v in o.items()}
    return {i: r for i, r in enumerate(o)}


def palaces():
    return _load("cd_palaceTable__palaces")


def buttons():
    return _load("cd_systemOpen__buttons")


def scene_name(pid):
    p = palaces().get(int(pid)) or {}
    return (p.get("description") or "").strip() or ("#%s" % pid)


def button_name(bid):
    b = buttons().get(int(bid)) or {}
    return (b.get("name") or "").strip() or ("#%s" % bid)


# ---------- 单按钮解析 ----------

def resolve_button(btn_id):
    """这个按钮点下去会发生什么。返回 dict：

    kind  scene   → 换到 `target` 场景（唯一真正的场景跳转）
          panel   → 开面板 `target`（类名）
          event   → 交给代码 handler `target`（去面板/改状态/卡组，静态未必定得了）
          dead    → `clazz` 指向不存在的类，点下去无反应
          none    → 三样都空，纯装饰
    """
    bid = int(btn_id)
    b = buttons().get(bid)
    if not b:
        return {"kind": "missing", "target": None, "button": bid}
    clazz = (b.get("clazz") or "").strip()
    event = (b.get("event") or "").strip()
    pid = b.get("palaceId")
    out = {"button": bid, "name": button_name(bid), "clazz": clazz,
           "event": event, "palaceId": pid}

    if event:                                    # ① 最先命中：clazz/palaceId 从此是死字段
        out.update(kind="event", target=event)
        return out
    if isinstance(pid, int) and pid != -1 and clazz == SCENE_BTN_CLASS:
        out.update(kind="scene", target=pid)
        return out
    if clazz:
        out.update(kind="dead" if bid in DEAD_CLASS_BUTTONS else "panel", target=clazz)
        return out
    out.update(kind="none", target=None)
    return out


# ---------- 场景图 ----------

def scene_edges():
    """E0：无条件场景直跳边。`palaces[pid].btns` × 按钮解析结果。

    注意归属：**用 `palaces.btns` 反向归属**，不用 `buttons.palaceId`
    （`palaceId` 是目标，不是宿主；1,002/1,150 行是 -1）。
    """
    b_all = buttons()
    out = {}
    for pid, p in palaces().items():
        for ref in (p.get("btns") or []):
            try:
                bid = int(ref)
            except (TypeError, ValueError):
                continue
            r = resolve_button(bid)
            if r["kind"] == "scene" and r["target"] in palaces():
                out.setdefault(pid, set()).add(int(r["target"]))
    return out


def reachable_scenes(start=0):
    """从 `start`（默认紫禁城 #0）出发能走到的场景集合。BFS，只走 E0。"""
    e = scene_edges()
    seen, stack = {int(start)}, [int(start)]
    while stack:
        cur = stack.pop()
        for nxt in e.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def inspector(pid):
    """某场景的按钮清单（给界面/agent 看「这里能点啥」）。"""
    p = palaces().get(int(pid)) or {}
    out = []
    for ref in (p.get("btns") or []):
        try:
            bid = int(ref)
        except (TypeError, ValueError):
            continue
        r = resolve_button(bid)
        r["label"] = r.get("name") or button_name(bid)
        out.append(r)
    return {"scene": int(pid), "name": scene_name(pid),
            "bg": p.get("bgSrc") or "", "buttons": out}


def dead_buttons():
    """解析出 `dead` 的按钮（原版点了静默）。"""
    return [int(b) for b in buttons() if resolve_button(b)["kind"] == "dead"]


# ---------- E2：handler 体内的场景字面量 ----------

_BUNDLE = os.path.join(os.path.dirname(_TABLES), "game_raw", "main.min.js")

#: 按钮 `event` → 判成「会换场景」的唯一形态：handler 体内**顶层**（括号深度 1）
#: 出现 `runScene(<数字>)` / `setCurrentScene(<数字>)`。
#: 深度 > 1 的是 if 分支、回调、剧情 return 之后——条件不可静态判定，不算硬边。
_HANDLER_RE = r"prototype\.%s\s*=\s*function\s*\([^)]*\)\s*\{"


@functools.lru_cache(maxsize=None)
def _bundle():
    with open(_BUNDLE, encoding="utf-8", errors="replace") as f:
        return f.read()


@functools.lru_cache(maxsize=None)
def handler_body(event):
    """返回 `(偏移, 函数体)`；handler 不存在返回 None。按大括号深度切，不用字符窗。"""
    import re
    src = _bundle()
    m = re.search(_HANDLER_RE % re.escape(event), src)
    if not m:
        return None
    st = m.end() - 1                      # 指向 '{'
    depth, i = 0, st
    while i < len(src):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return st, src[st:i]
        i += 1
    return None


@functools.lru_cache(maxsize=None)
def handler_scene_targets(event):
    """handler 体内**顶层**的场景目标（整数场景 id 列表）。"""
    import re
    got = handler_body(event)
    if not got:
        return ()
    _, body = got
    out = []
    for m in re.finditer(r"(runScene|setCurrentScene)\s*\(", body):
        pre = body[:m.start()]
        if pre.count("{") - pre.count("}") != 1:
            continue
        tail = body[m.end():m.end() + 60]
        lit = re.match(r"\s*(\d+)\s*\)", tail) or re.match(r"\s*Scene_Enum\.scene_(\d+)", tail)
        if lit:
            out.append(int(lit.group(1)))
    return tuple(out)


def handler_scene_edges():
    """E2：`event` 按钮点下去**无条件**换场景的边（实测 7 条）。

    ⚠ 这是「硬边」的最后一档：只看 handler 顶层字面量。`jingCheng` 那种
    `3==time ? toast : runScene(24)` 在源码里是顶层，但运行期有前置守卫，
    所以它算 hard 里最接近条件的一条 —— 建图时标注 `guarded`。
    """
    guarded = {"jingCheng"}      # 有 `3==time` 前置判定
    out = {}
    for pid, p in palaces().items():
        for ref in (p.get("btns") or []):
            try:
                bid = int(ref)
            except (TypeError, ValueError):
                continue
            r = resolve_button(bid)
            if r["kind"] != "event":
                continue
            tgt = handler_scene_targets(r["target"])
            for t in tgt:
                if t in palaces():
                    out.setdefault(pid, {})[t] = {"button": bid, "event": r["target"],
                                                 "guarded": r["target"] in guarded}
    return out


def reachable_with_handlers(start=0):
    """E0 + E2 一起算（基线 94）。"""
    e = scene_edges()
    for a, d in handler_scene_edges().items():
        e.setdefault(a, set()).update(d.keys())
    seen, stack = {int(start)}, [int(start)]
    while stack:
        cur = stack.pop()
        for nxt in e.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


# ---------- 宣政殿：11 个部门页 ----------

#: 静态可证的宿主：只有紫禁城（按钮 156 / 86 的 `event` 是 `xuanZhengDian`）。
#: 部门页自己的 403 个按钮**不**知道挂在哪个场景——运行期由 `UILayer.QianChaoUI`
#: 容器派发，宿主由容器实例决定，静态表里没有这条边。
XUANZHENG_HOST_EVENTS = ("xuanZhengDian",)


def xuanzheng():
    """11 个部门页（`cd_palaceTable__xuanzheng`），按钮已解析成五档。

    返回按 `sort` 排好的列表；每页含 `btns`（原始 id）、`buttons`（解析结果）、
    `dead`（页内死按钮数）。
    """
    raw = _load("cd_palaceTable__xuanzheng")
    out = []
    for k in sorted(raw, key=lambda i: _int_sort(raw[i].get("sort"))):
        row = raw[k]
        lst = row.get("btns")
        if isinstance(lst, str):
            try:
                lst = json.loads(lst)
            except ValueError:
                lst = []
        lst = [int(x) for x in (lst or []) if str(x).lstrip("-").isdigit()]
        resol = [resolve_button(b) for b in lst]
        out.append({
            "index": k, "name": row.get("name") or "", "label": row.get("description") or "",
            "clazz": (row.get("clazz") or "").strip(),
            "prompt": _as_list(row.get("prompt")), "dialogue": _as_list(row.get("dialogue")),
            "btns": lst,
            "buttons": resol,
            "kinds": _kinds(resol),
            "dead": [r["button"] for r in resol if r["kind"] == "dead"],
        })
    return out


def xuanzheng_hosts():
    """哪些场景能打开宣政殿（静态证据）。"""
    out = set()
    for pid, p in palaces().items():
        for ref in (p.get("btns") or []):
            try:
                bid = int(ref)
            except (TypeError, ValueError):
                continue
            if (buttons().get(bid) or {}).get("event") in XUANZHENG_HOST_EVENTS:
                out.add(pid)
    return out


def _as_list(v):
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return []
    return []


def _int_sort(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 10 ** 6


def _kinds(resol):
    out = {}
    for r in resol:
        out[r["kind"]] = out.get(r["kind"], 0) + 1
    return out