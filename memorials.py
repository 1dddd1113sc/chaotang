# -*- coding: utf-8 -*-
"""memorials.py —— 原版奏折域（重建版此前只有「御案 pending」一条通道，没有真正的奏折库）

存档落点（原文实证）
--------------------
`SaveDataType.ZOU_ZHE = 44`，记录存在：

    storageData.saveData["44"][uid] = {
        "1": zouZheId,     # 折子模板 id（查 cd_zouZhe__zouZhe）
        "2": content,      # 正文（已渲染的文本）
        "3": see,          # 是否已阅
        "4": pi,           # 是否朱批
        "5": btns,         # 按钮
        "6": name,         # 标题
        "uid": uid,
    }
    storageData.uidData["44"] = 自增号

活动档实测已有一条原版记录：
    {"1":10,"2":"启奏皇上：\\n本季度税收为：83万两。\\n国库当前银两：413万两。","3":0,"4":0,"uid":19}

模板表
------
`cd_zouZhe__zouZhe` 201 条：`{id, name, desc(部门), guanZhi(官职), content(带 {0}{1} 占位), level, isQianChao, isMorning, repeat, important, sort}`
`cd_zouZhe__fenlei` 34 条分类、`cd_zouZhe__inform` 9 条通报源（急奏/兵部/吏部/户部…）。

数值口径
--------
`MathUtils.zhengWan(v) = ceil(v / 1e4)` —— 「X万两」的换算，逐字对齐原文。
"""
import math
import os

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))

ZOU_ZHE_KEY = "44"          # SaveDataType.ZOU_ZHE
_TPL = None
_INF = None
_CAT = None

# 急奏（原版 `ZOU_ZHE_GUANZHI.JI_ZOU`）——走另一条筛选（isChoiceZouZhe）
GUANZHI_JI_ZOU = 200
GUANZHI_DONG_CHANG = 100

# ── ZouZheDataBase 的存档键（`getSaveData("N")`，逐条摘自 bundle）──────────
#   "1" zouZheId · "2" _content · "3" see · "4" _pi · "5" btns ·
#   "6" name · "7" img · "8" params · "9" qianchao
F_ID, F_CONTENT, F_SEE, F_PI = "1", "2", "3", "4"
F_BTNS, F_NAME, F_IMG, F_PARAMS, F_QIANCHAO = "5", "6", "7", "8", "9"

# 原版 `ZouZheInfo.btnCallBack` 的 `look` 语义：
#   `a.look || (this.zouzhe.pi = 1)` —— 没有 `look` 的按钮点下去就是**朱批已批**。
# 这里的约定（写进 btns 的 `look` 字段）：
#   look=1 → 「批阅/查看」类，点了**不**结案（折子仍留在库里）
#   缺省   → 「处置」类，点了即 `pi=1`，折子入已批
# 离线版没有 `func`（那是 UI 的闭包），改为把处置名落到 `act` 上，由 deal() 执行。


def categories():
    """`cd_zouZhe__fenlei`：分类 id → 名称（`getZouZheArray` 分组用）。"""
    global _CAT
    if _CAT is None:
        import json
        try:
            with open(os.path.join(ROOT, "tables", "cd_zouZhe__fenlei.json"),
                      encoding="utf-8") as f:
                t = json.load(f)
            _CAT = {int(k): v for k, v in t.items() if isinstance(v, dict)}
        except Exception:
            _CAT = {}
    return _CAT


def informs():
    """`cd_zouZhe__inform` → **按 `guanZhi` 值索引**的官署名表。

    ⚠ 表键是 0..8，而 `guanZhi` 是 200/12/6/10/… —— 必须按 `guanZhi` 建索引，
      按表键建会得到「官署10」这种错名（实测踩过）。
    """
    global _INF
    if _INF is None:
        import json
        try:
            with open(os.path.join(ROOT, "tables", "cd_zouZhe__inform.json"),
                      encoding="utf-8") as f:
                t = json.load(f)
            rows = [v for v in t.values() if isinstance(v, dict)]
            _INF = {int(r["guanZhi"]): r for r in rows if "guanZhi" in r}
        except Exception:
            _INF = {}
    return _INF


