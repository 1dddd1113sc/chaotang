# -*- coding: utf-8 -*-
"""cards.py —— 卡牌层（原版 `cdr1.cdr4` 的 CardManager 等价）

原版机制（bundle 实证）
-----------------------
月结/事件里几乎每处都写成：

    cdr1.cdr4.cardToOtherAttrUpdate(CardOtherAttrType.xxx, factor)

`cardToOtherAttrUpdate` 的第一步是 `if (!cdr1.cdr2.userInfo.uid) return 0`，
第二步是 `if (!cd_card.cfg[e]) return 0`，第三步 `getOtherAttrByType` →
`getUsingCardList` → `carddatas.filter(isActiveCard)`。
而 **`carddatas` 不来自存档**：它由服务端 `S_CardBag` 下发

    evt_game.net_response → protoId===proto.S_CardBag.PID
    e.myCardList = msg.cardlist; e.myCardBagList = msg.cardbaglist; qishu = msg.qishu

存档里只有卡牌的**事件计数**（`cardEvent.triggerTimes/triggerHuihe/triggerKaiGuan`、
`UserInfoManager.cardHuiHe/cardHuiHeKeyType/use_card_num/gx_cardId`），
没有「我拥有哪些卡」的清单——`longTimeCardTypeData` 实测为 `{}`。

⚠ 所以「卡牌层」在本离线版里的真实状态是：
    **没有数据源，不是没实现**。此前把它写成 `CARD_LAYER = "assume_on"`
    是**无条件放行**（等于假设所有卡都已生效），会把结果算偏。
    现在改成：**有 provider 就按 provider 判，没有就记「未知」并放行**，
    且 `CARD_LAYER` 由**实际数据**推导，不再是一句手写的字符串。

用法
----
    import cards
    cards.set_provider([{"id": 1869, "type": 0}])   # 注入卡袋（如日后拿到 S_CardBag 转储）
    cards.active(1869)        # -> True / False / None（None = 未知）
    cards.enabled(1869)       # -> True（未知也放行，但会被 accounting() 计数）

    cards.accounting()        # -> 闸门命中统计，用于如实报「有多少步是猜的」

第三路数据源：存档里的**卡牌证据**（2026-10-19 新增）
--------------------------------------------------
抓包一直没有 `S_CardBag`，但存档 `cardEvent` 里有真实记录：
  · `cardEvent.triggerKaiGuan` —— 实测 **47** 条，全部能在 `cd_card.cfg` 里对上，
    其中 **38** 条值为 1、9 条为 0（本档就是 {72,303,315,317,326,330,338,344,801} 为 0）；
  · `cardEvent.triggerTimes` / `triggerHuiHe` —— 实测各 1 条（2306）。

这不是「我拥有哪些卡」的完整清单，但它**确实**证明某些卡在本档触发过。
所以 `active()` 的判定顺序改为：
  ① 有卡袋 → 按卡袋真判（`bag`）
  ② 无卡袋但有该项存档证据 → 值为 1 判「生效」，值为 0 判「未生效」（`evidence`）
  ③ 两者都没有 → `None`（未知，放行并记账）
`layer()` 相应返回 `bag` / `evidence` / `unknown`，绝不假装 `evidence` 就是完整卡袋。
"""
import json
import os

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
TABLES = os.path.join(ROOT, "tables")

_CFG = None
_PROVIDER = None            # None = 无卡袋；list[dict] = 卡袋
_EVIDENCE = {}              # 卡 id -> 存档证据(bool)；由 set_evidence 从 deep 里抽
_STATS = {"放行": 0, "生效": 0, "未持有": 0, "未知放行": 0, "未知": set()}


def catalog():
    """`cd_card.cfg`：卡牌 id → 定义（nodeType/endType/huihe/combine…）。"""
    global _CFG
    if _CFG is None:
        try:
            with open(os.path.join(TABLES, "cd_card__cfg.json"), encoding="utf-8") as f:
                t = json.load(f)
            _CFG = {int(k): v for k, v in t.items() if isinstance(v, dict)}
        except Exception:
            _CFG = {}
    return _CFG


