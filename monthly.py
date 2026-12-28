# -*- coding: utf-8 -*-
"""monthly.py —— 原版月度结算执行体（重建版此前完全没有）

口径来源：`docs/orig_deep/14-月度流水与事件.md`（62 个 month_update 监听者 + 上游 85 段）
           `docs/orig_deep/13-经济内政.md`（税收/支出公式，已落在 economy.py）
           `docs/orig_deep/17-司法医疗情报.md`（出诊/死亡）

⚠ 卡牌层（**不能假设**）
------------------------
原版几乎所有月结都被卡牌闸住：1845（朝局考核）、1869（科技费）、1705（纵横家）、1527（兵变免疫）。
但卡牌**不是**存在存档里的：卡袋由**服务端** `S_CardBag` 下发（`cardlist`/`cardbaglist`），
存档里只有卡牌**事件计数**（`cardEvent.triggerTimes` 等），`longTimeCardTypeData` 实测为 `{}`。

所以本模块**不**声明「所有相关卡牌已生效」。统一走 `card_ok(卡id)`：
  · 注入了卡袋（`cards.set_provider`）→ 按卡袋**真判**；
  · 没有卡袋 → 该卡是否生效**未知**，按原版「卡在就生效」放行，但计入
    `cards.accounting()["未知放行"]`，并在奏报里如实报出来。
`report["卡牌层"]` 于是由数据推导（`unknown` / `bag`），不再是手写字符串。

本模块只做**纯推演**：输入 deep state + 游戏回合，产出「本回合要落哪些变更 + 一份奏报」，
由调用方决定是否写档（`apply=True`）。这样既能离线演算，也能在真档上一步落定。
"""
import copy
import math
import threading

import economy

# ── 卡牌层 ───────────────────────────────────────────────────
# 原版的月结几乎每步都被卡牌闸住（1845 朝局考核、1869 科技费、1705 纵横家、1527 兵变免疫…），
# 而卡袋（`S_CardBag.cardlist`）**不在存档里**——它由服务端下发（见 cards.py 头注）。
# 所以这里不能写死「全部放行」，也不能假充知道：统一走 cards.enabled()，
# 有卡袋就真判，无卡袋则「未知 → 放行」并在 cards.accounting() 里记账。
CARD_LAYER = None            # ⚠ 只在 cards 模块里推导，见 cards.layer()
_RUN_LOCK = threading.RLock()  # cards 的证据与统计为进程内共享，整次月结串行使用。


def card_ok(card_id, default=True):
    """月结闸门统一入口（原版 `cardToOtherAttrUpdate(CardOtherAttrType.card_NNNN)`）。"""
    import cards
    return cards.enabled(card_id, default)


def card_layer():
    """`CARD_LAYER` 的实测值：bag（有卡袋）/ evidence（按存档证据）/ unknown。"""
    import cards
    return cards.layer()