def office_name(guanzhi):
    spec = informs().get(int(guanzhi)) if isinstance(guanzhi, (int, float)) else None
    return (spec or {}).get("name") or f"官署{guanzhi}"


def templates():
    """折子模板表（id -> 记录）。"""
    global _TPL
    if _TPL is None:
        import json
        try:
            with open(os.path.join(ROOT, "tables", "cd_zouZhe__zouZhe.json"),
                      encoding="utf-8") as f:
                t = json.load(f)
            _TPL = {int(k): v for k, v in t.items() if isinstance(v, dict)}
        except Exception:
            _TPL = {}
    return _TPL


def template(zid):
    return templates().get(int(zid)) or {}


def zheng_wan(v):
    """原版 `MathUtils.zhengWan = ceil(v/1e4)`。"""
    try:
        return math.ceil(float(v) / 1e4)
    except Exception:
        return 0


def render(zid, *args):
    """渲染正文：把模板里的 {0} {1} … 替换成 args（原版 `cr.formatString` 的等价）。"""
    tpl = template(zid)
    content = tpl.get("content") or ""
    for i, a in enumerate(args):
        content = content.replace("{%d}" % i, str(a))
    # 未提供的占位保留原样（原版对 objValue: 之类另有通道，离线档不适用）
    return content


def _bag(deep):
    sd = deep.setdefault("storageData", {})
    save = sd.setdefault("saveData", {})
    bag = save.get(ZOU_ZHE_KEY)
    if not isinstance(bag, dict):
        bag = {}
        save[ZOU_ZHE_KEY] = bag
    return bag


def emit(deep, zid, *args, name=None, content=None, see=0, pi=0, btns=None,
         params=None, force=False):
    """新增一份折子（原版 `ZouZheManager.addZouZhe(zouZheId, args)`）。

    闸门（逐字对齐原版）：
        `!n || (1 == n.repeat && this.findZouZhe(e)) ? void 0 : ...`
      —— `repeat == 1` 表示**不可重复**：库里已有同 `zouZheId` 的折子就不再发
      （全表只有 77 号「同阵营事件」是 repeat=1）。
      `force=True` 可越过（仅调试用）。
    另按原版 `cdr9.addZouZhe` 补两条：
      · `t.see = 0; t.pi = 0`（入库即未阅未批，入参只是初值）；
      · `t.zz_table.isHuihe || (t.qianchao = 1)` —— **非本回合折子自动进朝堂**。
    返回新记录 dict，或被闸门拦下时返回 None。
    """
    zid = int(zid)
    tpl = template(zid)
    if not force and tpl.get("repeat") == 1 and find(deep, zid) is not None:
        return None
    bag = _bag(deep)
    sd = deep.setdefault("storageData", {})
    uids = sd.setdefault("uidData", {})
    uid = int(uids.get(ZOU_ZHE_KEY) or 0) + 1
    while str(uid) in bag:          # 防撞号
        uid += 1
    uids[ZOU_ZHE_KEY] = uid
    rec = {
        F_ID: zid,
        F_CONTENT: content if content is not None else render(zid, *args),
        F_SEE: see,
        F_PI: pi,
        "uid": uid,
    }
    if btns is not None:
        rec[F_BTNS] = btns
    if params is not None:
        rec[F_PARAMS] = params
    nm = name if name is not None else tpl.get("name")
    if nm:
        rec[F_NAME] = nm
    # 原版：非本回合折子自动挂上「朝堂」旗
    if not tpl.get("isHuihe"):
        rec[F_QIANCHAO] = 1
    bag[str(uid)] = rec
    return rec


def new_record(deep, zid, *args, btns=None, params=None, name=None, content=None):
    """同 `emit`，但**永远不套闸门**——原版 `cdr1.cdr9.addZouZhe` 是底层写入口，
    闸门只在 `ZouZheManager.addZouZhe` 那一层。月结自动发的定性折子（收入报告等）
    走的就是底层入口，所以取 uid / 置 qianchao 的行为与 `emit` 完全一致。"""
    return emit(deep, zid, *args, name=name, content=content, btns=btns,
                params=params, force=True)