def set_provider(card_list):
    """注入卡袋。`card_list` 形如 `[{"id": 1869, "type": 0, "shengyu_huihe": 3}, ...]`
    （即 `S_CardBag.cardlist` 的形态，`shengyu_huihe` 可缺省表示常驻）。
    `None` 表示撤掉数据源（回到「未知」）。"""
    global _PROVIDER
    _PROVIDER = None if card_list is None else [c for c in card_list if isinstance(c, dict)]
    _STATS["未知"].clear()


def set_evidence(deep):
    """从存档里抽卡牌**证据**（`cardEvent.triggerKaiGuan`）。

    `triggerKaiGuan` 的键就是卡 id、值 1/0 表示本档是否触发过该卡。
    这**不是**卡袋，只是「某些卡确实触发过」的存档级旁证——所以单独计数，
    绝不与 `provider` 混为一谈。
    """
    _EVIDENCE.clear()
    ce = (deep or {}).get("cardEvent")
    if not isinstance(ce, dict):
        return 0
    kg = ce.get("triggerKaiGuan")
    if not isinstance(kg, dict):
        return 0
    for k, v in kg.items():
        try:
            cid = int(k)
        except (TypeError, ValueError):
            continue
        _EVIDENCE[cid] = bool(v)
    return len(_EVIDENCE)


def evidence():
    """当前已装载的卡牌证据（副本）。"""
    return dict(_EVIDENCE)


def provider_kind():
    """`none` = 无卡袋；`bag` = 有卡袋。"""
    return "none" if _PROVIDER is None else "bag"


def active(card_id):
    """该卡是否**此刻生效**。

    顺序：① 卡袋真判 → ② 存档证据 → ③ None（未知）。
    无数据源 → None（未知，不是 False）。
    """
    cid = int(card_id)
    if _PROVIDER is not None:
        for c in _PROVIDER:
            try:
                if int(c.get("id")) != cid:
                    continue
            except Exception:
                continue
            left = c.get("shengyu_huihe")
            if isinstance(left, (int, float)) and left <= 0:
                continue
            return True
        return False
    if cid in _EVIDENCE:
        return _EVIDENCE[cid]
    return None


def enabled(card_id, default=True):
    """月结里的放行判定。**未知时放行**（与原 `assume_on` 行为同，但会在账上留痕）。"""
    a = active(card_id)
    _STATS["放行"] += 1
    if a is True:
        _STATS["生效"] += 1
        return True
    if a is False:
        _STATS["未持有"] += 1
        return False
    _STATS["未知放行"] += 1
    _STATS["未知"].add(int(card_id))
    return default


def layer():
    """`CARD_LAYER` 的**实测值**（不再手写）：
      · 有卡袋      → "bag"        —— 按卡袋真实判定（完整清单）
      · 无卡袋有证据 → "evidence"   —— 按存档 `cardEvent.triggerKaiGuan` 判部分卡；
                                      其余仍未知，「evidence」不等于完整卡袋
      · 两者都无    → "unknown"    —— 卡是否生效未知，月结按放行处理并记账
    """
    if _PROVIDER is not None:
        return "bag"
    if _EVIDENCE:
        return "evidence"
    return "unknown"


def accounting():
    d = {k: v for k, v in _STATS.items() if k != "未知"}
    d["未知卡id"] = sorted(_STATS["未知"])[:20]
    d["未知卡数"] = len(_STATS["未知"])
    d["数据源"] = provider_kind()
    d["证据卡数"] = len(_EVIDENCE)
    d["CARD_LAYER"] = layer()
    d["说明"] = ("卡袋来自服务端 S_CardBag（存档内无）；无卡袋时按存档 "
                 "cardEvent.triggerKaiGuan 判部分卡（evidence），仍无证据的按"
                 "「未知→放行」并在此计数——不是假设所有卡已生效")
    return d


def reset_accounting():
    for k in ("放行", "生效", "未持有", "未知放行"):
        _STATS[k] = 0
    _STATS["未知"].clear()
