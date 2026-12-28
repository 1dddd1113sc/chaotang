# -*- coding: utf-8 -*-
"""newgame.py —— 新建存档（开国建号）

原版建的链路（逆向 main.min.js 实证）
------------------------------------
建号是一串 stepId 串起来的 UI 流程，定义在 ``tables/cd_juqing__process.json``::

    ModeUI(模式) → RoleSetectUI(选立绘) → EraSettingUI(国号/年号/姓氏/字辈)
      → GameDifficultyUI(★难度) → ExpandUI(扩展) → FeiZiDefineUI(妃子)
      → SettingConfirm → MainUI(进入游戏)

其中难度的关键逻辑（``UILayer.GameDifficultyUI``，main.min.js @12820113）::

    onViewShow: 档位列表 [0,1,2,3,4]；剧本为 free/housong 时再追加 5
                未激活账号只开 1、2 档；已激活全开
    listsOnItemTap: userInfo.nandu = 选中档
    nextBtnOnTap:   userInfo.tujueGongTime = getTuJueGongTime(nandu)

    getTuJueGongTime(nandu) = atktime[0] + random(atktime[1] + 1)

六档数值全在 ``tables/cd_juqing__difficulty.json``（本模块逐字搬运，不臆造）。

本模块职责
----------
1. 校验建号参数（难度档位、年号/国号/姓氏字数、属性点等），给出**原版口径的错误提示**
2. 以现成存档为**模板**克隆一份，把 UserInfoManager 与 title_100 换成新档的设置，
   并把难度相关的派生量（tujueGongTime、国库额外银两、初始属性加成）按表落定
3. 落盘走 save_store（原子写 + 快照 + rev 乐观锁），不绕过存档层

设计取舍
--------
- **不重造存档**：存档内部有 46 个数据块、709 个 UserInfo 字段，
  凭空造一份必错；克隆模板再改开局项是唯一可靠做法。
- **只改开局项**：难度/年号/国号/姓氏/字辈/立绘/性别/初始属性，
  其余（地图、城池、名臣、妃嫔）保留模板，与原版"同剧本同地图"一致。
"""
from __future__ import annotations

import json
import os
import random
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or _HERE
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import save_store  # noqa: E402


class NewGameError(Exception):
    """建号参数不合原版口径。"""