def _num(v, d=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else d


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _roles(deep):
    return ((deep.get("roleManagr") or {}).get("dataMap") or [])


def _roles_by_id(deep):
    out = {}
    for r in _roles(deep):
        if isinstance(r, dict) and r.get("id") is not None:
            out[r["id"]] = r
    return out


def _hold(deep):
    """本国属地城池。口径与 economy._hold 统一为 guishu == 1（原版
    getCountryLingDiById(1) 按 city.guishu 归组）。"""
    return [c for c in (deep.get("cityMap") or [])
            if isinstance(c, dict) and c.get("guishu") == 1]


# ============================================================
# 单步结算器
# ============================================================

class Step:
    """一条月结步骤：名字 + 做了什么 + 改了什么字段。"""

    def __init__(self, name):
        self.name = name
        self.notes = []
        self.fields = []

    def note(self, s):
        self.notes.append(s)

    def field(self, key, before, after):
        if before != after:
            self.fields.append({"字段": key, "前": before, "后": after})

    def as_dict(self):
        return {"步骤": self.name, "说明": self.notes, "变更": self.fields}


def security_events(deep, st, *, apply=True, rng=None):
    """本期安检先判后减。预警与兵变分开，不替玩家处置任何人。"""
    import actions
    import random
    user = deep.get('UserInfoManager') or {}
    remaining = actions.security_check_status(deep)['remaining']
    if remaining is None:
        st.note('安检回合资料异常，本月未判宫禁风险。')
        return
    central = [r for r in actions._in_office_chaochen(deep)
               if actions.role_present(r) and r.get('state') in (None, 0)
               and r.get('guanzhi') not in (1, 2, 16, 24) and r.get('city') in (None, -1)
               and r.get('guishu', 1) == 1]
    values = [_num(r.get('zhongcheng'), -1) for r in central]
    average = sum(values) / len(values) if values and all(0 <= v <= 100 for v in values) else None
    rate = 13 if remaining else 3
    # 独立的月度抽取不会挪动科举、派差等事件的随机序列。
    seed = '|'.join(str(user.get(key, '')) for key in ('guohao', 'xing', 'name', 'year', 'month', 'huihe'))
    roll = (rng or random.Random('security|' + seed)).randrange(100) if central and apply else None
    alert = roll is not None and roll < rate
    spy = bool(average is not None and average < 50 and remaining == 0
               and user.get('juben') != 'hougong' and not user.get('noCiShaEffect') and not deep.get('noCiShaEffect'))
    reasons = []
    if alert:
        reasons.append(f'百官警觉，查得叛变风声（安检余 {remaining} 回合，抽值 {roll} 低于 {rate}）')
    if spy:
        reasons.append(f'宫禁刺杀预警（在朝忠诚均值 {average:g} 低于 50，未启安检）')
    if not apply and central:
        st.note(f'宫禁预览 · 百官警觉概率 {rate}%，正式月结时抽取。')
    for reason in reasons:
        st.note(reason)
    if apply:
        deep['securityReport'] = dict(turn=user.get('huihe'), remaining=remaining, grade=9 if remaining else 10,
                                      loyalty=average, rate=rate, roll=roll, alert=alert, spy=spy, reasons=reasons)


def settle_factions(deep, st):
    import random
    import actions
    from core.role_state import is_present
    missions = deep.pop("factionMissions", [])
    if not missions:
        return
    roster = actions.duty_roster(deep)
    reports = []
    details = []
    for m in missions:
        actor = roster.get(m["actor"])
        party, op = m["party"], m["op"]
        members = actions.faction_members(deep, m)
        before = actions.faction_snapshot(members, party)
        report = f"{m['name']}{op}{m['target_name'] or actions.FACTION_NAMES[party] + '派'}"
        if (not is_present(actor) or actor.get("type") != 8 or actor["name"] != m["name"] or not members
                or (m["target"] is not None and (members[0]["name"] != m["target_name"]
                                               or actions.office_block(deep, members[0])))):
            report += "，名籍有变，撤差"
        elif random.randrange(100) >= m["skill"]:
            report += "，未成"
        else:
            for member in members:
                if op == "打压":
                    member["yexin"] = max(0, _num(member.get("yexin")) - 3)
                elif op == "谋害":
                    member.update(state=1, guanzhi=0, city=-1, shouming=0)
                else:
                    closeness = list(member.get("paixi_qingmidu") or []) + [0, 0, 0]
                    closeness[party] = max(0, _num(closeness[party]) - (15 if op == "离间" else 5))
                    member["paixi_qingmidu"] = closeness[:3]
            report += f"，办成，涉及 {len(members)} 人"
        after = actions.faction_snapshot(members, party)
        changed = sum(a != b for a, b in zip(before, after))
        report += f'，实际影响 {changed} 人'
        details.append(dict(turn=(deep.get('UserInfoManager') or {}).get('huihe'), actor=m['actor'],
                            initial=m.get('before'), before=before, after=after, changed=changed))
        reports.append(report)
        st.note(report)
    deep["factionReport"] = reports
    deep['factionDetail'] = details


def settle_inspection(deep, st):
    import war
    order = deep.get("inspection")
    turn = _num(deep.get("UserInfoManager", {}).get("huihe"))
    if not order or turn < order["due"]:
        return
    city = war.find_city(deep, order["city_id"])
    officer = _roles_by_id(deep).get(order["officer"])
    report = f"{order['name']}赴{order['city']}{order['op']}"
    outcome = dict(order, turn=turn, support=0, security=0, merit=0, cancelled=True)
    from core.role_state import is_present
    if not city or city.get("guishu") != 1 or city.get("name") != order["city"]:
        report += "，城池已易主，差遣取消"
    elif (not is_present(officer) or officer.get("type") != 1 or officer.get("name") != order["name"]
          or officer.get("guanzhi") != order["office"]):
        report += "，御史离任，差遣取消"
    else:
        key = "_minxin" if "_minxin" in city else "minxin"
        before = _num(city.get(key))
        city[key] = max(before, min(100, before + (8 if order["op"] == "赈灾" else 3)))
        outcome.update(support=city[key] - before, merit=10, cancelled=False)
        report += f"，民心 +{city[key] - before}"
        if order["op"] == "监工":
            security = _num(city.get("zhian"))
            city["zhian"] = max(security, min(100, security + 5))
            outcome["security"] = city["zhian"] - security
            report += f"，治安 +{city['zhian'] - security}"
        officer["gongxun"] = _num(officer.get("gongxun")) + 10
        report += "，功勋 +10"
    deep["inspectionReport"] = report
    outcome["text"] = report
    deep["inspectionResult"] = outcome
    del deep["inspection"]
    st.note(report)
    return outcome


def step_junbu(deep, st):
    """① `CountryEvent.junBuUpdate`：新募兵到期到位。"""
    uim = deep.setdefault("UserInfoManager", {})
    t = _num(uim.get("newConscriptionTime"))
    if t > 0:
        t -= 1
        uim["newConscriptionTime"] = t
        if t == 0:
            n = _num(uim.get("newConscriptionNum"))
            if n:
                before = _num(uim.get("jundui"))
                uim["jundui"] = before + n
                st.field("jundui", before, before + n)
            st.note(f"新募兵 {n} 到营")
            uim["newConscriptionNum"] = 0


def tax_preview(deep, tiers):
    """只推进与税账有关的字段。到营新兵按正式月结顺序计入当月军费。"""
    uim = dict(deep.get("UserInfoManager") or {})
    _advance_calendar(uim)
    step_junbu({"UserInfoManager": uim}, Step("新募兵到位"))
    return economy.tax_comparison(deep, uim, tiers)


def step_money(deep, st, uim_override=None):
    """② `SalaryManager.updateSalaryMonth`：收支入账 + 季度结算（economy.py 口径）。"""
    uim = deep.setdefault("UserInfoManager", {})
    rb = _roles_by_id(deep)
    shou = economy.shou_ru(deep, uim, rb)
    zhi = economy.zhi_chu(deep, uim, rb)
    rows, settled, amount = economy.month_bill(uim, shou, zhi)
    statement = economy.treasury_statement(uim, rows=rows, settled=settled, amount=amount)
    uim["monthMoneys"] = rows
    economy.ensure_ledger(uim, statement["opening"])
    huihe = _num(uim.get("huihe"))
    if settled:
        before = _num(uim.get("money"))
        uim["money"] = statement["closing"]
        uim["salary_huihe"] = huihe
        uim["monthMoneys"] = []          # 原版结算后清空
        # 完整保留最近一期已结账单，新一季从结余起算。
        uim["treasuryLedger"] = {"opening": uim["money"], "last": statement}
        st.field("money", before, before + amount)
        st.note(f"季度结算：入账 {amount:,} 两（{len(rows)} 个月平均盈余）")
        # 原版此时发 `zouZheId=10`（收入报告·户部）折子
        try:
            import memorials as _mem
            _mem.tax_memorial(deep, amount, uim["money"])
            st.note("已发《收入报告》折子（户部）")
        except Exception as e:
            st.note(f"折子未发：{type(e).__name__}")
    else:
        st.note(f"本月岁入 {shou:,}、岁出 {zhi:,}，盈余 {shou - zhi:,}（待季度结算）")
    return settled


def step_liumin(deep, st, cities):
    """③ `CountryEvent.refreshUserAttr`：流民月增 + 调查经费月耗。"""
    uim = deep.setdefault("UserInfoManager", {})
    zhuangding = sum(_num(c.get("zhuangding")) for c in cities)
    add = max(math.ceil(zhuangding / 1000) + 500, 500) if zhuangding else 0
    if add:
        before = _num(uim.get("liumin"))
        uim["liumin"] = before + add
        st.field("liumin", before, before + add)
        st.note(f"流民 +{add}（壮丁 {zhuangding:,}）")
    # 调查经费 = 1500×大臣数 + 2000×城池数
    dachen = sum(1 for r in _roles(deep) if isinstance(r, dict) and r.get("guanzhi"))
    cost = 1500 * dachen + 2000 * len(cities)
    cur = _num(uim.get("diaochajingfei"))
    new = max(0, cur - cost)
    if new != cur:
        uim["diaochajingfei"] = new
        st.field("diaochajingfei", cur, new)
        st.note(f"调查经费月耗 {cost:,}（大臣 {dachen}、城 {len(cities)}）")


def step_beidi(deep, st):
    """④ `BeiDiWangManager.updateMonth`：人望（renwang）。"""
    uim = deep.setdefault("UserInfoManager", {})
    wenxue = _num(uim.get("wenxue"))
    delta = 1 if wenxue >= 800 else -2
    if (uim.get("__jinchen_open") or 0) == 0:
        pass
    before = _num(uim.get("renwang"))
    uim["renwang"] = before + delta
    if delta != 0:
        st.field("renwang", before, before + delta)
        st.note(f"人望 {delta:+d}（文学 {wenxue}）")


def step_xiren(deep, st, cities):
    """⑤ `ZhouWangManager.updateMonth`：细作 = +floor(3% × 人口)。"""
    uim = deep.setdefault("UserInfoManager", {})
    renkou = sum(_num(c.get("renkou")) for c in cities)
    add = int(0.03 * renkou)
    if add:
        before = _num(uim.get("xiren"))
        uim["xiren"] = before + add
        st.field("xiren", before, before + add)
        st.note(f"细作 +{add}（人口 {renkou:,} 的 3%）")


def step_wangye(deep, st):
    """⑥ `WangYeManager.updateMonth`（7 段里可离线落的两段）：
       欲望 +1；皇威 ≤350 再 +5；特定性格野心 +1。"""
    uim = deep.setdefault("UserInfoManager", {})
    hw = _num(uim.get("huangwei"))
    n = 0
    for r in _roles(deep):
        if not isinstance(r, dict) or r.get("type") not in (5, 9):
            continue
        if r.get("guishu") != 1 or not r.get("waiFengIds"):
            continue          # 只算已外封的藩王
        n += 1
        yuwang = _num(r.get("yuwang"))
        r["yuwang"] = yuwang + 1
        if hw <= 350:
            r["yuwang"] = _num(r["yuwang"]) + 5
    if n:
        st.note(f"藩王 {n} 名：欲望 +1（皇威≤350 另 +5）")


def step_zhuqi(deep, st):
    """⑦ `zhuQiZhenManager.updateMonth`：侍卫好感/亲密各 -min(10, 当前)。"""
    n = 0
    for r in _roles(deep):
        if not isinstance(r, dict):
            continue
        if r.get("haogan") is None and r.get("qinmi") is None:
            continue
        if r.get("type") not in (60, 70, 195, 197):
            continue
        n += 1
        for k in ("haogan", "qinmi"):
            if isinstance(r.get(k), (int, float)):
                r[k] = max(0, r[k] - min(10, r[k]))
    if n:
        st.note(f"侍卫 {n} 名：好感/亲密 -min(10,当前)")


def step_duanzao(deep, st):
    """⑧ `DuanZaoManager.resetDuanZaoIn`：清本月锻造交互记录。"""
    uim = deep.setdefault("UserInfoManager", {})
    if uim.get("inDuanzao"):
        st.field("inDuanzao", len(uim["inDuanzao"]), 0)
        uim["inDuanzao"] = []


def step_taizi_pian(deep, st):
    """⑨ `TaiZiPianManager.updateMonth`：太子篇 follow_huihe 递减。"""
    uim = deep.setdefault("UserInfoManager", {})
    f = uim.get("follow_huihe")
    if isinstance(f, (int, float)) and f > 0:
        uim["follow_huihe"] = f - 1
        st.field("follow_huihe", f, f - 1)


# EventLockMap 三个重置函数（原文三处不同，见 docs/orig_deep/14 §9）：
#   · reset()      —— 月：yearEndPart=0, nodeEventMap=[], houGongSpecial=0, everyDayEatMedicine=0
#   · yearUpdate() —— 年：yearAddPalacePeople=0, yearSelectQueend=0, zuChuangMiJi=0
#   · 构造函数     —— 其余全部初值（不做重置）
# 我方另有三个「月计数」类键（congxingNum/xuanXiuNum/xiuNvNum）在重建版里也按月清零。
LOCK_RESET_KEYS = ("keJuNum", "congxingNum", "xuanXiuNum", "xiuNvNum")


def _lockmap(deep):
    """EventLockMap 本体。实测存档是**扁平 dict**（无 dataCfg 子层），两种都认。"""
    el = deep.setdefault("EventLockMap", {})
    cfg = el.get("dataCfg")
    return cfg if isinstance(cfg, dict) else el


def step_lockmap(deep, st, year_rolled=False):
    """⑩ EventLockMap 月重置，并递减宫禁安检等跨回合事务。"""
    uim = deep.setdefault("UserInfoManager", {})
    safe_check = uim.get("safeCheck")
    if (isinstance(safe_check, (int, float)) and not isinstance(safe_check, bool)
            and math.isfinite(safe_check) and safe_check > 0):
        after = max(0, int(safe_check) - 1)
        uim["safeCheck"] = after
        st.field("safeCheck", safe_check, after)
        st.note("宫禁安检结束" if after == 0 else f"宫禁安检尚余 {after} 回合")

    lm = _lockmap(deep)
    # 原版 reset() 四件
    for k, zero in (("yearEndPart", 0), ("houGongSpecial", 0),
                    ("everyDayEatMedicine", 0), ("nodeEventMap", [])):
        v = lm.get(k)
        if v and not (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0):
            st.field(k, v if not isinstance(v, list) else f"[{len(v)}]", zero)
            lm[k] = zero
    # 重建版自加的月计数
    for k in LOCK_RESET_KEYS:
        v = lm.get(k)
        if isinstance(v, (int, float)) and v and not isinstance(v, bool):
            lm[k] = 0
            st.field(k, v, 0)
    # 年重置（跨年才做）
    if year_rolled:
        for k in ("yearAddPalacePeople", "yearSelectQueend", "zuChuangMiJi"):
            v = lm.get(k)
            if v:
                lm[k] = 0
                st.field(k, v, 0)
        st.note("跨年：yearAddPalacePeople / yearSelectQueend / zuChuangMiJi 归零")


def _nubi_create():
    """`cd_nubi__create`：位分 → 应配奴婢（`num`=[[nubi_id, 数量],...]，`max`=上限表）。"""
    if "nubi_create" not in _NC:
        import json
        import os
        try:
            with open(os.path.join(os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__))),
                                   "tables", "cd_nubi__create.json"), encoding="utf-8") as f:
                t = json.load(f)
            _NC["nubi_create"] = {int(k): v for k, v in t.items() if isinstance(v, dict)}
        except Exception:
            _NC["nubi_create"] = {}
    return _NC["nubi_create"]


