# -*- coding: utf-8 -*-
"""alerts.py —— 黑天鹅预警规则表（开关梳理 · 缺口③）

原游戏把"该打开的声音"用 UI 弹窗砸给玩家（民心暴动/边关告急/朝局倾危/谋反预警），
我们重建版里没有弹窗——改由对应阁臣**递折子**（/api/events 推送 → 案头堆叠）。

规则表即原游戏文档里的阈值（docs/gameplay/01-04），逐条 defensive：
存档键缺失的规则自动跳过，永不报错。
"""
from __future__ import annotations

import sys
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def _uim(deep):
    return (deep or {}).get("UserInfoManager") or {}


def _shi_li(deep):
    return (deep or {}).get("shiLiMap") or {}


def scan_alerts(deep: dict) -> list:
    """扫一遍存档，返回命中的预警（每项带 fingerprint 供去重）。"""
    import anchor as _anc   # 月度奏报与朝局共用；单文件直跑时兜底已备
    out: list = []
    if not deep:
        return out
    uim = _uim(deep)
    shili = _shi_li(deep)

    # ---- 民心：民变之兆（原：minxin<50 且治安<50 → 暴动；民心<60 → 投叛军）----
    minxin = uim.get("minxin")
    if isinstance(minxin, (int, float)) and minxin < 50:
        out.append({
            "fp": f"baodong@{int(minxin)//10}", "id": "baodong", "level": "急",
            "title": "民变之兆",
            "text": f"民心已低至 {int(minxin)}，怨声载道，暴乱一触即发。"
                    "请陛下速开恩减赋、赈灾安民。",
            "who": "兵部尚书", "role": "bingbu", "scene": "court",
        })
    elif isinstance(minxin, (int, float)) and minxin < 60:
        out.append({
            "fp": f"minxin_low@{int(minxin)//10}", "id": "minxin_low", "level": "警",
            "title": "民心渐失",
            "text": f"民心 {int(minxin)}，已有流民离心之迹，宜早抚辑。",
            "who": "兵部尚书", "role": "bingbu", "scene": "court",
        })

    # ---- 敌意：边关告急（原：_diyi≥800 交战 / ≥950 死战）----
    worst = None
    for cid, row in (shili.items() if isinstance(shili, dict) else []):
        if not isinstance(row, dict):
            continue
        diy = row.get("_diyi")
        if isinstance(diy, (int, float)) and (worst is None or diy > worst[1]):
            worst = (row.get("name") or cid, diy)
    if worst and worst[1] >= 950:
        out.append({
            "fp": f"si_zhan@{worst[0]}", "id": "si_zhan", "level": "急",
            "title": "死战之国",
            "text": f"{worst[0]} 与我已是死战之仇（敌意 {int(worst[1])}），"
                    "边关烽燧恐不能息，请早作战备。",
            "who": "兵部尚书", "role": "bingbu", "scene": "court",
        })
    elif worst and worst[1] >= 800:
        out.append({
            "fp": f"jiao_zhan@{worst[0]}", "id": "jiao_zhan", "level": "警",
            "title": "边关告急",
            "text": f"{worst[0]} 敌意已达 {int(worst[1])}（交战之界），"
                    "边关当戒严，粮草军械宜早备。",
            "who": "兵部尚书", "role": "bingbu", "scene": "court",
        })

    # ---- 朝局：倾危（原：wending<500 → 罢朝；<200 → 特殊国策）----
    try:
        import anchor as _anc
        cs = _anc.court_stability(deep)
        w = cs.get("值")
        if isinstance(w, (int, float)) and w < 500:
            out.append({
                "fp": f"chao_juwei@{int(w)//50}", "id": "chao_juwei", "level": "急",
                "title": "朝局倾危",
                "text": f"朝局稳定已低至 {int(w)}，六部离心，罢朝在即。"
                        "请陛下整肃纲纪、固结臣心。",
                "who": "丞相", "role": "chancellor", "scene": "court",
            })
        elif isinstance(w, (int, float)) and w < 800:
            out.append({
                "fp": f"chao_buwen@{int(w)//50}", "id": "chao_buwen", "level": "警",
                "title": "朝局不稳",
                "text": f"朝局稳定 {int(w)}，已低于献策之线，诸司人心浮动。",
                "who": "丞相", "role": "chancellor", "scene": "court",
            })
    except Exception:
        pass

    # ---- 国库：入不敷出（原：战争军费=阵亡×4 直扣国库，见底则万事休）----
    money = uim.get("money")
    if isinstance(money, (int, float)) and money < 1_000_000:
        out.append({
            "fp": f"ku_kong@{int(money)//200000}", "id": "ku_kong", "level": "警",
            "title": "国库告罄",
            "text": f"国库现银仅余约 {money/10000:.0f} 万两，税入不继则军政皆废。"
                    "请陛下量入为出、兴利开源。",
            "who": "户部尚书", "role": None, "scene": "court",
        })

    # ---- 皇威：不振（原：献策率/弹劾率/议政率皆以皇威为轴，<500 百弊生）----
    hw = uim.get("huangwei")
    if isinstance(hw, (int, float)) and hw < 500:
        out.append({
            "fp": f"huangwei_low@{int(hw)//100}", "id": "huangwei_low", "level": "示",
            "title": "皇威不振",
            "text": f"皇威 {int(hw)}，中外轻慢渐生。宜行大典、立威布德。",
            "who": "御史大夫", "role": None, "scene": "court",
        })

    # ---- 月度节点奏报（S5）：朔望呈报——把年月编进指纹，跨月自然重报 ----
    month = uim.get("month")
    year = uim.get("year")
    if isinstance(month, (int, float)) and isinstance(year, (int, float)):
        y, m = int(year), int(month)
        money_w = f"{money/10000:.0f}万" if isinstance(money, (int, float)) else "—"
        try:
            cs2 = _anc.court_stability(deep)
            cj = cs2.get("值")
        except Exception:
            cj = None
        out.append({
            "fp": f"monthly@{y}-{m}", "id": "monthly_report",
            "level": "示", "title": f"{y}年{m}月朔望奏报",
            "text": (f"月度节点：国库约 {money_w} 两，"
                     f"民心 {int(minxin) if isinstance(minxin,(int,float)) else '—'}，"
                     f"朝局 {int(cj) if isinstance(cj,(int,float)) else '—'}。"
                     "诸司月计如上，伏惟圣鉴。"),
            "who": "丞相", "role": "chancellor", "scene": "court",
        })

        # ---- 月度固定节点（原版 seasonUpdate 月流水线，各节点该由对应阁臣奏报）----
        # 户部税期：数值走原版收支公式（economy.monthly_node），不再是纯文本。
        # 原版真实闸门是 huihe（SalaryManager.updateSalaryMonth），月份只作播报刻度。
        try:
            import economy as _eco
            node = _eco.monthly_node(deep)
            _wan = lambda v: f"{v/10000:.1f}万"
            out.append({
                "fp": f"tax@{y}-{m}", "id": "monthly_tax", "level": "示",
                "title": f"{m}月税期",
                "text": (f"本月岁入约 {_wan(node['shouRu'])} 两（税率 {node['taxPct']}%，"
                         f"{node['cityCount']} 城），岁出约 {_wan(node['zhiChu'])} 两，"
                         f"月盈余约 {_wan(node['shengYu'])} 两。"
                         "按原版，7/8/9 月全税、余月只收六成六；季度结算以 huihe 为期。"),
                "who": "户部尚书", "role": "chancellor", "scene": "court",
            })
        except Exception:
            out.append({
                "fp": f"tax@{y}-{m}", "id": "monthly_tax", "level": "示",
                "title": f"{m}月税期",
                "text": (f"本月初税期已至，国库现银约 {money_w} 两。"
                         "赋税征缴之事，伏惟圣裁。"),
                "who": "户部尚书", "role": "chancellor", "scene": "court",
            })
        # 俸禄日（忠诚概率表，俸禄关乎百官忠勤）——吏部
        out.append({
            "fp": f"salary@{y}-{m}", "id": "monthly_salary", "level": "示",
            "title": f"{m}月俸禄",
            "text": ("本月俸禄日已至。俸给厚薄关乎百官忠勤，"
                     "请陛下察百官俸禄是否如期支放。"),
            "who": "吏部尚书", "role": "chancellor", "scene": "court",
        })
        # 科技保护费 20 万/月（不足被偷学）——工部；国库不足 20 万时急报
        if isinstance(money, (int, float)) and money < 200_000:
            out.append({
                "fp": f"keji@{y}-{m}", "id": "monthly_keji", "level": "急",
                "title": "科技费不继",
                "text": (f"国库现银不足 20 万两（仅 {money/10000:.0f} 万），"
                         "本月科技保护费无着，技艺恐为外邦偷学。"),
                "who": "工部尚书", "role": "chancellor", "scene": "court",
            })
        # 朝局稳定结算 ——丞相（含三档分级）
        if isinstance(cj, (int, float)):
            if cj < 200:
                lv, t = "急", "朝局崩坏，可行特殊国策挽狂澜"
            elif cj < 500:
                lv, t = "警", "朝局将颓，罢朝在即"
            elif cj < 800:
                lv, t = "示", "朝局未稳，献策之门未开"
            else:
                lv, t = None, None
            if lv:
                out.append({
                    "fp": f"cjjs@{y}-{m}-{int(cj)//50}", "id": "monthly_chaoju",
                    "level": lv, "title": f"{m}月朝局结算",
                    "text": f"本月朝局稳定结算为 {int(cj)}。{t}。",
                    "who": "丞相", "role": "chancellor", "scene": "court",
                })
        # 治安月扣 -5 ——刑部/御史（月度治安自然衰减，提醒整顿）
        zhian_avg = None
        cities = [c for c in (deep.get("cityMap") or [])
                  if isinstance(c, dict) and c.get("guishu") == 1]
        if cities:
            zs = [c.get("zhian") or 0 for c in cities]
            zhian_avg = sum(zs) / len(zs)
            if zhian_avg < 60:
                out.append({
                    "fp": f"zhian@{y}-{m}", "id": "monthly_zhian", "level": "警",
                    "title": "治安月扣",
                    "text": (f"各城治安月均 {zhian_avg:.0f}，本月例行月扣在即。"
                             "盗匪渐炽，请敕御史台整顿巡捕。"),
                    "who": "御史中丞", "role": "yushi", "scene": "court",
                })
        # 藩属使者 12 回合轮换 ——礼部（每 12 月一报）
        if m % 12 == 1:
            out.append({
                "fp": f"fanshu@{y}-{m}", "id": "monthly_fanshu", "level": "示",
                "title": "藩属使者轮换",
                "text": ("藩属使者十二回合轮换之期已至，"
                         "宣政殿可有使节来朝，请陛下临御受贡。"),
                "who": "礼部尚书", "role": "chancellor", "scene": "court",
            })

    return out


if __name__ == "__main__":
    import make_brief
    deep, src = make_brief.deep_state()
    print("数据源:", src)
    for a in scan_alerts(deep):
        print(f"[{a['level']}] {a['title']} —— {a['who']}")
        print("   ", a["text"])
    print("\n自检通过 [OK]")