# ── 难度表：逐字搬运 tables/cd_juqing__difficulty.json ──────────────────
# 字段含义（据原版 desc 与代码用法）：
#   content        档位名（新手学童/进阶秀才/中级进士/高级状元/噩梦难度/地狱自虐）
#   attr           [模式, 值] —— 1=初始臣子与普通臣子属性加值；2=另一模式
#   money          国库额外银两（叠加在模板初始国库上）
#   atkrate        敌方进攻意愿加成（%）
#   bingzhongadd   敌方兵种属性倍率
#   junduinum      敌方部队数量倍率
#   junduimaxnum   敌方部队上限加成
#   atktime        [起, 浮动] 突厥进攻回合 = atktime[0] + random(atktime[1]+1)
#   ispanluan      外派部队是否可能叛乱
#   mingchenrate   招募名臣概率加成（%）
#   jiandie_rate   我方密探任务成功率加成（%）
#   jiandie_num    我方密探数量加成
#   di_jiandie_rate 敌方密探成功率加成（%）
#   di_jiandie_num  敌方密探数量加成
#   N              建筑/科技等的基础折扣或目标值（原版用于难度微调）
#   wyorbc         他国进攻我方意愿（%）
#   zaihairate     灾害概率加成
#   kezhieffect    克制效果加成
#   panjunadd      叛军加成
DIFFICULTY = {
    0: {"content": "新手学童", "attr": [1, 10], "money": 1200000, "atkrate": 0,
        "bingzhongadd": 0.8, "junduinum": 1, "junduimaxnum": 0.3, "atktime": [96, 12],
        "ispanluan": 0, "mingchenrate": 2, "jiandie_rate": 10, "jiandie_num": 5,
        "di_jiandie_rate": -200, "di_jiandie_num": -5, "N": 30, "wyorbc": -5,
        "zaihairate": 0, "kezhieffect": 0, "panjunadd": 0},
    1: {"content": "进阶秀才", "attr": [1, 5], "money": 1200000, "atkrate": 3,
        "bingzhongadd": 1.2, "junduinum": 1.4, "junduimaxnum": 0.4, "atktime": [84, 12],
        "ispanluan": 0, "mingchenrate": 1, "jiandie_rate": 8, "jiandie_num": 4,
        "di_jiandie_rate": -40, "di_jiandie_num": -4, "N": 25, "wyorbc": 0,
        "zaihairate": 0, "kezhieffect": 0, "panjunadd": 0},
    2: {"content": "中级进士", "attr": [1, 0], "money": 1200000, "atkrate": 6,
        "bingzhongadd": 1.5, "junduinum": 1.7, "junduimaxnum": 0.5, "atktime": [72, 12],
        "ispanluan": 0, "mingchenrate": 0, "jiandie_rate": 5, "jiandie_num": 3,
        "di_jiandie_rate": -20, "di_jiandie_num": -3, "N": 20, "wyorbc": 15,
        "zaihairate": 0, "kezhieffect": 0, "panjunadd": 0},
    3: {"content": "高级状元", "attr": [1, -5], "money": 1500000, "atkrate": 9,
        "bingzhongadd": 1.8, "junduinum": 2, "junduimaxnum": 0.6, "atktime": [60, 12],
        "ispanluan": 0, "mingchenrate": 0, "jiandie_rate": 3, "jiandie_num": 2,
        "di_jiandie_rate": -10, "di_jiandie_num": -2, "N": 15, "wyorbc": 35,
        "zaihairate": 0, "kezhieffect": 0, "panjunadd": 0.2},
    4: {"content": "噩梦难度", "attr": [1, -10], "money": 1800000, "atkrate": 12,
        "bingzhongadd": 2.2, "junduinum": 2.4, "junduimaxnum": 0.8, "atktime": [48, 12],
        "ispanluan": 1, "mingchenrate": -1, "jiandie_rate": 0, "jiandie_num": -1,
        "di_jiandie_rate": 0, "di_jiandie_num": 1, "N": 10, "wyorbc": 55,
        "zaihairate": 5, "kezhieffect": 10, "panjunadd": 0.4},
    5: {"content": "地狱自虐", "attr": [2, -10], "money": 2500000, "atkrate": 15,
        "bingzhongadd": 2.5, "junduinum": 2.8, "junduimaxnum": 1, "atktime": [36, 4],
        "ispanluan": 1, "mingchenrate": -2, "jiandie_rate": 0, "jiandie_num": -2,
        "di_jiandie_rate": 0, "di_jiandie_num": 2, "N": 5, "wyorbc": 85,
        "zaihairate": 5, "kezhieffect": 15, "panjunadd": 0.6},
}

# 原版默认开放档位（未激活账号只开 1、2 —— main.min.js @12820113）
DEFAULT_UNLOCKED = (1, 2)