def find(deep, zid):
    """库里是否已有该模板 id 的折子（原版 `findZouZhe`）。"""
    bag = _bag_raw(deep)
    for v in bag.values():
        if isinstance(v, dict) and v.get(F_ID) == int(zid):
            return v
    return None


# ── 朱批流（原版 `ZouZheInfo.setBtns` / `btnCallBack` / `getZhouZheDataById`）─────
#
# 原版 `getZhouZheDataById` 按 `ZouZheType` 分发，每个 handler 在 `e.pi` 为真时
# **只回正文**（不再给按钮），为假时给一组 `{name, func}`。
# 离线版没有 UI 闭包，故把 `func` 换成 `act`（动作名）+ `look`（是否结案）。
# 下面的表逐条抄自对应的 ShowData 函数。

def _btn(name, act, look=None):
    b = {"name": name, "act": act}
    if look is not None:
        b["look"] = look
    return b


# ZouZheType（bundle 枚举）：1=ZAI_NAN 2=AN_MIN 3=KAO_SHANG 4=ZAO_YU
#                          5=WAI_FENG 6=JIN_GONG 7=PAI_QIAN 10=TANG_WU 11=SHOUGOU_ZHANMA
def buttons_for(deep, rec):
    """等价于 `getZhouZheDataById(rec)`：返回 {btns, name, img, params, note}。

    已批（`pi` 真）的折子只回正文，`btns` 置空——原版就是这么做的。
    """
    zid = rec.get(F_ID)
    tpl = template(zid)
    typ = tpl.get("type")
    params = rec.get(F_PARAMS)
    out = {"btns": [], "name": rec.get(F_NAME) or tpl.get("name") or "",
           "img": rec.get(F_IMG) or tpl.get("img") or "", "params": params, "note": ""}
    if rec.get(F_PI):
        out["note"] = "已批，按钮隐去"
        return out
    if typ == 2:        # AN_MIN 安民
        if not params:
            out.update(btns=[], note="此奏折已失效")
            return out
        out["btns"] = [_btn("拨款安民", "anmin_bo_kuan"),
                       _btn("知道了", "zhi_dao_le", look=1)]
    elif typ == 3:      # KAO_SHANG 犒赏
        if not params:
            out.update(note="此奏折已失效")
            return out
        out["btns"] = [_btn("允诺犒赏", "kaoshang_nuozuo"),
                       _btn("加倍犒赏", "kaoshang_jiabei"),
                       _btn("知道了", "zhi_dao_le", look=1)]
    elif typ == 1:      # ZAI_NAN 灾难
        if not params:
            out.update(note="此奏折已失效")
            return out
        out["btns"] = [_btn("资金协助", "zainan_zi_jin"),
                       _btn("丞相处理", "zainan_chen_xiang"),
                       _btn("知道了", "zhi_dao_le", look=1)]
    elif typ == 4:      # ZAO_YU 皇子外封
        out["btns"] = [_btn("准外封", "zaoyu_zhun"),
                       _btn("不准", "zaoyu_bu_zhun", look=1)]
    elif typ in (5, 6, 7, 10, 11):
        # 外封/进贡/派遣/堂务/收购战马：选择项来自 cd_waifengEvent 等子表，
        # 离线档里没有对应 params 时只给「知道了」
        out["btns"] = [_btn("知道了", "zhi_dao_le", look=1)]
    else:
        out["note"] = "无专属处置（ZouZheType=%s）" % typ
    return out


def stamp(deep, uid, act=None):
    """朱批：把一个折子置为已批（原版 `pi` 的 setter）。

    原版 setter 除改值外还触发两张卡（card_2030 / card_2001，NODE_15）——
    离线档无卡牌层，此处只落 `pi`，并在返回值里如实标明。
    """
    bag = _bag_raw(deep)
    rec = bag.get(str(uid))
    if not isinstance(rec, dict):
        return {"ok": False, "error": "折子不存在"}
    before = bool(rec.get(F_PI))
    rec[F_PI] = 1
    if act:
        rec.setdefault(F_PARAMS, {})
    rec[F_BTNS] = []                # 原版 `t.btns = []`
    return {"ok": True, "uid": rec.get("uid") or uid, "id": rec.get(F_ID),
            "前": before, "后": True, "act": act,
            "卡牌层": "已省略（card_2030/card_2001，离线档无卡牌）"}