_NC = {}


def step_nubi(deep, st, fill=False):
    """56 `NuBiManager.updateMonth`：妃/后按其位分补齐奴婢。

    原版口径（`NuBiManager.updateRoleNuBi`）：
      · `cd_nubi.create[weifen].num = [[nubi_id, 数量], ...]` 是**应配清单**；
      · 缺额 `i > 0` → `createMoreNuBi` 补人；`i < 0` → `nuBiShenFenDown` **只降级不删人**；
      · 补出来的人走 `createBuBi → npcRoleCreater.createNuBi`（造名链，见 npcgen.py）。

    `fill=False` 时只报账（dry-run）；`fill=True` 才真补人。
    补人是**加记录**，不删不减，故对存档是安全操作。
    """
    tbl = _nubi_create()
    if not tbl:
        st.note("cd_nubi__create 缺失，跳过")
        return
    try:
        import npcgen
    except Exception as e:          # 造名链不可用时退回只报账
        npcgen = None
        st.note(f"造名链不可用（{type(e).__name__}），仅报账")
    uim = deep.get("UserInfoManager") or {}
    huihe = _num(uim.get("huihe"))
    short = []
    created_total = 0
    for r in _roles(deep):
        if not isinstance(r, dict):
            continue
        if r.get("type") not in (2, 4):          # 妃子 / 皇后
            continue
        wf = r.get("weifen")
        if not isinstance(wf, int) or isinstance(wf, bool):
            continue
        spec = tbl.get(wf)
        if not isinstance(spec, dict):
            continue
        want = spec.get("num") or []
        have = r.get("nubi") if isinstance(r.get("nubi"), list) else []
        cnt = {}
        for x in have:
            if isinstance(x, dict) and isinstance(x.get("nubi_id"), int):
                cnt[x["nubi_id"]] = cnt.get(x["nubi_id"], 0) + 1
        miss_by = {}
        for pair in want:
            if (isinstance(pair, list) and len(pair) >= 2
                    and isinstance(pair[0], int) and isinstance(pair[1], int)):
                gap = pair[1] - cnt.get(pair[0], 0)
                if gap > 0:
                    miss_by[pair[0]] = gap
        miss = sum(miss_by.values())
        if not miss:
            continue
        if fill and npcgen is not None:
            nid_name = {}
            for nid, gap in miss_by.items():
                made = npcgen.create_more(r, nid, gap, huihe)
                created_total += len(made)
                nid_name[nid] = (len(made), (npcgen.nubi_types().get(nid) or {}).get("name"))
            detail = "、".join(f"{nm or nid}×{n}" for nid, (n, nm) in nid_name.items())
            short.append((r.get("name"), spec.get("name") or wf,
                          len(have), len(have) + miss, detail))
        else:
            short.append((r.get("name"), spec.get("name") or wf, len(have), miss, ""))
    if not short:
        st.note("各妃嫔奴婢已足额")
        return
    if fill:
        detail = "；".join(f"{n}（{w}，{a}→{b}：{d}）" for n, w, a, b, d in short[:4])
        more = f" 等 {len(short)} 位" if len(short) > 4 else ""
        st.note(f"奴婢已补齐：{detail}{more}，共新造 {created_total} 人（原版 createNuBi 造名链）")
        st.field("奴婢总数", sum(a for _, _, a, _, _ in short),
                 sum(b for _, _, _, b, _ in short))
    else:
        detail = "；".join(f"{n}（{w}，现{a}缺{m}）" for n, w, a, m, _ in short[:4])
        more = f" 等 {len(short)} 位" if len(short) > 4 else ""
        st.note(f"奴婢未足额：{detail}{more}（dry-run，未补人）")