# ── 模式表：逐字搬 tables/cd_juqing__mode.json（9 档）────────────────────
# defaultConfig 是「奖励指令流」，由 cdr6.dealRewards 按 type 分派：
#   type 1  → [1, key, val, is_abs, key2, val2, is_abs2, ...]  写 userInfo
#             is_abs=1 表示绝对值(setUserInfo), 否则增量
#   type 13 → [13, triggerId, val, accumulate?]                写开关/计数器
# 例：[1,'nandu',0,1,...] = 把 nandu 设为绝对值 0（锁死难度）
MODES = {
    0: {"modelName": "自由模式", "internal": "free", "sort": 0, "modeLocked": 0,
        "jiejuName": "自由", "tm": 0, "di_jiandie_num": 0,
        "content": "自由玩法，随便怎么玩都可以，没有结局目标。",
        "defaultConfig": [[13, 801, 0, 0]],
        "story": "free"},
    1: {"modelName": "菜鸟模式", "internal": "cainiao", "sort": 7, "modeLocked": 1,
        "jiejuName": "菜鸟", "tm": 0, "di_jiandie_num": 0,
        "content": "只有一半的地图据点开放，容易战争的模式。",
        "defaultConfig": [
            [250, "fight_skin", 0],
            [1, "nandu", 0, 1, "tuJueAtkTime", 1, 1, "isSLChengFaModel", 0, 1,
             "kuozhan_sucai", 0, 1, "defaultBeauty", 1, 1, "define_feizi", 0, 1,
             "cunDangHuiHe", 1, 1],
            [13, 801, 0, 0]],
        "story": "cainiao"},
    2: {"modelName": "禁苑模式", "internal": "hougong", "sort": 6, "modeLocked": 1,
        "jiejuName": "后宫", "tm": 0, "di_jiandie_num": -5,
        "content": "没有敌国势力，可以安心和美人平等约会、浪漫谈心的模式。",
        "defaultConfig": [], "story": "hougong"},
    3: {"modelName": "后宋模式", "internal": "housong", "sort": 8, "modeLocked": 1,
        "jiejuName": "后宋", "tm": 0, "di_jiandie_num": 0,
        "content": "敌国更厉害的版本，适合喜欢玩战争的玩家。",
        "defaultConfig": [], "story": "housong"},
    4: {"modelName": "历史模式", "internal": "free", "sort": 3, "modeLocked": 1,
        "jiejuName": "历史", "tm": 0, "di_jiandie_num": 0,
        "content": "按照不同皇帝生成不一样的地图、皇后和剧情等，喜欢历史代入感的玩家首选。",
        "defaultConfig": [[1, "guideTaskFlag", 27, 1], [13, 801, 0, 0]],
        "story": "lishi"},
    5: {"modelName": "自定义模式", "internal": "free", "sort": 1, "modeLocked": 1,
        "jiejuName": "自定义", "tm": 1, "di_jiandie_num": 0,
        "content": "可以根据本纪解锁天命，天命可用于自定义技能，根据训卡来自定义名臣和美人，"
                   "根据帝卡自定义游戏地图。",
        "defaultConfig": [[13, 801, 0, 0]], "story": "zidingyi"},
    6: {"modelName": "挑战模式", "internal": "free", "sort": 4, "modeLocked": 0,
        "jiejuName": "挑战", "tm": 1, "di_jiandie_num": 0,
        "content": "限定剧本，每个剧本有不同的设定和通关条件。",
        "defaultConfig": [[13, 801, 0, 0]], "story": None},
    7: {"modelName": "剧情模式", "internal": "free", "sort": 5, "modeLocked": 0,
        "jiejuName": "", "tm": 0, "di_jiandie_num": 0,
        "content": "体验不同剧本，每个剧本有不同的设定和剧情。",
        "defaultConfig": [], "story": None},
    8: {"modelName": "专家模式", "internal": "free", "sort": 2, "modeLocked": 1,
        "jiejuName": "", "tm": 1, "di_jiandie_num": 0,
        "content": "（预先体验版）可以体验更复杂、更富有策略的游戏内容。",
        "defaultConfig": [], "story": None},
}

# 已实现的模式（其余为表内有、本版暂不支持，前端置灰并给出原因）
SUPPORTED_MODES = (0, 1, 2, 3, 4)   # 4 = 历史模式（选帝卡）


def mode_of(mode_id):
    """取模式配置，不在表内报错。"""
    try:
        m = int(mode_id)
    except (TypeError, ValueError):
        raise NewGameError("模式必须是整数 id")
    if m not in MODES:
        raise NewGameError(f"模式 {m} 不存在（原版共 0-8 九档）")
    return MODES[m]


def list_modes():
    """给前端列模式卡。"""
    out = []
    for i in sorted(MODES, key=lambda x: MODES[x]["sort"]):
        m = MODES[i]
        out.append({
            "id": i,
            "name": m["modelName"],
            "sort": m["sort"],
            "content": m["content"],
            "jiejuName": m["jiejuName"],
            "supported": i in SUPPORTED_MODES,
            "locked": bool(m["modeLocked"]) and i not in SUPPORTED_MODES,
            "story": m["story"],
        })
    return out


def _apply_mode_config(uim, mode_id):
    """执行 defaultConfig 指令流（复刻 cdr6.dealRewards 的 type1/type13）。

    返回 (applied_keys, skipped)：applied_keys 是实际写进 userInfo 的键，
    skipped 是不认识的指令（如实上报，不静默吞掉）。
    """
    m = mode_of(mode_id)
    applied, skipped = {}, []
    for row in (m.get("defaultConfig") or []):
        if not isinstance(row, list) or not row:
            continue
        t = row[0]
        if t == 1:
            # [1, key, val, is_abs, ...]
            for a in range(1, len(row), 3):
                if a + 1 >= len(row):
                    break
                key, val = row[a], row[a + 1]
                is_abs = (a + 2 < len(row)) and (row[a + 2] == 1)
                if is_abs:
                    uim[key] = val
                    applied[key] = val
                else:
                    cur = uim.get(key)
                    if isinstance(cur, (int, float)) and isinstance(val, (int, float)):
                        uim[key] = cur + val
                        applied[key] = uim[key]
                    else:
                        uim[key] = val
                        applied[key] = val
        elif t == 13:
            # [13, triggerId, val, accumulate?] —— 开关/计数，落 EventLockMap 同名键
            if len(row) >= 3:
                applied[f"_trigger_{row[1]}"] = row[2]
        else:
            skipped.append(row)
    return applied, skipped