def read(deep, uid):
    """阅（原版 `see`）。"""
    bag = _bag_raw(deep)
    rec = bag.get(str(uid))
    if not isinstance(rec, dict):
        return {"ok": False, "error": "折子不存在"}
    before = bool(rec.get(F_SEE))
    rec[F_SEE] = 1
    return {"ok": True, "uid": uid, "前": before, "后": True}


def deal(deep, uid, act=None):
    """点按钮：`look` 类只置 see；其余置 pi（原版 `btnCallBack` 语义）。"""
    bag = _bag_raw(deep)
    rec = bag.get(str(uid))
    if not isinstance(rec, dict):
        return {"ok": False, "error": "折子不存在"}
    btns = buttons_for(deep, rec)["btns"]
    if not act:
        act = next((b["act"] for b in btns if not b.get("look")), "zhi_dao_le")
    hit = next((b for b in btns if b["act"] == act), None)
    if hit is None:
        return {"ok": False, "error": f"该折无此处置：{act}", "可选": [b["act"] for b in btns]}
    if hit.get("look"):
        r = read(deep, uid)
        r["处置"] = hit["name"]
        r["结案"] = False
        return r
    r = stamp(deep, uid, act)
    r["处置"] = hit["name"]
    r["结案"] = True
    return r


def listing(deep, keep=60):
    """读回折子（按 uid 倒序，最新在前），带模板信息与**闸门**判定。"""
    bag = _bag_raw(deep)
    uim = deep.get("UserInfoManager") or {}
    zouzhe_open = bool(uim.get("zouzheOpen"))
    rows = []
    for k, v in bag.items():
        if not isinstance(v, dict):
            continue
        zid = v.get(F_ID)
        # 原版 `getZouZheArray` 的硬排除：17 / 30 号折子不进列表
        if zid in (17, 30):
            continue
        tpl = template(zid)
        gz = tpl.get("guanZhi")
        rows.append({
            "uid": v.get("uid") or (int(k) if str(k).isdigit() else None),
            "id": zid,
            "name": v.get(F_NAME) or tpl.get("name") or "",
            "desc": tpl.get("desc") or "",
            "官署": office_name(gz) if gz is not None else "",
            "guanZhi": gz,
            "level": tpl.get("level"),
            "sort": tpl.get("sort"),
            "type": tpl.get("type"),
            "img": v.get(F_IMG) or tpl.get("img") or "",
            # ── 闸门（逐字对齐原版）──
            # ① `qianchao` 是**记录**上的字段 "9"（不是模板字段）
            "朝堂": bool(v.get(F_QIANCHAO)),
            # ② `mornigZouZhe` = `isMorning`（模板字段），本表 201 条全 0
            "早朝": bool(tpl.get("isMorning")),
            "本回合": bool(tpl.get("isHuihe")),
            "不可重复": tpl.get("repeat") == 1,
            "任务": bool(tpl.get("missionid")),
            "content": v.get(F_CONTENT) or "",
            "已阅": bool(v.get(F_SEE)),
            "已批": bool(v.get(F_PI)),
            "has_params": F_PARAMS in v,
            "btns": v.get(F_BTNS) or [],
            # ③ 整库闸门：`userInfo.zouzheOpen` 为假时原版**不做分类合并**，直接原样列出
            "闸门": "全量" if zouzhe_open else "未开(仅原样列出)",
        })
    rows.sort(key=lambda r: -(r["uid"] or 0))
    return rows[:keep]


def _bag_raw(deep):
    return ((deep.get("storageData") or {}).get("saveData") or {}).get(ZOU_ZHE_KEY) or {}


def palace(deep):
    """朝堂折子（原版 `qianChaoZouZhe` = 记录上 `qianchao` 为真者）。

    ⚠ 这里**不是**模板上的 `isQianChao`：模板 201 条 `isQianChao` 全为 0，
    原版也从没读过它；真正的闸门是记录字段 `"9" qianchao`，由
    `addZouZhe` 在 `zz_table.isHuihe` 为假时置 1。
    """
    return [r for r in listing(deep, keep=999) if r["朝堂"]]