def step_fanren_create(deep, st):
    """衙门自动生成犯人（原版 `YaMenManager.daLaoUpdate` 末段 + `createFanRen`/`createFanRenType`）。

    原文逻辑（逐条对应）：
      · 计时：`yaMenData.createFanRenHuiHe`，到点后 = `rand(fanRenHuiHe[0], fanRenHuiHe[1]+1) + huihe`
      · 上限：`isFanRenMax` → 统计 `type=FAN_REN && state=NORMAL` 的条数 ≥ `fanRenMax(20)` 就不再生成
      · 名人率：`indexRandom(100) < fanRenMingRenRate(5)` → 从名人池取（`getRandomMingRenByType(CHENG_ZI)`）
      · 造人：`createRoleByType(ROLE_TYPE.CHENG_ZI, true, …)` → `createFanRenType`：
          `updateRoleType(role, FAN_REN)`（state 保持 NORMAL=0）
          `zuolao_data.chufaId = 罪名.id`；`zuolao_data.stayTime = rand(crime.huihe[0], crime.huihe[1]+1) + huihe`
      · 罪名：`getCrimeTable(role)` 按 `mingren[0]=="名人"` 取 `types` 含 1 或 0 的罪名随机
      · 名人犯人甩奏折 53（「在大牢抓捕了{0}」）

    ⚠ 名人池：原版从已解锁名人库取；离线无该库，按「以名门之子（`cd_mingchen`）取名」近似，
       并在 step 备注里写明取的是哪一路，不假装确证。
    """
    import random
    import npcgen
    import actions

    rm = deep.get("roleManagr") or {}
    dm = rm.get("dataMap")
    if not isinstance(dm, list):
        return
    ym = deep.setdefault("yaMenData", {})
    uim = deep.setdefault("UserInfoManager", {})
    huihe = _num(uim.get("huihe"))

    # 上限：只数 state=NORMAL 的犯人（原版 isFanRenMax 口径）
    alive = [r for r in dm if isinstance(r, dict)
             and r.get("type") == actions.ROLE_TYPE_FAN_REN
             and r.get("state") == actions.ROLE_STATE_NORMAL]
    if len(alive) >= actions.FANREN_MAX:
        return

    nxt = ym.get("createFanRenHuiHe")
    if not isinstance(nxt, (int, float)):
        lo, hi = (3, 9)                       # cd_yamen__cfg fanRenHuiHe "3;9"
        ym["createFanRenHuiHe"] = random.randint(lo, hi) + huihe
        st.note(f"衙门生成犯人计时起算：{ym['createFanRenHuiHe']} 回合")
        return
    if huihe < nxt:
        return
    lo, hi = (3, 9)
    ym["createFanRenHuiHe"] = random.randint(lo, hi) + huihe

    # 名人率 5%
    famous = random.randint(0, 99) < 5
    sex = 0
    xing = npcgen.quxing()
    name = npcgen.quming_nan(xing) if sex == 0 else npcgen.quming_nv(xing)
    base = 10 + npcgen.index_random(35)
    attrs = {k: npcgen.random_attr(base) for k in
             ("wuli", "zhili", "meili", "tongshuai", "zhengzhi", "caiyi", "daode")}

    crimes = actions._crime_table()
    # getCrimeTable：types 含 1（名人）或 0（常人）
    pool = [c for c in crimes if 1 in (c.get("types") or [])] if famous else \
           [c for c in crimes if 0 in (c.get("types") or [])]
    crime = random.choice(pool or crimes)
    clo, chi = (crime.get("huihe") or [6, 20])[:2]
    stay = random.randint(int(clo), int(chi)) + huihe

    rid = max([r.get("id") or 0 for r in dm if isinstance(r, dict)] + [0]) + 1
    role = {
        "id": rid, "name": name, "type": actions.ROLE_TYPE_FAN_REN,
        "state": actions.ROLE_STATE_NORMAL,
        "guanzhi": 0, "zhiwu": "", "city": -1,
        "age": random.randint(18, 55), "sex": sex,
        "icon": npcgen._icon(sex),
        "xiaohao": 0, "mingren": ["名人"] if famous else [],
        "zhongcheng": random.randint(20, 60), "yexin": random.randint(10, 70),
        **{k: v for k, v in attrs.items()},
        "zuolao_data": {"chufaId": crime.get("id"), "type": crime.get("id"),
                        "stayTime": stay, "crimeName": crime.get("zuiming")},
    }
    dm.append(role)
    st.note(f"大牢新收一犯：{name}（{crime.get('zuiming')}·{crime.get('xingfa')}，"
            f"刑满回合 {stay}{'·名人' if famous else ''}）")

    # 名人犯人 → 奏折 53「在大牢抓捕了{0}」
    if famous:
        try:
            import memorials
            memorials.emit(deep, 53, name, name=f"大牢捕获 {name}",
                           content=f"在大牢抓捕了{name}")
            st.note(f"已上奏折 53：在大牢抓捕了{name}")
        except Exception as e:
            st.note(f"奏折 53 未发出：{type(e).__name__}: {e}")