def difficulty_of(nandu):
    """取难度档（不在表内则报错，不静默兜底）。"""
    try:
        n = int(nandu)
    except (TypeError, ValueError):
        raise NewGameError("难度必须是整数档位 0-5")
    if n not in DIFFICULTY:
        raise NewGameError(f"难度档位 {n} 不存在（原版只有 0-5 六档）")
    return DIFFICULTY[n]


def tujue_gong_time(nandu):
    """突厥进攻回合 = atktime[0] + random(atktime[1] + 1)（逐字对齐原版）。"""
    spec = difficulty_of(nandu)
    lo, span = spec["atktime"]
    return lo + random.randint(0, span)


def list_difficulties(unlocked=None):
    """给前端列难度卡：名称 + 关键数值 + 原版 desc 摘要。"""
    unlocked = set(unlocked if unlocked is not None else DEFAULT_UNLOCKED)
    out = []
    for i in sorted(DIFFICULTY):
        s = DIFFICULTY[i]
        out.append({
            "id": i,
            "name": s["content"],
            "unlocked": i in unlocked,
            "money": s["money"],
            "atkrate": s["atkrate"],
            "bingzhongadd": s["bingzhongadd"],
            "junduinum": s["junduinum"],
            "atktime": s["atktime"],
            "ispanluan": s["ispanluan"],
            "mingchenrate": s["mingchenrate"],
            "jiandie_rate": s["jiandie_rate"],
            "wyorbc": s["wyorbc"],
            # 一句白话，供卡片副标题
            "brief": _brief(s),
        })
    return out


def _brief(s):
    bits = []
    if s["bingzhongadd"] != 1:
        bits.append(f"敌方部队属性×{s['bingzhongadd']}")
    if s["atkrate"]:
        bits.append(f"他国进攻意愿+{s['atkrate']}%")
    bits.append(f"突厥第{s['atktime'][0]}年起犯")
    if s["ispanluan"]:
        bits.append("外派部队可能叛乱")
    if s["attr"][1]:
        bits.append(f"初始臣子属性{s['attr'][1]:+d}")
    return " · ".join(bits)


# ── 建号参数校验 ────────────────────────────────────────────────────────
# 年号/国号各 2 字，姓氏 1 字，字辈 1 字（tables/cd_juqing__era.json 的 inputNum）
FIELD_RULES = {
    "guohao": ("国号", 2),
    "_nianhao": ("年号", 2),
    "xing": ("姓氏", 1),
    "zibei": ("皇子字辈", 1),
}