def gate_report(deep):
    """奏折库各闸门的实测计数——用来**证明**闸门不是被写死的。"""
    rows = listing(deep, keep=999)
    uim = deep.get("UserInfoManager") or {}
    return {
        "zouzheOpen": bool(uim.get("zouzheOpen")),
        "总数": len(rows),
        "朝堂(qianchao)": sum(1 for r in rows if r["朝堂"]),
        "早朝(isMorning)": sum(1 for r in rows if r["早朝"]),
        "本回合(isHuihe)": sum(1 for r in rows if r["本回合"]),
        "正常朝会(isHuihe=1)": sum(1 for r in rows if r["本回合"] and r["guanZhi"] != GUANZHI_JI_ZOU),
        "有按钮(btns)": sum(1 for r in rows if r["btns"]),
        "待批": sum(1 for r in rows if not r["已批"]),
        "已批": sum(1 for r in rows if r["已批"]),
        "说明": "isQianChao/isMorning 在模板表里 201 条全 0；朝堂闸门读记录字段 qianchao",
    }



def by_office(deep):
    """按官署分组（原版 `getZouZhe(office)` 的口径）：

        `isHuihe === 1 && guanZhi === office && content` —— 只收「本回合 + 该官署 + 有正文」；
        急奏（200）另走一路，不受 `isHuihe` 限制。
    """
    rows = listing(deep, keep=999)
    groups = {}
    ji = []
    for r in rows:
        if not r["content"]:
            continue
        if r["guanZhi"] == GUANZHI_JI_ZOU:
            ji.append(r)
            continue
        if not r["本回合"]:
            continue
        groups.setdefault(r["官署"], []).append(r)
    out = []
    if ji:
        out.append({"官署": "急奏", "急奏": True, "折子": ji})
    for g in sorted(groups):
        out.append({"官署": g, "急奏": False, "折子": groups[g]})
    return out


def morning(deep):
    """早朝折子（原版 `mornigZouZhe` = `isMorning` 为真者）。"""
    return [r for r in listing(deep, keep=999) if r["早朝"]]


# ── 由月度结算触发的折子（id 取自 cd_zouZhe__zouZhe）────────────────────────
MEM_TAX = 10            # 收入报告（户部）—— 季度税收入账时发
MEM_CHUFA = 91          # 处罚 —— 弹劾处刑时发
MEM_TAOFA = 147         # 讨伐（无阵亡）
MEM_TAOFA_DIE = 148     # 讨伐（有阵亡）
MEM_JINGONG = 135       # 傀儡国进贡
MEM_BIRTH_GIFT = 137    # 傀儡国生辰送礼


def tax_memorial(deep, amount, money_now):
    """原版收入报告的正文格式（照抄活动档里那条真记录）。"""
    body = (f"启奏皇上：\n本季度税收为：{zheng_wan(amount)}万两。\n"
            f"国库当前银两：{zheng_wan(money_now)}万两。")
    return emit(deep, MEM_TAX, name="收入报告", content=body)


def chufa_memorial(deep, target_name, crime, verdict, extra=""):
    """弹劾处刑折（模板 {0}=人 {1}=罪名 {2}=处置 {3}=附加）。"""
    return emit(deep, MEM_CHUFA, target_name, crime, verdict, extra)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ROOT)
    import copy
    import make_brief
    deep, src = make_brief.deep_state()
    print("数据源:", src)
    print("模板数:", len(templates()))
    print("\n现有折子:")
    for r in listing(deep):
        print(f"   uid={r['uid']} [{r['id']}] {r['name']} · {r['desc']} | 已阅={r['已阅']} 已批={r['已批']}")
        print(f"      {r['content'][:80]!r}")
    print("\n试发一折（副本）:")
    d2 = copy.deepcopy(deep)
    rec = tax_memorial(d2, 830000, 4128097)
    print("  新记录:", {k: (str(v)[:60]) for k, v in rec.items()})
    print("  uidData[44] =", d2["storageData"]["uidData"]["44"])