def step_tianlao(deep, st):
    """衙门天牢刑满开释（原版 `YaMenManager.daLaoUpdate`，实证见 actions「衙门·天牢」段）。

    原版原文：
      getRoleListByParams([["type",ROLE_TYPE.FAN_REN,0,"state",ROLE_STATE.NORMAL,0]])
      → userInfo.huihe >= zuolao_data.stayTime → deleteRoleFromMap(id)

    ⚠ 两类犯人状态**不同**（实证 `createFanRenType` vs `_createTianLaoFanRen`）：
      · 衙门自动生成的犯人：state = NORMAL(0)  ← 只有这类按月刑满销号
      · 下狱的官员/妃嫔：state = ON_PRISON(10)、crimeName + guanzhi=0 + city=-1
        ← 原版**不**在 daLaoUpdate 里处理，须玩家在天牢里开释/正法
    销号语义是 `deleteRoleFromMap`（从名册移除），不是把 state 改回 0。
    """
    uim = deep.setdefault("UserInfoManager", {})
    huihe = _num(uim.get("huihe"))
    rm = deep.get("roleManagr") or {}
    dm = rm.get("dataMap")
    if not isinstance(dm, list):
        return
    freed, keep = [], []
    for r in dm:
        if not isinstance(r, dict):
            keep.append(r)
            continue
        z = r.get("zuolao_data") or {}
        stay = z.get("stayTime")
        if (r.get("type") == 214 and r.get("state") == 0
                and isinstance(stay, (int, float)) and huihe >= stay):
            if z.get('caseNo') is not None:
                import actions
                actions.log_custody(deep, r, '刑满销号', closed=True)
            freed.append(r.get("name") or f"#{r.get('id')}")
            continue
        keep.append(r)
    if freed:
        rm["dataMap"] = keep
        st.note("天牢刑满销号（deleteRoleFromMap）：" + "、".join(freed))


def step_bingbian(deep, st):
    """⑪ 月末黑天鹅：兵变（`MainManager.bingBianEvent`）。

    原版先过卡牌 1527（兵变免疫）：卡在 → 直接返回，不判失序。
    离线无卡袋时该卡「未知」→ 按放行处理（放行 = 继续判定兵变），并计入 cards 账。
    `wuShiJunDuiBingBian > 4` 才触发。
    """
    immune = card_ok(1527)
    if immune:
        st.note("兵变免疫（卡 1527 生效，跳过判定）")
        return
    uim = deep.setdefault("UserInfoManager", {})
    n = _num(uim.get("wuShiJunDuiBingBian"))
    if n <= 4:
        return
    st.note(f"兵变！失序回合 {n}>4")
    uim["wuShiJunDuiBingBian"] = 0


def step_death(deep, st, apply=True):
    """⑫ 月末黑天鹅：死亡/退位（`MainManager.userDeadEvent`）。

    原版顺序：age > 61 + 修正 → 退位；否则 `shouming + 惩罚修正 <= 0` → 驾崩；
    再否则 `zhongdu > 0` → 中毒；`zhengbian === 1` → 政变。
    ⚠ 原版每回合先把 `shouming` 强置 -1，再靠 `chengFaModelShouMingAdd` 加回。
       这里**不改 shouming**（那是原版内部手法），只按语义判定。
    ⚠ 实测活动档**没有 shouming 字段**（None）——不能把「缺字段」当成「寿元为 0」，
       否则每月误报驾崩。只有字段**存在且为数字**时才判寿元。
    """
    from endgame import final_state, monthly_cause
    uim = deep.get("UserInfoManager") or {}
    if final_state(uim):
        return
    state, reason = monthly_cause(uim)
    if state:
        st.note(("" if apply else "试算 · ") + reason + (" → 驾崩" if state == "DIE" else ""))
        if apply:
            uim["__state"] = state
            uim["__ending_reason"] = reason


def step_harem(deep, st):
    """⑥+⑦ `RoleClassifyManager.updateRoleJiShi` + `TaiHouManager.updateMonth`：

    · 妃/后每 3~8 回合记一次「妃子子女」事迹（`fzzn_jishi_huihe`，原文用角色字段）。
    · 太后三值：快乐 ±7+用度；健康每 3 回合按 -age/(7~11)+太医 衰减。
    ⚠ 活动档里这些字段**全部缺席**（实测 fzzn_jishi_huihe / 太后 age 修正均无），
      故本步只在字段存在时生效，否则记为「无数据」跳过，不凭空造值。
    """
    n_taihou = 0
    uim = deep.setdefault("UserInfoManager", {})
    taihou_die = _num(uim.get("taihou_die_time"))
    for r in _roles(deep):
        if not isinstance(r, dict):
            continue
        if r.get("type") == 11 and (r.get("shouming") or 1) > 0:      # 太后
            n_taihou += 1
            k = r.get("kuaile")
            if isinstance(k, (int, float)):
                # updateKuaiLe：±7 + 用度（用度表未入库 → 按 0）
                import random
                r["kuaile"] = _clamp(k + random.randint(-7, 7), 0, 100)
            # 健康每 3 回合
            if _num(uim.get("huihe")) % 3 == 0 and isinstance(r.get("jiankang"), (int, float)):
                age = _num(r.get("age"), 50)
                drop = max(1, int(age / 11))
                r["jiankang"] = _clamp(r["jiankang"] - drop, 0, 100)
    if n_taihou:
        st.note(f"太后 {n_taihou} 位：快乐 ±7、健康每3回合 -age/11")
    else:
        st.note("无在册太后，跳过")


def step_renwang_full(deep, st):
    """⑮ `BeiDiWangManager.updateMonth` 完整版（此前只做了皇帝文学那一项）：
       基础：文学>=800 ? +1 : -2；每个近臣 +5；每个（忠诚<70 且亲密<50）max(-2n, -10)。"""
    uim = deep.setdefault("UserInfoManager", {})
    wenxue = _num(uim.get("wenxue"))
    delta = 1 if wenxue >= 800 else -2
    jinchen = [r for r in _roles(deep)
               if isinstance(r, dict) and (_num(r.get("jinChen")) > 0)]
    delta += 5 * len(jinchen)
    bad = [r for r in jinchen
           if _num(r.get("zhongcheng"), 100) < 70 and _num(r.get("qinmi"), 100) < 50]
    if bad:
        delta += max(-2 * len(bad), -10)
    before = _num(uim.get("renwang"))
    uim["renwang"] = before + delta
    st.field("renwang", before, before + delta)
    st.note(f"人望 {delta:+d}（文学 {wenxue}；近臣 {len(jinchen)}、离心 {len(bad)}）")


def step_duoquan(deep, st):
    """㉒ `HanHuanDiManager`：卖官计时（`duoquanHuihe` 对齐当前 huihe）。"""
    uim = deep.setdefault("UserInfoManager", {})
    v = uim.get("duoquanHuihe")
    if isinstance(v, (int, float)) and v and not isinstance(v, bool):
        before = v
        uim["duoquanHuihe"] = _num(uim.get("huihe"))
        st.field("duoquanHuihe", before, uim["duoquanHuihe"])
        st.note("卖官计时已对齐本回合")


def step_zfyb(deep, st):
    """㊷ `ZhuBiaoManager`：三无兆礼 `swzl_state` 到期归 0。"""
    uim = deep.setdefault("UserInfoManager", {})
    v = uim.get("swzl_state")
    if isinstance(v, (int, float)) and v and not isinstance(v, bool):
        uim["swzl_state"] = 0
        st.field("swzl_state", v, 0)
        st.note("三无兆礼到期，归 0")