def validate_setup(setup):
    """校验建号设置，返回清洗后的 dict。错误信息按原版口径。"""
    if not isinstance(setup, dict):
        raise NewGameError("建号设置必须是对象")

    nandu = setup.get("nandu")
    if nandu is None:
        raise NewGameError("未选择难度")
    difficulty_of(nandu)

    out = {"nandu": int(nandu)}

    # 模式（原版 ModeUI）：缺省自由模式
    mode_id = setup.get("mode", 0)
    mcfg = mode_of(mode_id)
    mid = int(mode_id)
    if mid not in SUPPORTED_MODES:
        raise NewGameError(f"「{mcfg['modelName']}」本版尚未实现（当前支持："
                           + "、".join(MODES[i]["modelName"] for i in SUPPORTED_MODES) + "）")
    out["mode"] = mid

    # 菜鸟模式在 defaultConfig 里把 nandu 锁成绝对值 0 —— 与玩家所选冲突时以模式为准
    for row in (mcfg.get("defaultConfig") or []):
        if isinstance(row, list) and row and row[0] == 1 and len(row) >= 4 and row[1] == "nandu":
            if row[3] == 1:
                out["nandu"] = int(row[2])
                out["_nandu_forced_by"] = mcfg["modelName"]

    names = {}
    for key, (label, want) in FIELD_RULES.items():
        raw = setup.get(key)
        if raw is None:
            continue                      # 未填则保留模板值
        text = str(raw).strip()
        if not text:
            raise NewGameError(f"{label}不可为空")
        if len(text) != want:
            raise NewGameError(f"{label}须为 {want} 字（原版限定），现为 {len(text)} 字")
        names[key] = text
    out.update(names)

    # 历史模式：必须选一位皇帝（原版历史模式跳过立绘选择，用皇帝卡的立绘与预设）
    if mid == 4:
        emp_id = setup.get("emperor")
        if emp_id is None:
            raise NewGameError("历史模式须选定一位皇帝")
        import history as _hist
        emp = _hist.emperor_of(emp_id)
        if not emp.get("hasCard"):
            raise NewGameError(f"「{emp['name']}」缺少帝卡数据（cd_card__zdyz 无此卡），"
                               "暂不能以历史模式开局")
        mp = emp.get("map") or {}
        if mp.get("open") is False or mp.get("huangshioff") == 1:
            raise NewGameError(f"「{emp['name']}」的历史地图暂未开放，请另选一位皇帝")
        out["emperor"] = emp["id"]
        out["_emperor_card"] = emp

    # 立绘（原版 RoleSetectUI：userInfo.icon）
    icon = setup.get("icon")
    if icon:
        if not isinstance(icon, str) or ".." in icon:
            raise NewGameError("立绘路径不合法")
        out["icon"] = icon

    # 性别（原版 Custom：0 男帝 / 1 女帝）
    sex = setup.get("sex")
    if sex is not None:
        if sex not in (0, 1):
            raise NewGameError("性别只能是 0（男帝）或 1（女帝）")
        out["sex"] = int(sex)

    # 初始属性：只允许在模板基础上做小幅偏移，避免凭空造超人
    attrs = setup.get("attrs")
    if attrs is not None:
        if not isinstance(attrs, dict):
            raise NewGameError("初始属性必须是对象")
        clean = {}
        for k in ("wenxue", "wuli", "caiyi", "daode", "tineng"):
            if k in attrs:
                v = attrs[k]
                if isinstance(v, bool) or not isinstance(v, int):
                    raise NewGameError(f"{k} 必须是整数")
                if not (0 <= v <= 120):
                    raise NewGameError(f"{k} 须在 0-120 之间（原版属性上限）")
                clean[k] = v
        if clean:
            out["attrs"] = clean

    return out


# ── 落盘 ────────────────────────────────────────────────────────────────
def _decode_inner(doc):
    """从存档 doc 取出内层存档 JSON（base64 zip → json）。"""
    import base64
    import io
    import zipfile

    arch = (doc or {}).get("arch") or {}
    key = save_store.data_key_of(arch)
    raw = arch.get(key) or ""
    if not raw:
        raise NewGameError("模板存档缺少 data 块，无法克隆")
    try:
        blob = base64.b64decode(raw)
        z = zipfile.ZipFile(io.BytesIO(blob))
    except Exception:
        # 不是 zip：可能本身就是明文 JSON
        try:
            return json.loads(raw), None
        except Exception as e:
            raise NewGameError(f"模板 data 块无法解析：{e}")
    return json.loads(z.read("data").decode("utf-8")), (blob, key)


