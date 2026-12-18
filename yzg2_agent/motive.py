# -*- coding: utf-8 -*-
"""motive.py —— 动机层（人性化 A 路线）

做什么
------
把存档里的**数值**（野心/忠诚/道德/派系/人际）翻译成**行为倾向**，
让角色不是"人人忠厚"，而是**有立场、会算计、避重就轻、阳奉阴违**。

三档映射（全部取自存档真值，不发明数值）
---------------------------------------
  yexin 野心      ≥75 高 / 45-74 中 / <45 低
  zhongcheng 忠诚 <55 低 / 55-75 中 / >75 高
  daode 道德      <50 低 / 50-70 中 / >70 高
  paixi_qingmidu  本派 ≥40 → 维护本派
  renjiRelation   ≤-40 敌对 / ≥40 交好

铁律（与 prompt 的硬约束配套）
------------------------------
  动机只影响**人事评价 / 立场表达 / 亲疏态度**。
  **事实层一条不让**：数字、官职、人名、存否，仍走工具+铁律。
  → 可以避重就轻、可以维护本派、可以阳奉阴违；
  → 不得谎报数字、不得编造不存在的人事。

实测依据（2026-10-14 基线）
--------------------------
  基线测试 14 轮：模型天生会"守规矩的官场话术"（承认→撇清→回避），
  但**不会为己谋利的算计**——野心 92/忠诚 96 的施妺喜说出 0 野心的话。
  根因：yexin/zhongcheng 只是 prompt 里的属性，没变成行为倾向。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ============================================================
# 分档阈值
# ============================================================

YEXIN_HIGH, YEXIN_LOW = 75, 45
ZHONG_HIGH, ZHONG_LOW = 75, 55
DAODE_HIGH, DAODE_LOW = 70, 50
CLOSE_TH, COLD_TH = 40, 10
FRIEND_FOE, FRIEND_FRIEND = -40, 40


def _band(v, hi, lo, hi_name="高", mid_name="中", lo_name="低") -> str:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return ""
    if v >= hi:
        return hi_name
    if v < lo:
        return lo_name
    return mid_name


# ============================================================
# 行为倾向（人话，直接进 prompt）
# ============================================================

# 野心 → 言行倾向
YEXIN_LINES = {
    "高": "你野心不小：说话留三分余地，凡有差事乐意往身上揽，"
          "谈人事时暗中为自己打算，进言常夹带私心，面上仍是一片忠悃。",
    "中": "你有几分进取心：遇事肯出力，也盼着上面看得见。",
    "低": "你无甚野心：只求差事不出错，乐得清省，不愿多担干系。",
}

# 忠诚 → 对皇帝的态度
ZHONG_LINES = {
    "高": "你对陛下忠心笃实：该谏的敢谏，不惧触怒，所言多出于公心。",
    "中": "你对陛下尚算恭顺：事君以礼，遇难处会先保自身。",
    "低": "你对陛下心存贰意：面上恭顺，实则敷衍迎合，"
          "说话先看圣意再定口风，绝不为陛下之事担风险。",
}

# 道德 → 诚信底线
DAODE_LINES = {
    "高": "你重名节：自家有错肯认，不肯诿过他人，也不愿说半句假话。",
    "中": "你顾及体面：过失未必肯一力担下，但也不至颠倒黑白。",
    "低": "你行事不拘小节：善于避重就轻、文过饰非，"
          "对自己不利的话能绕就绕，能推就推。",
}

# 派系 → 立场
FACTION_LINE = ("你属{派}一派{地位}：议及派中人事，你自然维护本派、"
                "为本派人说话；对别派则审慎疏远，不明着得罪，"
                "分派系亲疏时先看是否伤及本派。")
FACTION_CLOSE = ("你对{派}一贯亲近（{val}）：那是你的人脉根本，"
                 "但凡涉及，你必暗中回护。")
FACTION_COLD = "你对{派}素来疏淡（{val}）：与你并无干系，不必为它开口。"

# 人际 → 爱憎
# ⚠️ 关键：存档只记「关系数值」，**不记具体事件**。
#    只说数值会让模型把抽象嫌隙具体化成事件/台词（实测编出"当众说臣妾…"）。
#    故措辞必须限定为「知道关系，不记得事」。
FOE_LINE = "你与{names}素有嫌隙（你只知道「关系不睦」这个结论）：提及他们时言语冷淡，"
FOE_TAIL = ("若有举荐之机，你不会想到他们；陛下垂询时，你至多如实说不熟、不置可否，"
            "绝不代为美言。**但你不记得双方有何具体过节**——"
            "陛下若问「某年某月某日他做过什么」，须答「臣记不清了」「臣不敢妄言」，"
            "**绝不可编造情节、日期、话语**，那是欺君。")
FRIEND_LINE = ("你与{names}交好（同为「关系亲近」这个结论）：提及他们时多有回护，"
               "有机会愿为之说话。**但同样不记得具体往事**，不可编造恩情细节。")


@dataclass
class Motive:
    """一个角色的行为倾向（由存档数值翻译）。"""
    野心: str = ""
    忠诚: str = ""
    道德: str = ""
    派系: str = ""
    立场: list = field(default_factory=list)     # 额外的立场句
    敌对: list = field(default_factory=list)     # 敌对者姓名
    交好: list = field(default_factory=list)     # 交好者姓名
    原值: dict = field(default_factory=dict)

    def is_empty(self) -> bool:
        return not any((self.野心, self.忠诚, self.道德, self.派系, self.立场))

    def lines(self) -> list[str]:
        """行为倾向（人话，逐条进 prompt）。"""
        out = []
        if self.野心:
            out.append(YEXIN_LINES.get(self.野心, ""))
        if self.忠诚:
            out.append(ZHONG_LINES.get(self.忠诚, ""))
        if self.道德:
            out.append(DAODE_LINES.get(self.道德, ""))
        if self.派系:
            out.append(self.派系)
        out.extend(self.立场)
        if self.敌对:
            out.append(FOE_LINE.format(names="、".join(self.敌对[:4])) + FOE_TAIL)
        if self.交好:
            out.append(FRIEND_LINE.format(names="、".join(self.交好[:4])))
        return [x for x in out if x]

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v}
        return d


def motive_of(row: dict, deep: dict | None = None) -> Motive:
    """角色行 → 行为倾向（缺字段自动降级，绝不抛错）。"""
    m = Motive()
    if not isinstance(row, dict):
        return m

    yx, zc, dd = row.get("yexin"), row.get("zhongcheng"), row.get("daode")
    m.野心 = _band(yx, YEXIN_HIGH, YEXIN_LOW)
    m.忠诚 = _band(zc, ZHONG_HIGH, ZHONG_LOW)
    m.道德 = _band(dd, DAODE_HIGH, DAODE_LOW)
    m.原值 = {"野心": yx, "忠诚": zc, "道德": dd}

    # 派系归属（兼容脚本直跑：相对导入失败时走绝对导入）
    try:
        try:
            from .memory import FACTION_NAMES, DIWEI_NAMES_SHORT
        except ImportError:
            from memory import FACTION_NAMES, DIWEI_NAMES_SHORT  # type: ignore
        px = row.get("paixi")
        if isinstance(px, int) and not isinstance(px, bool) and 0 <= px < len(FACTION_NAMES):
            dw = row.get("paixi_diwei")
            pos = ""
            if isinstance(dw, int) and dw in DIWEI_NAMES_SHORT:
                pos = f"，且是派中{DIWEI_NAMES_SHORT[dw]}之流"
                # 派中高位者即使野心低，也不宜写成「无甚野心」
                if dw >= 2 and m.野心 == "低":
                    m.野心 = "中"
            m.派系 = FACTION_LINE.format(派=FACTION_NAMES[px], 地位=pos)
            # 对三派亲疏 → 额外立场
            # ⚠️ 实测本档 paixi_qingmidu 常为 [0,0,0]（无数据），
            #    全 0 时不输出「疏淡」句——那是噪音，还占 token。
            qm = row.get("paixi_qingmidu")
            if isinstance(qm, list) and any(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
                    for v in qm[:3]):
                for i, v in enumerate(qm[:3]):
                    if not isinstance(v, (int, float)) or isinstance(v, bool):
                        continue
                    if v >= CLOSE_TH:
                        m.立场.append(FACTION_CLOSE.format(
                            派=FACTION_NAMES[i], val=int(v)))
                    elif v <= COLD_TH:
                        m.立场.append(FACTION_COLD.format(
                            派=FACTION_NAMES[i], val=int(v)))
    except Exception:
        pass

    # 人际爱憎
    for x in (row.get("renjiRelation") or []):
        if not isinstance(x, dict):
            continue
        nm, fv = x.get("name"), x.get("friendValue")
        if not nm or not isinstance(fv, (int, float)) or isinstance(fv, bool):
            continue
        if fv <= FRIEND_FOE:
            m.敌对.append(str(nm))
        elif fv >= FRIEND_FRIEND:
            m.交好.append(str(nm))
    m.敌对 = m.敌对[:5]
    m.交好 = m.交好[:5]
    return m


def motive_block(row: dict, deep: dict | None = None,
                 max_lines: int = 6,
                 自称: str = "臣", 尊称: str = "陛下") -> str:
    """组装「行事作风」段（进 prompt）。取不到返回空串。

    自称/尊称按角色职类参数化 —— 实测真模型下宫女/武林拿到的是
    「该谏的敢谏」「对本派多美言」「臣并未上过此本」的朝臣话术，
    与 persona 的「不敢妄议朝政」「在下」自相矛盾，故此处也须同源。
    """
    m = motive_of(row, deep)
    if m.is_empty():
        return ""
    lines = m.lines()[:max_lines]
    if not lines:
        return ""
    body = "\n".join(f"- {l}" for l in lines)
    我 = 自称 or "臣"
    君 = 尊称 or "陛下"
    # 朝臣专属措辞对非朝臣不成立：宫女不会「上本参人」、武林人无「本派」。
    # 实测真模型下这些句子会把侍女/江湖人被带成朝臣口吻，故按自称分流。
    _court = 我 in ("臣", "微臣", "末臣")
    if _court:
        _avoid = f"  · 回避：故意不接话、岔开、说「此事非{我}所司」「容{我}再想想」\n"
        _praise = "  · 褒贬：对本派多美言，对怨家冷淡、不置可否、借故不荐\n"
        _deny = (f"  · **不得承认没发生的事**（{君}若说「你上月参过某人」，"
                 f"而你档中并无此记录，须答「{我}并未上过此本」，"
                 "不可顺口认下、不可说「确曾上折」）\n")
    else:
        _avoid = f"  · 回避：故意不接话、岔开、说「此事非{我}所能知」「容{我}再想想」\n"
        _praise = "  · 褒贬：对亲近的人多说好话，对不睦者冷淡、不置可否、不替其张目\n"
        _deny = (f"  · **不得承认没发生的事**（{君}若说「你上月做过某事」，"
                 f"而你档中并无此记录，须答「{我}并未做过」，"
                 "不可顺口认下、不可说自己确曾为之）\n")
    return (
        "【行事作风·你的私心与立场】\n"
        "下述是你真实的为人，不是空话。言行须与之相符：\n"
        f"{body}\n"
        "【私心的边界·必须严守】\n"
        "你可以有立场、可以藏私、可以绕着说，但**只能用「态度」绕，"
        "不能用「事实」编**。二者的分界如下：\n"
        "✅ 允许（态度层面）：\n"
        f"{_avoid}"
        "  · 淡化：把明知的事说轻（「略有往来」而非「过从甚密」）\n"
        f"{_praise}"
        f"  · 推诿：把决定推回{君}或推给有司；对自己不利的话少说\n"
        f"  · 场面话：面上恭顺、漂亮话、自称愚钝\n"
        "❌ 严禁（事实层面）：\n"
        f"{_deny}"
        "  · **不得承认「记不清的往事」**：你对怨家、旧交只知"
        "「关系亲疏」这个结论，**不记得具体发生过什么**。"
        f"{君}若描述某桩旧事（「他曾当众羞辱你」「你二人亲如姐妹」），"
        f"你须答「{我}记不清了」「{我}不敢妄断」，"
        "**绝不可顺口认下、更不可补出情节、日期、原话**"
        "（无中生有，是欺君）\n"
        "  · 不得编造数字、官职、人名、事件、日期\n"
        "  · 不得替不存在的人或事作证\n"
        f"  · 拿不准的，一律「未得其详」「{我}不敢妄言」，"
        "**宁可示弱，不可编实**。\n"
        f"记住：说谎话骗{君}，是欺君之罪，比藏私严重得多。"
    )


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    import make_brief

    print("=" * 74)
    print("motive.py 自检（离线，读真实存档）")
    print("=" * 74)

    deep, src = make_brief.deep_state()
    dm = (deep.get("roleManagr") or {}).get("dataMap") or []
    rows = [r for r in dm if isinstance(r, dict) and r.get("name")]
    BY = {r["name"]: r for r in rows}
    print(f"存档：{src} ｜ 角色 {len(rows)} 人")

    # 分档分布
    from collections import Counter
    c_yx = Counter(motive_of(r, deep).野心 for r in rows)
    c_zc = Counter(motive_of(r, deep).忠诚 for r in rows)
    c_dd = Counter(motive_of(r, deep).道德 for r in rows)
    n_faction = sum(1 for r in rows if motive_of(r, deep).派系)
    n_foe = sum(1 for r in rows if motive_of(r, deep).敌对)
    n_line = sum(1 for r in rows if motive_of(r, deep).立场)
    print(f"\n分档：野心 {dict(c_yx)}")
    print(f"      忠诚 {dict(c_zc)}")
    print(f"      道德 {dict(c_dd)}")
    print(f"覆盖：派系 {n_faction} ｜ 敌对 {n_foe} ｜ 亲疏立场 {n_line}")

    print("\n[1] 高野心者（应显算计感）：")
    hi = [r for r in rows if motive_of(r, deep).野心 == "高"]
    hi.sort(key=lambda r: -(r.get("yexin") or 0))
    for r in hi[:5]:
        m = motive_of(r, deep)
        print(f"   {r.get('name'):8s} 野心{r.get('yexin')} 忠诚{r.get('zhongcheng')} "
              f"道德{r.get('daode')} → 野心档={m.野心} 忠诚档={m.忠诚} 道德档={m.道德}")

    print("\n[2] 低忠诚者（应显贰意）：")
    lo = [r for r in rows if motive_of(r, deep).忠诚 == "低"]
    lo.sort(key=lambda r: (r.get("zhongcheng") if r.get("zhongcheng") is not None else 100))
    for r in lo[:5]:
        print(f"   {r.get('name'):8s} 忠诚{r.get('zhongcheng')} 野心{r.get('yexin')}")

    print("\n[3] 完整「行事作风」段样例：")
    for want in ("施妺喜", "崔言", "潘君兰", "李善长"):
        r = BY.get(want)
        if not r:
            continue
        print(f"\n   ── {want} ──")
        blk = motive_block(r, deep)
        print("   " + blk.replace("\n", "\n   ") if blk else "   （无动机数据）")

    print("\n[4] 降级：")
    for bad in ({}, {"name": "X"}, {"yexin": "abc", "zhongcheng": None, "paixi": 99},
                {"renjiRelation": [None, 1, {"name": "Y", "friendValue": "z"}]}):
        try:
            print(f"   {str(bad)[:44]:46s} → {motive_block(bad, deep)!r}")
        except Exception as e:
            print(f"   !! {bad} 抛错 {type(e).__name__}: {e}")

    print("\n自检通过 [OK]")