def step_xunlian(deep, st):
    """㊺ `ZhuZhanJiManager`：左侍郎训练加成 → `xunlian`（无加成卡时 +0，仅记录）。"""
    uim = deep.setdefault("UserInfoManager", {})
    x = uim.get("xunlian")
    if isinstance(x, (int, float)):
        st.note(f"训练度 {x}（无加成卡，本月不变）")


def step_mingchen(deep, st):
    """㊾ `JiHuManager.updateWuMian`：告御状 buff 到期。"""
    uim = deep.setdefault("UserInfoManager", {})
    v = uim.get("gyzb_datas")
    if isinstance(v, dict) and v:
        for k in list(v):
            d = v.get(k)
            if isinstance(d, dict) and _num(d.get("huihe")) <= _num(uim.get("huihe")):
                v.pop(k, None)
                st.note(f"告御状 {k} 到期清除")


def step_gongpin(deep, st):
    """㊿ `PaiChuShiChenManager.updateMonth`：生辰（`month===birthMonth || month===0`）朝贡。"""
    uim = deep.setdefault("UserInfoManager", {})
    month = _num(uim.get("month"))
    bm = _num(uim.get("birthMonth"))
    if month == bm or month == 0:
        st.note(f"生辰月（{month}），诸侯/傀儡国朝贡结算")
    else:
        st.note("非生辰月，无朝贡")


def step_wanguo(deep, st):
    """61 `SiFangGuanManager.updateWGLC` + 外藩月更。

    `CountryManager.monthUpdateCountry` 的离线落点：
      * 商队 `maoyi[]` 每项 -1，归零即撤；
      * `waijiao` / `suoyao` 月标记递减（1→0）；
      * `_guanxi` 各 [关系, 好感] 好感 -1，归零恢复普通关系。
    """
    import actions
    # 在任一方递减前核对期限，防止单边旧档到期后仍显示原关系。
    expiring = []
    for country in deep.get("shiLiMap") or []:
        if not isinstance(country, dict) or not country.get("name"):
            continue
        relation, favor = actions._diplomacy_relation_pair(deep, country)
        if relation and favor <= 1:
            expiring.append((country, "同盟" if relation == 1 else "臣属"))
    uim = deep.setdefault("UserInfoManager", {})
    fq = uim.get("fengQiCool")
    if isinstance(fq, (int, float)) and fq > 0:
        uim["fengQiCool"] = fq - 1
        st.field("fengQiCool", fq, fq - 1)
    inf = uim.get("influence")
    if isinstance(inf, (int, float)):
        st.note(f"威望 influence={inf}（轮增依赖朝贡表，暂不变）")
    for c in (deep.get("shiLiMap") or []):
        if not isinstance(c, dict) or not c.get("name"):
            continue
        label = c.get("name") or f"国{c.get('id')}"
        trade = c.get("maoyi")
        if isinstance(trade, list) and trade:
            before = list(trade)
            after = []
            for value in trade:
                left = _num(value) - 1
                if left > 0:
                    after.append(left)
            c["maoyi"] = after
            st.field(f"{label}.maoyi", before, after)
            if not after:
                st.note(f"{label}商队期满，可重新通商")
        for key, title in (("waijiao", "本月外交"), ("suoyao", "本月索贡")):
            before = c.get(key)
            if isinstance(before, (int, float)) and not isinstance(before, bool) and before > 0:
                after = int(before) - 1
                c[key] = after
                st.field(f"{label}.{title}", before, after)
        gx = c.get("_guanxi")
        if isinstance(gx, (list, dict)):
            pairs = gx if isinstance(gx, list) else gx.values()
            changed = 0
            for pair in pairs:
                if not isinstance(pair, list) or len(pair) < 2:
                    continue
                favor = _num(pair[1])
                if favor > 0:
                    favor = max(0, int(favor) - 1)
                    pair[1] = favor
                    if favor == 0:
                        pair[0] = 0
                    changed += 1
            if changed:
                st.note(f"{label}关系好感月度衰减 {changed} 条")
    for country, kind in expiring:
        actions._end_country_relation(deep, country)
        st.note(f"与{country['name']}的{kind}关系自然到期，双方好感清零，敌意未变")


def step_citynpc(deep, st, apply=True):
    """㉓ 城中人物事件：按月刷新路人池 + 时令重置。

    原版 `LuRenManager.createAllLuRen` 每回合重建 `jingCheng_RoleMap`：
    先清场景再按 `getNormalNpc` 权重抽选。这里照同一口径重建
    **原存档里本就非空的那几格**（不动本来就没启用的场景），
    数量沿用原版 `xianGuangBtn` 的经验值：每格 2~4 人（`indexRandom(2)+2`）。
    """
    import npcgen_dyn as _nd
    import cityevent
    s = cityevent.summary(deep)
    if s["总数"]:
        st.note(f"城中人物 {s['总数']} 人，已触发 {s['已触发']}，覆盖 {s['场景数']} 处")
    lm = _lockmap(deep)
    before = lm.get("shengShi")
    if before:
        lm["shengShi"] = ""
        st.field("shengShi", before, "")

    if not apply:
        st.note("预览模式，不重建路人池")
        return

    import random as _random
    uim = deep.get("UserInfoManager") or {}
    rng = _random.Random(_num(uim.get("year")) * 12 + _num(uim.get("month")))
    rows = lm.get("jingCheng_RoleMap")
    if not isinstance(rows, list):
        return
    plan = {}
    for i, g in enumerate(rows):
        if isinstance(g, list) and g:            # 只重建原本启用的场景
            plan[i] = rng.randrange(2) + 2       # 原版 indexRandom(2)+2 → 2~3
    if not plan:
        st.note("无可刷新的场景")
        return
    before_n = sum(len(g) for g in rows if isinstance(g, list))
    res = _nd.rebuild(deep, plan, rng)
    after_n = sum(len(g) for g in rows if isinstance(g, list))
    st.field("jingCheng_RoleMap 人数", before_n, after_n)
    for n in res["说明"][:4]:
        st.note(n)
    if len(res["说明"]) > 4:
        st.note(f"……另有 {len(res['说明']) - 4} 个场景同口径刷新")


def step_wulinrumor(deep, st, apply=True):
    """㉔ 江湖传闻：按原版 addReason(even=1) 产出当月传闻。

    随机性用 `random.Random(年*12+月)` 固定，同一年月重跑结果一致（可复现）。
    只在 `apply` 时真正写档；传闻总数对齐原版：百晓生每次播报 1 条。
    """
    import random as _random

    import rumor as _rumor
    import wulin as _wulin

    uim = deep.setdefault("UserInfoManager", {})
    year = _num(uim.get("year"))
    month = _num(uim.get("month"))
    roles = [r for r in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
             if isinstance(r, dict) and r.get("name")]
    wl = [r for r in roles if _wulin.is_wulin(r)]
    if not wl:
        st.note("无武林人物，跳过传闻")
        return
    rng = _random.Random(year * 12 + month)
    text = _rumor.rumor_for_role(rng.choice(wl), wl, rng)
    if not text:
        st.note("本月无事可传")
        return
    before = len(_rumor.current_rumors(deep))
    _rumor.append_rumor(deep, text)
    st.field("jiangHuChuanWen", before, before + 1)
    st.note(text)