def _encode_inner(inner):
    """内层 JSON → base64(zip)，与原版同格式。"""
    import base64
    import io
    import zipfile

    buf = io.BytesIO()
    payload = json.dumps(inner, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data", payload)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _apply_to_inner(inner, setup, nandu_spec):
    """把开局设置写进内层存档。只动开局项，其余保留模板。"""
    uim = inner.get("UserInfoManager")
    if not isinstance(uim, dict):
        raise NewGameError("模板存档缺少 UserInfoManager，无法建号")

    from endgame import reset_ended_template
    reset_ended_template(uim)

    for key in ("inspection", "inspectionReport", "campaignReport", "factionMissions", "factionReport"):
        inner.pop(key, None)
    locks = inner.get("EventLockMap") or {}
    for key in ("graduates", "keJuNum", "everyDayEatMedicine"):
        locks.get("dataCfg", locks).pop(key, None)

    # 0) 模式：先执行 defaultConfig 指令流（可能有 nandu 等覆盖）
    mode_id = setup.get("mode", 0)
    applied, skipped = _apply_mode_config(uim, mode_id)
    # 执行记录只回传给调用方，不写进存档（存档只放游戏自己的字段）
    inner.pop("_newgame_mode_applied", None)
    inner.pop("_newgame_mode_skipped", None)
    # 模式内部名（free / cainiao / hougong / housong …）
    uim["juben"] = mode_of(mode_id)["internal"]

    # 1) 难度与原版派生量
    uim["nandu"] = setup["nandu"]
    uim["tujueGongTime"] = tujue_gong_time(setup["nandu"])
    # 国库额外银两（原版：模板初始 + 难度 money）
    base_money = uim.get("money")
    if isinstance(base_money, (int, float)):
        uim["money"] = int(base_money) + int(nandu_spec["money"])

    # 2) 名称类
    for key in ("guohao", "_nianhao", "xing", "zibei"):
        if key in setup:
            uim[key] = setup[key]
    if "icon" in setup:
        uim["icon"] = setup["icon"]
        # title_100 里也有 icon，稍后一并同步（见 new_game）
    if "sex" in setup:
        uim["sex"] = setup["sex"]

    # 3) 初始属性偏移（attr 表：[模式, 加成]）
    mode, bonus = nandu_spec["attr"]
    if mode == 1 and bonus:
        # 初始臣子与普通臣子属性 +bonus：这里落皇帝本人的五维，臣子属性由模板保留
        for k in ("wenxue", "wuli", "caiyi", "daode", "tineng"):
            cur = uim.get(k)
            if isinstance(cur, (int, float)):
                uim[k] = max(0, int(cur) + int(bonus))

    # 4) 玩家自定义属性覆盖（优先级最高）
    for k, v in (setup.get("attrs") or {}).items():
        uim[k] = int(v)

    # 5) 历史模式：落皇帝卡（itemAttr 属性 + 效果记录 + 开局人物表）
    if setup.get("mode") == 4 and setup.get("_emperor_card"):
        import history as _hist
        card = setup["_emperor_card"]
        c_applied, c_unknown = _hist.apply_card_to_uim(uim, card)
        applied.update({("卡_" + str(k)): v for k, v in c_applied.items()})
        # 皇帝名、立绘、气数（原版历史模式直接用皇帝卡的这些）
        uim["name"] = card["name"]
        if card.get("imgUrl"):
            uim["icon"] = "resource/assets/role/huangdi/" + os.path.basename(card["imgUrl"])
        uim["qishu"] = card.get("qishu")
        uim["huangdi_card"] = card.get("cardId")
        uim["huangdi_buff"] = card.get("buff") or []
        uim["huangdi_effect"] = card.get("effect") or ""
        uim["huangdi_roles"] = _hist.starting_roles(card)
        # 历史地图：原版按 cd_card_country.cfg[cardId] 决定地图/国家/城池
        mp = card.get("map")
        if mp:
            uim["huangdi_map"] = mp.get("map")
            uim["huangdi_map_desc"] = mp.get("desc")
            uim["huangdi_city_type"] = mp.get("cityType")
            uim["huangdi_nations"] = mp.get("nations")
            uim["huangdi_cities"] = mp.get("cities")
        if c_unknown:
            skipped = list(skipped) + [{"来源": "帝卡itemAttr", "参数": r} for r in c_unknown]

    return uim, applied, skipped


def _apply_title(title, setup, nandu_spec, label):
    """同步 title_100 元数据（前 3 秒加载的概要卡就看这份）。"""
    if not isinstance(title, dict):
        return
    title["nandu"] = setup["nandu"]
    # 「moshi」是概要卡上的模式名（自由模式/禁苑模式…），建号时一并换掉
    if "mode" in setup:
        title["moshi"] = MODES[int(setup["mode"])]["modelName"]
    if "guohao" in setup:
        title["guohao"] = setup["guohao"]
    if "icon" in setup:
        title["icon"] = setup["icon"]
    # 「盛乾1年夏」这类纪元串由年号拼成，换年号必须同步，否则概要卡还印着旧朝
    if "_nianhao" in setup:
        season = None
        m = re.search(r"\d+年\s*(\S)", str(title.get("time") or ""))
        if m:
            season = m.group(1)
        title["time"] = f"{setup['_nianhao']}1年{season or '春'}"
    ext = title.get("ext_save")
    if isinstance(ext, dict):
        # 概要卡里的 ext_save 是玩家可见的初始盘面，按同一口径补齐
        if "guohao" in setup:
            ext["guohao"] = setup["guohao"]
        bonus = nandu_spec["attr"][1]
        if nandu_spec["attr"][0] == 1 and bonus:
            for k in ("wenxue", "wuli", "caiyi", "daode", "tineng"):
                cur = ext.get(k)
                if isinstance(cur, (int, float)):
                    ext[k] = max(0, int(cur) + int(bonus))
        for k, v in (setup.get("attrs") or {}).items():
            ext[k] = int(v)
        if isinstance(ext.get("money"), (int, float)):
            ext["money"] = int(ext["money"]) + int(nandu_spec["money"])


def new_game(setup, slot=None, template=None):
    """按设置新建存档。

    Args:
        setup: 见 validate_setup
        slot:  新档槽名；缺省自动取下一个 game_NNN
        template: 模板槽名；缺省用当前活动档

    Returns:
        dict: {"ok": True, "slot": ..., "label": ..., "rev": ..., "nandu": ...}
    """
    clean = validate_setup(setup)
    nandu_spec = difficulty_of(clean["nandu"])

    # 1) 找模板
    template = template or save_store.active_slot() or save_store.DEFAULT_SLOT
    doc = save_store.load(template)
    if not doc:
        raise NewGameError(f"找不到模板存档「{template}」，请先在游戏里存一档作为开局底盘")

    inner, _ = _decode_inner(doc)
    _, mode_applied, mode_skipped = _apply_to_inner(inner, clean, nandu_spec)

    # 2) 重打包
    arch = dict(doc.get("arch") or {})
    key = save_store.data_key_of(arch)
    arch[key] = _encode_inner(inner)

    # 3) title 元数据同步
    try:
        title = json.loads(arch.get("title_100") or "{}")
    except Exception:
        title = {}
    label = clean.get("guohao") or title.get("guohao") or "新君"
    _apply_title(title, clean, nandu_spec, label)
    arch["title_100"] = json.dumps(title, ensure_ascii=False)

    # 4) 槽名
    if not slot:
        slot = _next_slot()
    if save_store.exists(slot) and slot == template:
        raise NewGameError("不能覆盖当前正在使用的模板档；请换一个槽名新建")

    # 5) 落盘（save_store 负责原子写/快照/rev）
    saved = save_store.save(slot, arch, label=label, op="new_game")
    # 6) 新档即当前档：原版建号完成即进入新局；不切换的话界面仍读旧档
    save_store.set_active(slot)
    uim = inner["UserInfoManager"]
    return {
        "ok": True,
        "slot": slot,
        "active": slot,
        "label": label,
        "rev": (saved or {}).get("rev"),
        "nandu": clean["nandu"],
        "nandu_name": nandu_spec["content"],
        "mode": clean.get("mode", 0),
        "mode_name": MODES[clean.get("mode", 0)]["modelName"],
        "nandu_forced_by": clean.get("_nandu_forced_by"),
        "mode_config_applied": mode_applied,
        "mode_config_skipped": mode_skipped,
        "tujueGongTime": uim.get("tujueGongTime"),
        "money": uim.get("money"),
        # 开场剧情（原版建号后的过场对白；{%text} 已填年号）
        # 历史模式按帝卡的 juqing 链头取，见 juben_story_head
        "story": opening_story(clean.get("mode", 0),
                               nianhao=clean.get("_nianhao") or uim.get("_nianhao") or "",
                               guohao=clean.get("guohao") or uim.get("guohao") or "",
                               emperor_id=uim.get("emperor")),
    }


def _next_slot():
    """挑一个没被占用的 game_NNN 槽名。"""
    existing = {s.get("slot") for s in save_store.list_slots()}
    for i in range(101, 130):
        cand = f"game_{i}"
        if cand not in existing:
            return cand
    raise NewGameError("存档槽位已满（game_101-129），请先清理旧档")


# ── 开场剧情（原版建号后的过场）────────────────────────────────────────
_TABLES = os.path.join(_ROOT, "tables")


def juben_story_head(emperor_id=None, mode_id=4):
    """该帝卡在 ``cd_cardBagShop__chaodai[id].juqing`` 里的开篇链头 id。

    原版实证（main.min.js ``startGameSelectUI.showDialog``）::

        var t = cd_jubenjuqing[userInfo.juben];              // 按模式选表
        var a = cd_cardBagShop.chaodai.filter(…mode/jubenId…);
        var n = a.find(trigger激活) || cd_cardBagShop.chaodai[getUseDiCardId()];
        if (n && -1 != n.juqing) t = this.getContentList(cd_jubenjuqing.lishi, n.juqing);

    即：**链头来自帝卡的 ``juqing`` 字段**，不是恒从 0 起。
    258/263 张帝卡都有 ``juqing``，且全部落在 ``cd_jubenjuqing__lishi`` 表内。

    ⚠ 旧实现 ``opening_story`` 恒从 id 0 起步 —— 那是柴荣（后周）的开篇，
      无论选哪位皇帝都只看得到柴荣那 8 句，其余 1812 句永远不可达。
    """
    if emperor_id is None:
        return 0
    path = os.path.join(_TABLES, "cd_cardBagShop__chaodai.json")
    try:
        with open(path, encoding="utf-8") as f:
            chao = json.load(f)
    except Exception:
        return 0
    row = chao.get(str(emperor_id))
    if not isinstance(row, dict):
        return 0
    jq = row.get("juqing")
    if isinstance(jq, bool) or not isinstance(jq, int) or jq < 0:
        return 0
    return jq


def _juben_table(mode_id):
    """模式 → 剧本对白表（``cd_jubenjuqing__<story>``）。"""
    m = mode_of(mode_id)
    name = m.get("story")
    if not name:
        return None, {}
    path = os.path.join(_TABLES, f"cd_jubenjuqing__{name}.json")
    if not os.path.exists(path):
        return None, {}
    try:
        with open(path, encoding="utf-8") as f:
            return name, json.load(f)
    except Exception:
        return None, {}


def story_chains(mode_id=4):
    """把剧本表切成链接：返回 [{head, ids, 句数, 首句, 末句}]。

    实测结构（``cd_jubenjuqing__lishi``）：1820 条、**nextID 全为 0 或 1 个分支**，
    即原版是 217 条**互不相连的单线链**，靠各帝卡的 ``juqing`` 选一条播，
    不是一棵可交互分支树。（文档里「1820 句分支表」的说法不成立。）
    """
    name, table = _juben_table(mode_id)
    if not table:
        return []
    allids = set()
    for k in table:
        try:
            allids.add(int(k))
        except (TypeError, ValueError):
            pass
    pointed = set()
    for v in table.values():
        if isinstance(v, dict):
            for n in v.get("nextID") or []:
                pointed.add(n)
    out = []
    for head in sorted(allids - pointed):
        ids, k, guard = [], head, 0
        while guard < 500:
            v = table.get(str(k))
            if not isinstance(v, dict):
                break
            ids.append(k)
            nx = v.get("nextID") or []
            if not nx:
                break
            k = nx[0]
            guard += 1
        first = str((table.get(str(ids[0])) or {}).get("duihua") or "")
        last = str((table.get(str(ids[-1])) or {}).get("duihua") or "")
        out.append({"head": head, "ids": ids, "句数": len(ids),
                    "首句": first[:40], "末句": last[:40]})
    return out


def opening_story(mode_id, nianhao="", guohao="", emperor_id=None):
    """读剧本表，从**该帝卡的 juqing 链头**起沿 ``nextID[0]`` 下行，返回对白数组。

    原版 ``getContentList(table, juqing)``::

        a[0] = e[t];
        for (var n = e[t].nextID[0]; ; )
            if (a[n] = e[n], n = e[n].nextID[0], !n) break;

    即**只沿 ``nextID[0]`` 单线走**，不是分支树。
    ``{%text}`` 占位符由 translateContent 换成玩家年号。
    """
    name, table = _juben_table(mode_id)
    if not table:
        return []
    start = juben_story_head(emperor_id, mode_id) if mode_id == 4 else 0

    def get(i):
        return table.get(str(i))

    lines, k, guard = [], start, 0
    while guard < 500:
        v = get(k)
        if not isinstance(v, dict):
            break
        text = v.get("duihua") or ""
        if text:
            text = str(text).replace("{%text}", nianhao or guohao or "")
            lines.append({"id": k, "text": text,
                          "weizhi": v.get("weizhi") or "", "type": v.get("type")})
        nxt = v.get("nextID") or []
        if not nxt:
            break
        k = nxt[0]
        guard += 1
    return lines