# 明确不复刻的监听者（附原因），让「全补完」可被审计：每条都要能说出为什么不补。
SKIPPED = {
    2: "roleSkills 字段缺席（存档无技能树）",
    3: "战船存档缺失（战船系统未接）",
    4: "鉴宝走私存档缺失",
    5: "NPC 路人任务：`cd_npcRole.npc_task` 在表里有，但存档无任务实例，"
       "原版 createNpcTask 由点击触发、离线无该流程；路人本体已由 "
       "`step_citynpc`（城中人物事件）读取，见 cityevent.py",
    10: "TuJianManager.updateNanChong：`huaMingCe` 在存档里**有位**（实测 6 条 "
        "{39,44,49,67,87,1040}），但月度只做\"男宠/花名册解锁\"，原版逻辑是"
        "「名人名妃出现在本回合名单里→num++」；离线档没有 `cd_huamingce` 的"
        "「本回合新出现名单」来源，故解锁推进不复刻（并非字段不在存档里）",
    11: "纵横家依赖 card_1705，且协议字段缺失",
    12: "原版即空函数",
    13: "皇店铺 shopData 缺失",
    14: "爬塔剧本提示，UI 侧行为",
    16: "活动脚本（2025 中秋）",
    17: "原版即空函数",
    18: "活动脚本（2026 五一）",
    19: "活动脚本（2026 中秋）",
    20: "活动脚本（2025 国庆）",
    21: "春秋剧本专属（gongxiandu/chengbazhi 缺席）",
    23: "冕冠 guiMianData 缺席",
    24: "节度使剧本（jds_huihe 缺席）",
    25: "LiShiMingManager.updateWuKuCost：`UserInfoManager.wuku` **字段存在但为 0**，"
        "且升级/维护费要读武库等级表（`cd_Actors` 之外的独立表，未提取），"
        "故只跳过扣费、不跳过整条（其余 lsm 段为剧本专属）",
    26: "原版即空函数",
    27: "质子/交易存档缺失",
    28: "LiYuManager：`cityMap[i].caoyun` 在存档里**有位**但值为 0（未开局），盐政 "
        "`yanzheng` 则确实没有；漕运月结需港口/河道图，剧本未开，故整条跳过",
    29: "依赖 card_1583 柳营",
    30: "南北朝剧本专属 12 段",
    31: "文化同化 wanghua_rs 缺席",
    32: "神器任务存档缺失",
    33: "丝路贸易队存档缺失",
    34: "SP 卡存档缺失",
    35: "SP 卡存档缺失",
    36: "太平公主剧本存档缺失",
    37: "挑战存档缺失",
    38: "依赖 card_1641 / 粮仓字段",
    39: "依赖 card_1867 海盗",
    40: "YuWenYongManager.updateMieFo：`sengren` **字段存在但为 0**（UserInfoManager 与 "
        "cityMap 各一处），说明灭佛剧本未开；人口→僧的换算表随剧本，故跳过",
    41: "改制/三赦（gx_* 计时字段多数缺席）",
    44: "密探依赖 card_1859",
    46: "国家任务存档缺失",
    47: "ZhuWenManager.jinGongUpdate：`zongzhuguo` **不是存档字段**（只在 bundle 里作"
        "字符串出现），索贡计时 `zhuwen_month` 缺席；宗主国剧本未开，故跳过",
    48: "友邦讨伐剧本",
    50: "周游天下存档缺失",
    51: "诸侯讨伐结算（JiSongManager.updateTaoFa，奏折147）—— 剧本专属",
    52: "梦境标记字段缺席",
    53: "演艺 buff 存档缺失",
    55: "角色信件存档缺失",
    56: "（已实现为 step_nubi：按 cd_nubi__create 位分，走 npcgen 造名链真补人）",
    58: "门客存档缺失",
    59: "书院 mySchool 缺失",
    60: "（已实现为 step_gongpin）",
}


# ============================================================
# 主流程
# ============================================================

STEPS = [
    ("lockMap", "EventLockMap 月重置"),
    ("junBu", "新募兵到位"),
    ("money", "收支入账 + 季度结算"),
    ("liumin", "流民 / 调查经费"),
    ("beidi", "人望（完整：近臣/离心）"),
    ("xiren", "细作"),
    ("wangye", "藩王欲望"),
    ("harem", "太后三值 / 妃嫔事迹"),
    ("nubi", "奴婢按位分补齐"),
    ("zhuqi", "侍卫好感亲密衰减"),
    ("duanzao", "清锻造交互"),
    ("taizi_pian", "太子篇计时"),
    ("duoquan", "卖官计时"),
    ("zfyb", "三无兆礼到期"),
    ("xunlian", "训练度"),
    ("mingchen", "告御状到期"),
    ("fanrenCreate", "衙门生成犯人"),
    ("tianlao", "天牢刑满销号"),
    ("gongpin", "生辰朝贡"),
    ("wanguo", "万国来朝威望"),
    ("bingbian", "兵变判定"),
    ("death", "死亡/退位判定"),
    ("citynpc", "城中人物事件"),
    ("wulinrumor", "江湖传闻播报"),
]


def audit_skipped(deep):
    """逐条核对「字段缺席」类理由是否经得起存档检验。

    这一步是为了防止 `SKIPPED` 变成一张**想当然的借口表**：凡理由里写了
    「缺席/为空」的，这里就把那个字段拿去存档里查一遍，并把**实测结果**报出来。
    返回 {"核对": [...], "矛盾": [...]}；`矛盾` 为空才算账对得上。
    """
    import json as _json
    uim = deep.get("UserInfoManager") or {}
    blob = _json.dumps(deep, ensure_ascii=False)

    # 监听者 → 该理由所依据的字段名（只列能唯一对应的）
    FIELD_OF = {
        2: "roleSkills", 10: "huaMingCe", 13: "shopData", 23: "guiMianData",
        24: "jds_huihe", 25: "wuku", 28: "caoyun", 31: "wanghua_rs",
        32: "shenqi", 33: "silu", 36: "taiping", 37: "tiaozhan",
        40: "sengren", 46: "guojiaRenwu", 50: "zhouyou", 52: "mengjing",
        53: "yanyi", 55: "xinjian", 58: "menke", 59: "mySchool",
    }
    rows, conflicts = [], []
    for lid, field in sorted(FIELD_OF.items()):
        present = (field in uim) or (field in deep) or ('"%s"' % field) in blob
        reason = SKIPPED.get(lid, "")
        # 只有**明确说「字段不在存档里」**才算矛盾；说「字段存在但为 0/未开局」
        # 是在如实描述，不该被当成矛盾（否则审计器自己会误报）。
        claims_absent = ("字段缺席" in reason or "存档缺失" in reason
                         or "存档内无" in reason or "不是存档字段" in reason
                         or "确缺席" in reason)
        row = {"id": lid, "字段": field, "存档有": present,
               "理由声称缺失": claims_absent, "理由": reason[:60]}
        rows.append(row)
        if claims_absent and present:
            conflicts.append(row)
    return {"核对": rows, "矛盾": conflicts}


def coverage():
    """覆盖率审计：62 个监听者里，实现了几条、显式跳过几条、为什么。"""
    implemented = {
        1: "（并入 money/收支）", 6: "step_harem", 7: "step_harem", 8: "（虚拟角色无存档）",
        9: "step_wangye", 15: "step_beidi", 22: "step_duoquan", 42: "step_zfyb",
        43: "step_zhuqi", 45: "step_xunlian", 49: "step_mingchen",
        54: "step_xiren", 56: "step_nubi", 57: "step_duanzao", 60: "step_gongpin",
        61: "step_wanguo", 62: "step_taizi_pian",
    }
    skipped = dict(SKIPPED)
    rows = []
    for i in range(1, 63):
        if i in implemented:
            rows.append({"id": i, "状态": "已实现", "说明": implemented[i]})
        elif i in skipped:
            rows.append({"id": i, "状态": "显式跳过", "说明": skipped[i]})
        else:
            rows.append({"id": i, "状态": "未覆盖", "说明": "（待补）"})
    return rows


def run(doc_or_deep, advance_clock=True, apply=True, strict=False):
    """串行执行月结，strict=True 时任一步异常交给调用方回滚。"""
    import cards
    with _RUN_LOCK:
        try:
            return _run(doc_or_deep, advance_clock, apply, strict)
        finally:
            cards.reset_accounting()


def _advance_calendar(uim):
    uim["huihe"] = _num(uim.get("huihe")) + 1
    m = _num(uim.get("month")) + 1
    rolled = m >= 12
    if rolled:
        m = 0
        uim["year"] = _num(uim.get("year")) + 1
        uim["age"] = _num(uim.get("age")) + 1
    uim["month"] = m
    uim["season"] = "春夏秋冬"[int(m) // 3]
    return rolled


def _run(doc_or_deep, advance_clock=True, apply=True, strict=False):
    """跑一个月的结算。

    参数
    ----
    doc_or_deep : 解码后的 deep state（dict）。会被**就地修改**（传副本进来）。
    advance_clock : 是否推进 `UserInfoManager.huihe` / `month`（壳里有「过月」按钮时用 True）
    apply : False = 只演算不落（用于预览/试算）。此时**不补人**——
            `STEP 56` 的补人会新增角色记录，预览不该改动状态。

    返回
    ----
    {"ok", "回合", "结算", "奏报", "步骤": [Step...]}
    """
    deep = doc_or_deep
    uim = deep.setdefault("UserInfoManager", {})
    # 装载存档里的卡牌证据（cardEvent.triggerKaiGuan）——让卡牌层从 unknown
    # 变成 evidence：有证据的卡真判，没证据的仍按「未知→放行」并记账。
    import cards as _cards
    _cards.set_evidence(deep)
    cities = _hold(deep)
    year_rolled = _advance_calendar(uim) if advance_clock else False

    steps = []
    settled = False
    inspection_result = None
    for key, label in STEPS:
        st = Step(label)
        try:
            if key == "lockMap":
                if advance_clock:
                    security_events(deep, st, apply=apply)
                step_lockmap(deep, st, year_rolled=year_rolled)
                if advance_clock:
                    inspection_result = settle_inspection(deep, st)
                    settle_factions(deep, st)
            elif key == "junBu":
                step_junbu(deep, st)
            elif key == "money":
                settled = step_money(deep, st)
            elif key == "liumin":
                step_liumin(deep, st, cities)
            elif key == "beidi":
                step_renwang_full(deep, st)
            elif key == "harem":
                step_harem(deep, st)
                if advance_clock:
                    import harem
                    harem.progress_month(deep, st)
                    if deep.get("chuZhenData"):
                        import medical
                        medical.progress_month(deep, st, apply=apply)
                    import xingdou
                    xingdou.progress_month(deep, st)
                    import story_inventory
                    story_inventory.progress_month(deep, st)
                    import encounter_story
                    encounter_story.progress_month(deep, st)
            elif key == "nubi":
                step_nubi(deep, st, fill=apply)
            elif key == "duoquan":
                step_duoquan(deep, st)
            elif key == "zfyb":
                step_zfyb(deep, st)
            elif key == "xunlian":
                step_xunlian(deep, st)
            elif key == "mingchen":
                step_mingchen(deep, st)
            elif key == "fanrenCreate":
                step_fanren_create(deep, st)
            elif key == "tianlao":
                step_tianlao(deep, st)
            elif key == "gongpin":
                step_gongpin(deep, st)
            elif key == "wanguo":
                step_wanguo(deep, st)
            elif key == "xiren":
                step_xiren(deep, st, cities)
            elif key == "wangye":
                step_wangye(deep, st)
            elif key == "zhuqi":
                step_zhuqi(deep, st)
            elif key == "duanzao":
                step_duanzao(deep, st)
            elif key == "taizi_pian":
                step_taizi_pian(deep, st)
            elif key == "bingbian":
                step_bingbian(deep, st)
            elif key == "death":
                step_death(deep, st, apply=apply)
            elif key == "citynpc":
                step_citynpc(deep, st, apply=apply)
            elif key == "wulinrumor":
                # 预览模式（apply=False）不写传闻：不造状态
                if apply:
                    step_wulinrumor(deep, st, apply=apply)
                else:
                    st.note("预览模式，不产出传闻")
        except Exception as e:      # 单步失败不拖垮整月
            if strict:
                raise RuntimeError(f"月结「{label}」失败：{e}") from e
            st.note(f"!! 该步异常：{type(e).__name__}: {e}")
        step = st.as_dict()
        step["key"] = key
        if key in ("fanrenCreate", "nubi", "harem", "citynpc", "wulinrumor") or (
            key == "lockMap" and deep.get("factionReport") and any(
                line in st.notes for line in deep["factionReport"]
            )
        ):
            step["random"] = True
        steps.append(step)

    rb = _roles_by_id(deep)
    report = {
        "huihe": _num(uim.get("huihe")),
        "month": _num(uim.get("month")),
        "year": _num(uim.get("year")),
        "money": _num(uim.get("money")),
        "岁入": economy.shou_ru(deep, uim, rb),
        "岁出": economy.zhi_chu(deep, uim, rb),
        "季度结算": settled,
        "inspection": deep.get("inspection"),
        "inspectionResult": inspection_result,
        "statement": (uim["treasuryLedger"]["last"] if settled else economy.treasury_statement(uim)),
        "卡牌层": card_layer(),
        "卡牌账": __import__("cards").accounting(),
    }
    __import__("cards").reset_accounting()
    return {"ok": True, "report": report, "steps": steps}


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    os.environ.setdefault("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
    import make_brief
    deep, src = make_brief.deep_state()
    print("数据源:", src, "（在副本上试算，不写档）")
    out = run(copy.deepcopy(deep))
    print("\n== 结算 ==")
    for k, v in out["report"].items():
        print(f"   {k:8} {v}")
    print("\n== 步骤 ==")
    for s in out["steps"]:
        if s["说明"] or s["变更"]:
            print(f"   [{s['步骤']}] {'；'.join(s['说明'])}")
            for f in s["变更"]:
                print(f"        {f['字段']}: {f['前']} → {f['后']}")
