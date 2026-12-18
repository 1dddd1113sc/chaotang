# -*- coding: utf-8 -*-
"""意图校验与执行: 智能体输出意图 JSON -> 这里守门
意图格式: {"action": "adjust_loyalty", "agent": "chancellor", "target_role": 12,
          "delta": 3, "rationale": "赏其献策"}
权限: agent -> 允许的动作; 边界: 每字段单次/单月幅度上限

特殊动作(2026-09-15 三案):
  chufa_case  御史弹劾案处置五选一(压下/收监调查/从轻发落/依法办理/严重处罚),
              数值面按典章代价表直落档(皇威/忠诚/派系连坐),官职面(斩/狱/抄家)走御批指引
  appoint/dismiss 任免拟办(路线甲): 校验+御批指引+落档 no-op,陛下照指引于游戏内亲手点任

朝廷之外三政(2026-09-22):
  adjust_salary  调俸禄(丞相): 官职九档(0=减半俸,4=常俸,8=加倍半俸)落 storageData 俸囊
                (saveData["14"] 键"1"=官职,"3"=档,缺省4;新职建条目续 uidData 计数);
                月忠诚倾向由游戏按概率表自结,这里只落档;一职一月一调
  adjust_tax     调国税(丞相): 五档(免税5%~强征25%)直落 UserInfoManager.shuilv;一月一调
  faction_action 派系差事(司礼监): 打压/挑拨(对派,paixi_index)+离间/谋害(对人,target_role),
                路线甲=校验+御批指引+落档 no-op,御批后照指引于游戏内遣随从;同差同人/同派一月一遣
"""
import json, os, time, math
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar

# 同批御批尚未写入账簿的已执行意图；仅限当前调用上下文，绝不进游戏存档。
_QUOTA_BATCH = ContextVar("yzg2_quota_batch", default=())
_QUOTA_SCOPE = ContextVar("yzg2_quota_scope", default=None)


@contextmanager
def quota_batch(slot=None):
    rows = []
    token = _QUOTA_BATCH.set(rows)
    scope_token = _QUOTA_SCOPE.set(slot)
    try:
        yield rows
    finally:
        _QUOTA_SCOPE.reset(scope_token)
        _QUOTA_BATCH.reset(token)


def _quota_scope(state=None):
    slot = _QUOTA_SCOPE.get()
    if slot:
        return slot
    source = (state or {}).get("_save_source") or ""
    if isinstance(source, str) and source.startswith("save_store:"):
        return source[len("save_store:"):].split("@rev", 1)[0]
    try:
        import save_store
        return save_store.active_slot() or save_store.DEFAULT_SLOT
    except Exception:
        return None

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("YZG2_ROOT", REPO_ROOT)
JOURNAL = os.environ.get("YZG2_JOURNAL") or os.path.join(ROOT, "world_journal.jsonl")

# 智能体 -> 允许动作 (缺省只读)
PERMISSIONS = {
    "chancellor": ["adjust_loyalty", "adjust_paixi", "adjust_yeexin", "appoint", "dismiss",
                   "adjust_salary", "adjust_tax",
                   # 丞相兼领吏/户/礼/工 + 外交（宣政殿）
                   "waijiao", "lianyin", "lianmeng", "chenshu", "maoyi", "suoyao",
                   "kejuxuanju", "zongren"],
    # 兵部尚书：忠诚 + 出征/攻城（原版军务归兵部）
    "bingbu": ["adjust_loyalty", "chuzheng", "gongcheng"],
    # 御史: 弹劾案处置 + 衙门查案/派遣出差 + 天牢人犯（刑部/御史台合办）
    "yushi": ["chufa_case", "chajan", "paiqian_yushi",
              "fanren_shifang", "fanren_chusi", "fanren_zhemo"],
    # 太监(内廷): 天牢由内官监押
    "taijian": ["adjust_loyalty", "faction_action",
                "adjust_rank", "caipan_buy", "yiguan_intel", "linxing", "select_consort", "kejuxuanju",
                "lihou", "feihou", "hg_quanli", "anquan_check", "chuzhen", "zhaomu_taiyi", "lianyao",
                "shangchao", "tuichao", "yizheng", "fanren_shouya", "fanren_shifang",
                "fanren_chusi", "fanren_zhemo",
                # 西殿学习类宫殿（藏书阁/习武场/琴音楼）——原版由太监随侍引路
                "palace_study",
                # 休憩（养心殿殿内休息/睡一天、圆明园游园）——原版由太监经办随侍
                "xiuxi", "shuiyitian", "youyuan"],
    # 史官(起居注): 宗人府皇嗣教养/择师/立储记录
    "shiguan": ["zongren", "zeshi", "lichu"],
}

def role_present(role):
    """角色存续口径：有姓名、未明确死亡、寿命仍为正；病危等其他状态仍可召对。"""
    from core.role_state import is_present
    return is_present(role)


def actor_role(agent, state):
    """由当前存档解析在册人物；不采信意图自报的职类、官职或权限。"""
    if isinstance(agent, bool) or not isinstance(agent, (str, int)):
        return None
    ref = str(agent).strip()
    roles = ((state or {}).get("roleManagr") or {}).get("dataMap") or []
    rows = [r for r in roles if role_present(r)]
    if ref.startswith("name:"):
        name = ref[5:].strip()
        return next((r for r in rows if str(r.get("name")) == name), None)
    value = ref[5:] if ref.startswith("role:") else ref
    if not value.lstrip("-").isdigit():
        return None
    rid = int(value)
    return next((r for r in rows
                 if not isinstance(r.get("id"), bool)
                 and str(r.get("id", "")).lstrip("-").isdigit()
                 and int(r["id"]) == rid), None)


def canonical_agent(agent, state=None):
    """别名归一到真人 ID，记账/提案始终使用同一身份。"""
    if isinstance(agent, str) and agent in PERMISSIONS:
        return agent
    role = actor_role(agent, state)
    return f"role:{role['id']}" if role else str(agent)


def permission_profile(agent, state=None):
    """真人只继承其当前 (职类, 官职) 对应的职务，不把人物绑死在旧职。"""
    if isinstance(agent, str) and agent in PERMISSIONS:
        return agent
    role = actor_role(agent, state)
    if not role:
        return None
    import agents
    for profile in PERMISSIONS:
        office = agents.office_of(profile)
        if office is not None and role.get("type") == agents.role_type_of(profile) \
                and role.get("guanzhi") == office:
            return profile
    return None


def permissions_for(agent, state=None):
    """状态感知的动作菜单；固定身份保持原契约，真人在调任后即时换权。"""
    profile = permission_profile(agent, state)
    return list(PERMISSIONS.get(profile) or [])


def dynasty_key(state):
    uim = (state or {}).get("UserInfoManager") or {}
    return (uim.get("guohao") or "", uim.get("xing") or "", uim.get("name") or "")


def proposer_signature(agent, state):
    """服务器绑定拟办时的真人与职务；职务入口的继任者不接手前任奏折。"""
    identity = quota_identity(agent, state)
    person = actor_role(identity, state)
    return {"role": identity, "name": (person or {}).get("name"),
            "type": (person or {}).get("type"), "office": (person or {}).get("guanzhi"),
            "dynasty": list(dynasty_key(state))}


def proposal_current(intent, state, slot):
    """兼容无章的旧拟办；新拟办必须仍属于原档、原朝、原人及原职。"""
    if intent.get("_save_slot") and intent["_save_slot"] != slot:
        return False, "奏折所属存档已变，请重新拟办"
    binding = intent.get("_proposer")
    if binding is not None and binding != proposer_signature(intent.get("agent"), state):
        return False, "拟办人、职务或朝代已变，请按当前名册重新拟办"
    return True, ""


# 路线乙动作: 校验器只出「御批指引」(落档靠原版事件/游戏内亲手办),不带 index。
# 这组动作在 APPLIERS 里均映射到 NOOP；有真实应用器的动作不能留在这里，否则
# contract/agent 的 writes_state 会把已经落档的动作误报为不写档。
_GUIDE_ONLY_ACTIONS = frozenset({
    "chuzheng",
    "zongren", "chajan", "paiqian_yushi", "lianyao",
})

# 动作 -> 目标字段 + 幅度上限 + 说明 (adjust_* 通用路)
ACTIONS = {
    "adjust_loyalty":  {"field": "zhongcheng",       "max": 10, "range": (0, 100), "desc": "忠诚"},
    "adjust_yeexin":   {"field": "yexin",            "max": 5,  "range": (0, 100), "desc": "野心"},
    "adjust_paixi":    {"field": "paixi_qingmidu",   "max": 3,  "range": (0, 100), "desc": "派系亲密度", "is_list": True},
}

# 关键动作: 必须玩家准奏 (当前阶段一律拒自动执行, 预留协议白名单)
# 2026-09-15: appoint/dismiss 转正为路线甲拟办(校验+指引+no-op),不再一律拒
REQUIRE_APPROVAL = {"exec", "declare_war", "adjust_field_other"}

# 弹劾案处置五选一(docs/gameplay/01-朝政百官.md §4 showChaotangCaseDialogue)
CHUFU_VERDICTS = ("压下", "收监调查", "从轻发落", "依法办理", "严重处罚")
_NEED_LEVEL = ("从轻发落", "严重处罚")      # 这两路按罪名等级 1-5 取代价
CHUFU_PUNISH = ("斩", "下狱", "抄家", "流放", "罚俸")   # 官职面刑罚,走御批指引不落档

# 特殊动作菜单描述(chat.py pi 备用路径的动作清单用;非 ACTIONS 表的 adjust 通用路)
SPECIAL_DESC = {
    "chufa_case": "奏请处置弹劾案(verdict=五选一,从轻/严重处罚另带 level 1-5,刑=斩/下狱/抄家/流放/罚俸 可选;固定代价)",
    "appoint": "荐任(office=官职id,须官册内空缺职;御批后照指引于游戏内点任)",
    "dismiss": "奏罢(须在职朝臣;御批后照指引于游戏内点免)",
    "adjust_salary": "调俸禄(level=俸禄九档0-8,4=常俸;对在职朝臣,一职一月一调)",
    "adjust_tax": "调国税(level=五档0-4,0=免税5%~4=强征25%;全国唯一税率,一月一调)",
    "faction_action": "派系差事(op=打压/挑拨/离间/谋害;打压/挑拨带paixi_index(0南山1东海2西湖),"
                      "离间/谋害带target_role(须派系中人);同差同人/同派一月一遣)",
    "adjust_rank": "晋封/降位(target_role=妃嫔id, weifen=目标位分档:"
                   "0选侍/1常在/2才人/3宝林/4贵人/5良媛/6容华/7婉仪/8婕妤/9昭仪/10昭容/11贵嫔;"
                   "晋封须宠爱达标并扣册封费(昭仪20万/昭容30万/贵嫔40万),降位免费;"
                   "立后(12)不走此路,一妃一月一晋降)",
    "caipan_buy": "西市采买(goods_id=货品id, count=件数;按杂买务货品表计价,校验现银与货仓容量,御批后扣库入货)",
    "yiguan_intel": "驿馆迎接外域来客(sex=0士子/1女学者;每12个游戏回合接纳一名随从,御批后生成真实人物入随从府,不扣银)",
    "linxing": "临幸(target_role=妃嫔id;快乐+8~13,宠爱+5,体力+20,健康-0..2;一妃一月一幸)",
    # ── 后宫 ──
    "lihou": "立后(target_role=妃嫔id;宠爱须达到500;落 weifen=12 皇后)",
    "feihou": "废后(target_role=皇后id;落 weifen 降为11贵嫔)",
    "hg_quanli": "皇后册宝(op=collect收回/restore奉还,target_role=现任皇后;收回后方可改立新后)",
    # ── 太医院 ──
    "chuzhen": "出诊(target_role=病人id,taiyi=御医id;治愈率=医术×病级;24回合过期)",
    "zhaomu_taiyi": "征召御医(上限10人;御批后生成一名真实太医入册)",
    "lianyao": "炼丹(品级 lv;中毒 lv999 无解)",
    # ── 宗人府/皇嗣 ──
    "zongren": "宗人府议事(op=择师/课程/立储/继位;御批后给办理指引)",
    "zeshi": "择师(target_role=皇子/皇孙/养子id, teacher=赋闲朝臣id;满七岁，御批后授业落档)",
    "lichu": "立储(target_role=继承名册人选id;御批后立太子并关闭摄政)",
    # ── 西殿学习类宫殿（C 项）──
    "palace_study": "宫殿用功(hall=cangshuge藏书阁/xiwu习武场/qinyin琴音楼;"
                    "八际遇随机 num→属性+[2,4,6,8]，体力−(基数−num)，基数 8/10/8；"
                    "占去本回合行事之时 setTime) ",
    # ── 衙门/御史台 ──
    "chajan": "查案(御批指引;随从能力≥80定罪;不自动落案卷)",
    "paiqian_yushi": "派遣御史出差(御批指引;op=赈灾/监工;3回合回报)",
    # ── 衙门/天牢（原版 cd_yamen__crime + cd_tianlao__tianlao）──
    "fanren_shifang": "释放人犯(target_role=犯人id;state 回 NORMAL、清 zuolao_data；"
                      "身份还原为朝臣，原官位须另行任命)",
    "fanren_chusi": "处死人犯(target_role=犯人id;原版「狱监将其正法」：state→ON_DIE_PRISON，"
                    "名册保留（尸位），不可再释放)",
    "fanren_zhemo": "折磨人犯(target_role=犯人id;原版「天牢十大酷刑」：忠诚/野心各-3，"
                    "出狱后忠诚更低；同人一月一次)",
    "fanren_shouya": "下狱(target_role=在册人物id, crime_id=罪名id;按 cd_yamen__crime 定刑期"
                     "（6-20回合），落 type=214 犯人 + zuolao_data)",
    # ── 宣政殿外交 ──
    "waijiao": "外交交涉(country=国id;记本月外交已办)",
    "lianyin": "联姻和亲(country=国id;六面五成:成功时交战敌意>=800降为500、其余降100;失败增100)",
    "lianmeng": "结盟(country=国id;须敌意<400;尊敬30%/友善10%成约,不耗皇威;成功改双边关系与好感)",
    "chenshu": "收为臣属(country=国id;己方总战力须达对方十倍、非死战且对方非坚毅/霸道;成功不改敌意)",
    "maoyi": "通商贸易(country=国id;记本月外交与12回合商队)",
    "suoyao": "索要进贡(country=国id;记本月索贡、敌意+10~15)",
    # ── 朝堂 ──
    "kejuxuanju": "科举/选秀(op=kejv/xuanxiu;选秀御批后生成十名真实候选，可往储秀阁问话裁定)",
    "select_consort": "选秀裁定(target_role=储秀阁候选id,op=admit册入后宫/retain留居储秀阁/dismiss退选出宫;御批后耗一时段)",
    # ── 紫宸殿 ──
    "anquan_check": "紫禁城安检(safeCheck;>0 期间百官惶恐、叛变触发率上升)",
    "chuzheng": "出征(army_id=军团, city_id=目标城;六闸:主将/将领≥2/战阵兵额/兵力/士气>5;最多6回合)",
    "gongcheng": "攻城(army_id, city_id;同出征六闸;原版纯公式判定)",
    # ── 上朝仪式 ──
    "shangchao": "临朝(上朝仪式:体力-15/健康-10/快乐-10;本回合闸:禁再临朝/休息/游园)",
    "tuichao": "退朝(散朝归宫:shangChao归0,scene回宫城,time+1)",
    # ── 休憩（养心殿/圆明园）──
    "xiuxi": "殿内休息(回体力,受上朝回合闸 noStudyHuiHe 限制)",
    "shuiyitian": "睡上一整天(大幅回体力,受 noStudyHuiHe 限制)",
    "youyuan": "圆明园游园(回体力/快乐,受 noYiHongYuanHuiHe 限制)",
    "yizheng": "议政插曲处置(yztype=0迟到/1议论/2罢朝, choice=0惩/1宽, target_role=涉事官员;"
               "掷骰(daode+huangwei+10*均忠诚)/15% 落朝局稳定/皇威/该官忠诚)",
}

# 议政插曲数值表(原版 cd_chaoTang__yizheng_type.json 逐字搬运)
# [朝局稳定Δ, 皇威Δ, 该官忠诚Δ];罢朝 fail 为空=无失败分支,恒按 success 落
YIZHENG_TABLE = {
    0: {"name": "迟到", "btn": ["惩戒", "宽恕"],
        "success0": [10, 6, -1], "fail0": [5, 3, -2],
        "success1": [-10, -6, 1], "fail1": [-5, -3, 2],
        "s0": "重整朝纲,官员噤若寒蝉", "f0": "试图重整朝纲,效果有待考量",
        "s1": "圣上通情达理,但有些过分仁慈", "f1": "忽视朝纲,但大大彰显了宽仁"},
    1: {"name": "议论", "btn": ["追究", "无视"],
        "success0": [10, 6, -1], "fail0": [5, 3, -2],
        "success1": [-10, -6, 1], "fail1": [-5, -3, 2],
        "s0": "重整朝纲,官员噤若寒蝉", "f0": "试图重整朝纲,效果有待考量",
        "s1": "圣上通情达理,但有些过分仁慈", "f1": "忽视朝纲,但大大彰显了宽仁"},
    2: {"name": "罢朝", "btn": ["追责", "忽视"],
        "success0": [5, 3, -2], "fail0": [],
        "success1": [-10, -6, -2], "fail1": [],
        "s0": "试图重整朝纲,效果有待考量", "f0": "",
        "s1": "朝纲不正,人心涣散", "f1": ""},
}

# 三政底表: 从代码根的 tables/ 装载(静态典章,非存档数据,不随 YZG2_ROOT 数据根走)
CODE_ROOT = os.path.dirname(os.path.abspath(__file__))

def _load_table(name):
    try:
        with open(os.path.join(CODE_ROOT, "tables", name), encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items() if isinstance(v, dict)}
    except Exception:
        return {}

SALARY_TIERS = _load_table("cd_positions__salary.json")       # id -> {percent, gailv, attr}
TAX_TIERS = _load_table("cd_country__shuilv.json")            # id -> {value, name}
_OFFICER_TABLE = _load_table("cd_positions__officerGuanZhi.json")   # id -> {name, gongzi, ...}
WEIFEN_TABLE = _load_table("cd_positions__weiFen.json")       # id -> {name, chongai 门槛, money 册封费, zouzhe 诏书}
CAIMAI_GOODS = _load_table("cd_caiMaiShiChang__goods.json")   # id -> {name, cost 单价(两)}
CAIMAI_WAREHOUSES = _load_table("cd_caiMaiShiChang__huocang.json")
FACTION_NAMES = ("南山", "东海", "西湖")
FACTION_OPS = ("打压", "挑拨", "离间", "谋害")
_SALARY_DEFAULT_TIER = 4   # 俸囊无条目/无"3"键时的缺省档(与游戏缺省口径一致:常俸)

def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


# ── 角色类型（原版 ROLE_TYPE 枚举，逐值核实于 bundle）──
#   CHENG_ZI=1 臣子 ｜ FEI_ZI=2 妃子 ｜ HUANG_ZI=3 皇子 ｜ QUEEN=4 皇后
#   TAI_YI=5 **太医** ｜ Tai_Jian=6 太监 ｜ Princess=7 公主 ｜ SuiCong=8 随从
#   NeiTin=9 **内廷** ｜ MeiRen=10 美人 ｜ TaiHou=11 太后
# ⚠ 曾有两次误判把 type=9 当太医（实为内廷）。存档佐证：出诊记录里的
#   `taiYi=47`（司空惠林）其 type 恰为 5，且 type=5 全部带 `exp`（医道经验）。
RT_CHEN = 1
RT_FEI = 2
RT_HUANGZI = 3
RT_QUEEN = 4
RT_TAIYI = 5
RT_TAIJIAN = 6
RT_GONGZHU = 7
RT_NEITING = 9
RT_MEIREN = 10
RT_TAIHOU = 11

# 出诊治愈率表（原版 tables/cd_roleEvent__fineGaiLv，单位 %）：
#   行 = 医术等级 yiShuLv，列 = 病级 bingLv 1..4。病级 4 永远到不了 100%（满级 60%）。
_FINE_GAI_LV = {
    0: (20, 5, 0, 0),
    1: (70, 10, 0, 0),
    2: (100, 50, 10, 0),
    3: (100, 100, 50, 10),
    4: (100, 100, 80, 50),
    5: (100, 100, 85, 55),
    6: (100, 100, 100, 60),
}


def _role_event_level():
    """cd_roleEvent__level：exp 阈值 → 等级 id。"""
    return _load_table("cd_roleEvent__level.json")


def _role_event_disease():
    """cd_roleEvent__disease：疾病 id → {lv,...}。"""
    return _load_table("cd_roleEvent__disease.json")


def _yishu_lv(role):
    """医术等级 = max(min(yishu, 6), 经验等级)（原版 `TaiYiLouManager.yiShuLv`）。

    ⚠ 经验等级读 **`role.exp`** 反查 `cd_roleEvent.level`；存档实测太医
      `yishu` 全为 None、`exp` 全部有值 —— 等级**只由 exp 表达**。
      此前读的 `yishu_lv` / `zhuyi_lv` 在 bundle 里 0 命中（自造字段）。
    """
    def _i(v):
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    yishu = _i(role.get("yishu"))
    exp = _i(role.get("exp"))
    lv_tbl = _role_event_level()
    exp_lv = 0
    if lv_tbl:
        # 逐条对齐原版：从高到低扫，**跳过 exp<0 的哨兵项**（cd_roleEvent.level 里
        # id=6 的 exp=-1 是「满级/非阈值」标记，若不跳过则任何 exp 都会判成 6 级）。
        for lid in sorted((int(k) for k in lv_tbl), reverse=True):
            spec = lv_tbl[lid]
            need = spec.get("exp") if isinstance(spec, dict) else None
            if isinstance(need, (int, float)) and not isinstance(need, bool) \
                    and need >= 0 and exp >= need:
                exp_lv = lid
                break
    else:
        for lid, need in ((6, 4800), (5, 2400), (4, 1200), (3, 900), (2, 400), (1, 200), (0, 0)):
            if exp >= need:
                exp_lv = lid
                break
    return max(min(yishu, 6), exp_lv)


def _bing_lv(role):
    """病级 = `disease[role.shengbing].lv`（钳 1..4）。

    ⚠ `role.shengbing` 存的是**疾病 id**，不是病级 ——
      直接当病级会把 id=4（疮 lv2）误算成 4 级。
    """
    sid = role.get("shengbing")
    if not isinstance(sid, (int, float)) or isinstance(sid, bool) or sid <= 0:
        return 0
    spec = _role_event_disease().get(int(sid))
    if isinstance(spec, dict):
        lv = spec.get("lv")
        if isinstance(lv, (int, float)) and not isinstance(lv, bool):
            return max(1, min(4, int(lv)))
    return 0


# 原版 UserInfoManager.money 的上下限来自 tables/cd_user_field__field.json：
#   min = -2100000000（**允许负债**，国库亏空是原版玩法的一部分）。
# 重建版此前一律 max(0, money-fee) 把负债钳成 0，等于凭空填平赤字。
MONEY_MIN = -2100000000


def _spend(uim, amount):
    """从国库扣款，允许落到负债下限（原版口径）。"""
    if not isinstance(uim, dict) or not isinstance(amount, (int, float)):
        return
    cur = uim.get("money")
    if not isinstance(cur, (int, float)):
        return
    uim["money"] = max(MONEY_MIN, int(cur) - int(amount))


def _game_clock(state=None):
    """返回指定存档的游戏年月。无法读取时返回空键，不以墙钟造新额度。"""
    from core.clock import game_month_key
    if state is not None:
        return game_month_key(state)
    try:
        import save_store
        deep, _source = save_store.deep_state_from_store()
    except Exception:
        deep = None
    if deep is None:
        try:
            import make_brief
            deep, _source = make_brief.deep_state()
        except Exception:
            deep = None
    return game_month_key(deep)


def _entry_clock(entry):
    """账簿行归属的游戏月。没有明确游戏年月的旧行不参与额度计算。"""
    intent = entry.get("intent") or {}
    month = intent.get("_game_clock")
    return month if isinstance(month, str) else ""


def stamp_quota_intent(intent, state, slot=None):
    """在执行前绑定年月、朝代、存档和经办真人，避免动作推进时间后错月。"""
    if not isinstance(intent, dict):
        return intent
    from core.clock import game_month_key
    intent["_game_clock"] = game_month_key(state)
    identity = quota_identity(intent.get("agent"), state)
    if identity:
        intent["_actor_role"] = identity
    scope = slot if slot is not None else _quota_scope(state)
    if scope:
        intent["_save_slot"] = scope
    else:
        intent.pop("_save_slot", None)
    intent["_dynasty"] = list(dynasty_key(state))
    return intent


def _monthly_rows(state=None, month=None, scope=None):
    """列出成功执行的本朝、本档、本游戏月动作，含当前批次未写账行。"""
    month = _game_clock(state) if month is None else month
    scope = _quota_scope(state) if scope is None else scope
    dynasty = list(dynasty_key(state)) if state is not None else None
    rows = list(_QUOTA_BATCH.get())
    if os.path.exists(JOURNAL):
        try:
            with open(JOURNAL, encoding="utf-8", errors="ignore") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        rows.append(json.loads(line))
                    except (ValueError, TypeError):
                        continue
        except OSError:
            pass
    for row in rows:
        if not isinstance(row, dict) or row.get("op") in ("rebase", "rollback", "reject"):
            continue
        intent = row.get("intent") or {}
        if not isinstance(intent, dict) or not month or _entry_clock(row) != month:
            continue
        row_scope = intent.get("_save_slot") or row.get("slot")
        # 旧账行没有存档章，沿用历史行为纳入当前活动账。新账行带章后严格隔离。
        if scope and row_scope and row_scope != scope:
            continue
        row_dynasty = intent.get("_dynasty")
        if dynasty is not None and row_dynasty and row_dynasty != dynasty:
            continue
        yield row, intent


def _monthly_used(agent, target, field, state=None, scope=None):
    """同一真人、目标、动作的游戏月额度，职务别名共享账目。"""
    if state is None:
        try:
            import save_store
            slot = scope or _QUOTA_SCOPE.get() or save_store.active_slot()
            doc = save_store.load(slot) if slot else None
            if doc:
                state = save_store.sd.decode_state(doc["arch"][save_store.data_key_of(doc["arch"])])
                scope = scope or slot
        except Exception:
            state = None
    month = _game_clock(state)
    identity = quota_identity(agent, state)
    scope = scope if scope is not None else _quota_scope(state)
    used = 0
    for entry, intent in _monthly_rows(state, month, scope):
        actor = intent.get("_actor_role") or quota_identity(entry.get("agent"), state)
        delta = _num(intent.get("delta", 0))
        if (actor == identity and _num(intent.get("target_role")) == _num(target)
                and intent.get("action") == field
                and isinstance(delta, (int, float)) and not isinstance(delta, bool)
                and math.isfinite(delta)):
            used += abs(delta)
    return used


def quota_identity(agent, state=None):
    """职务入口与真人入口共用月额，新账记住当时的任职者以免调任后转嫁。"""
    if isinstance(agent, str) and agent in PERMISSIONS and state is not None:
        import agents
        holder = agents.holder_of(state, agents.office_of(agent), agents.role_type_of(agent))
        if holder and holder.get("id") is not None:
            return f"role:{holder['id']}"
    return canonical_agent(agent, state)


def track_quota_intent(intent, state):
    """将本批已成功应用的动作加入事务额度视图。意图须在执行前盖章。"""
    if not isinstance(intent, dict):
        return
    batch = _QUOTA_BATCH.get()
    if isinstance(batch, list):
        batch.append({"op": intent.get("action"), "agent": intent.get("agent"),
                      "slot": intent.get("_save_slot"), "intent": dict(intent)})


def harem_monthly_usage(state, scope=None):
    """当前游戏月已侍寝及已调位分的妃嫔 id，用于宫籍呈现与校验共口径。"""
    linxing, adjust_rank = set(), set()
    for _row, intent in _monthly_rows(state, scope=scope):
        try:
            target = int(intent.get("target_role"))
        except (TypeError, ValueError):
            continue
        if intent.get("action") == "linxing":
            linxing.add(target)
        elif intent.get("action") == "adjust_rank":
            adjust_rank.add(target)
    return {"linxing": linxing, "adjust_rank": adjust_rank}


def _chufa_done_this_month(target, state=None):
    """同一目标本游戏月已有弹劾处置奏请。"""
    return any(intent.get("action") == "chufa_case"
               and _num(intent.get("target_role")) == _num(target)
               for _entry, intent in _monthly_rows(state))


def _journal_rows():
    """世界账簿逐行读取。"""
    if not os.path.exists(JOURNAL):
        return
    with open(JOURNAL, encoding="utf-8", errors="ignore") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except (ValueError, TypeError):
                continue
            yield entry


def _same_month(t, intent=None, state=None):
    """只有带有效游戏年月的账行才可参与本朝月度限制。"""
    current = _game_clock(state)
    return bool(current) and isinstance(intent, dict) and _entry_clock({"intent": intent}) == current


def _daily_used(agent, target, action, day=None, state=None):
    """同一目标本游戏月内是否已办，临幸不按经办人与职务别名拆额。"""
    return any(_num(intent.get("target_role")) == _num(target)
               and intent.get("action") == action
               for _entry, intent in _monthly_rows(state))


def _salary_done_this_month(office, state=None):
    """同一官职本游戏月已调过俸。"""
    return any(intent.get("action") == "adjust_salary" and intent.get("office") == office
               for _entry, intent in _monthly_rows(state))


def _tax_done_this_month(state=None):
    """国税本游戏月已调过一次。"""
    return any(intent.get("action") == "adjust_tax" for _entry, intent in _monthly_rows(state))


def _faction_done_this_month(op, target_role=None, faction=None, state=None):
    """派系差事月度闸：同差事同人或同差事同派一月一遣。"""
    fidx = FACTION_NAMES.index(faction) if faction in FACTION_NAMES else None
    for _entry, intent in _monthly_rows(state):
        if intent.get("action") != "faction_action" or intent.get("op") != op:
            continue
        if target_role is not None and _num(intent.get("target_role")) == _num(target_role):
            return True
        if faction is not None and (intent.get("派系") == faction or intent.get("paixi_index") == fidx):
            return True
    return False


def _rank_done_this_month(target, state=None):
    """同一妃嫔本游戏月已晋降过位分。"""
    return any(intent.get("action") == "adjust_rank"
               and _num(intent.get("target_role")) == _num(target)
               for _entry, intent in _monthly_rows(state))


def _count_this_month(action, state=None):
    """某动作本游戏月已办次数。"""
    return sum(1 for _entry, intent in _monthly_rows(state)
               if intent.get("action") == action)

def _num(v):
    """LLM 输出数字归一: 数字字符串 → int(整值)或 float;bool/其余原样。
    真机实证: LLM 常输出 target_role:"4"/delta:"10",守门拿 4=="4" 比对会误杀合法意图。"""
    if isinstance(v, str):
        try:
            f = float(v.strip())
            return int(f) if f.is_integer() else f
        except ValueError:
            return v
    return v


def _city_int(v, default=0):
    """西市与驿馆字段的有限整数读取。"""
    if isinstance(v, bool):
        return default
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if math.isfinite(v) else default
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except (TypeError, ValueError):
            return default
        return int(f) if math.isfinite(f) else default
    return default


def _yiguan_status(state):
    """返回与原版 ``yizhan_zm_cool`` 同口径的驿馆状态。"""
    uim = (state or {}).get("UserInfoManager") or {}
    huihe = max(0, _city_int(uim.get("huihe"), 0))
    last = _city_int(uim.get("yizhan_zm_huihe"), -1)
    next_at = last + 12 if last >= 0 else huihe
    cooldown = max(0, next_at - huihe) if last >= 0 else 0
    return {"ready": cooldown == 0, "cooldown": cooldown,
            "next_at": next_at, "huihe": huihe, "last": last}

def agent_active(agent, state):
    """官职绑定类智能体的存活校验: 任职者查无((职类,guanzhi) 二元组口径;写回 0=罢免/死亡离档)→停权。
    未绑定官职(史官等)恒活。state 即 validate 收到的解码存档,同一形状。"""
    import agents
    if agent not in PERMISSIONS:
        role = actor_role(agent, state)
        if role is None:
            return False, "该人物已离场，现时名册中查无此人"
        return True, ""
    office = agents.office_of(agent)
    if office is None:
        return True, ""
    if agents.holder_of(state, office, agents.role_type_of(agent)) is None:
        return False, f"该身份绑定的官职(id={office})现已空缺,已停权(被罢免或未任命);陛下在游戏内任命其人后即恢复"
    return True, ""

def _in_office_chaochen(state):
    return [r for r in ((state.get("roleManagr") or {}).get("dataMap") or [])
            if isinstance(r, dict) and r.get("type") == 1 and r.get("guanzhi") and r.get("name")]

def _find_role(state, target):
    for i, r in enumerate(((state.get("roleManagr") or {}).get("dataMap") or [])):
        if isinstance(r, dict) and r.get("id") == target:
            return i, r
    return None, None

def _office_name(office):
    import agents
    return agents._office_names().get(office) or str(office)

def _validate_chufa(intent, state):
    verdict = intent.get("verdict")
    if verdict not in CHUFU_VERDICTS:
        return False, f"处置方式五选一({'/'.join(CHUFU_VERDICTS)}),收到「{verdict}」不在其列"
    level = _num(intent.get("level"))
    if verdict in _NEED_LEVEL:
        if isinstance(level, bool) or not isinstance(level, int) or not (1 <= level <= 5):
            return False, f"{verdict} 须带罪名等级 level 1-5(1 轻 5 重),请补上"
    elif level is not None:
        return False, f"{verdict} 不带罪名等级 level(只有从轻发落/严重处罚才带)"
    pun = intent.get("刑")
    if pun is not None and pun not in CHUFU_PUNISH:
        return False, f"刑名须为 {'/'.join(CHUFU_PUNISH)} 之一,收到「{pun}」"
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是角色 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    if role.get("type") != 1 or not role.get("guanzhi"):
        return False, "弹劾对象须是在职朝臣(此人不在朝为官)"
    if _chufa_done_this_month(target, state=state):
        return False, "此案本月已具奏(一案一奏):候陛下圣裁后,下月可再具本"
    # 主谋派系=告发者(御史中丞)所隶派系;paixi 须是 0/1/2 三家之一,其余值(无派系/异常)不连坐
    import agents
    yushi_holder = agents.holder_of(state, 29, 1)
    pfid = yushi_holder.get("paixi") if isinstance(yushi_holder, dict) else None
    if pfid not in (0, 1, 2):
        pfid = None
    faction = [r for r in _in_office_chaochen(state)
               if pfid is not None and r.get("paixi") == pfid and r.get("id") != target]
    # 代价表（原版 `ShiliEvent.handleEvent_chufa(mode)`，逐分支核实）：
    #   g = 主谋派系成员忠诚Δ（makePaxi）  c = 目标派系成员忠诚Δ（targetPaixi）
    #   h = 全体官员忠诚Δ（lv4 专用）；皇威 s
    #   · 压下：s=-200, g=-10, c=+10
    #   · 从轻发落(a=-1)：lv5 → s=indexRandom(20)，**不动派系**；
    #                    lv1~4 → s=-10*lv, g=+lv, c=-lv（**不翻转**）
    #   · 严重处罚(a=+1)：s=-10*lv, g=+lv, c=-lv；lv4 加 h=-3（全体，**含被罚本人**）；
    #                    lv1/2 翻转成 g=-lv, c=+lv
    # ⚠ 原版这些 Δ 全部落在**派系成员**（changeMembersZhongchengdu），
    #   被罚目标**本人**的忠诚在该函数里从不改；此前把「目标忠诚」落到个人是错的。
    import random
    hw = gc = cc = allc = 0
    guide = ""
    if verdict == "压下":
        hw, gc, cc = -200, -10, 10
        guide = "弹章压下,御史所奏不入档"
    elif verdict == "收监调查":
        guide = "游戏内收监调查: 遣随从查案(随从能力≥80 定罪/≥60 无果/<60 失败),或坐实、或另有隐情"
    elif verdict == "从轻发落":
        if level == 5:
            hw = random.randint(0, 19)      # 宽赦大罪,圣威反涨（区间随机，不动派系）
            guide = "从轻发落,薄惩示宽（重罪宽赦,圣威反涨）"
        else:
            hw = -10 * level
            gc, cc = level, -level          # 主谋 +lv / 目标 -lv（不翻转）
            guide = "从轻发落,薄惩示宽"
    elif verdict == "依法办理":
        hw = random.randint(0, 19)          # 原版 indexRandom(20)，非固定 +10
        guide = "依法办理,国法昭彰"
    else:   # 严重处罚
        hw = -10 * level
        if level in (1, 2):
            gc, cc = -level, level          # 轻罪重罚：派系方向反转
            guide = "严重处罚,以儆效尤（轻罪重罚,派系方向反转）"
        else:
            gc, cc = level, -level
            guide = "严重处罚,以儆效尤"
        if level == 4:
            allc = -3                       # 全体官员（含被罚本人）
        if pun:
            guide = f"游戏内处罚({pun}): 官员管理对该员行 {pun}" + ("(抄家可连坐属官)" if pun == "抄家" else "")
        else:
            guide = "游戏内官员管理对该员执行处罚"
    # 代价键名与落点对齐原版：两个「派系成员忠诚」+ 全员忠诚（都作用于派系/全员，不含目标本人）
    cost = {"皇威": hw, "主谋派系": gc, "目标派系": cc, "全体忠诚": allc}
    # 落账即带指引与代价(御笔浮层据此呈「御批后照此办理」与代价清单;同 delta/target_role 归一先例)
    intent["御批指引"] = guide
    intent["代价"] = {k: v for k, v in cost.items() if v}
    return True, {"index": idx, "verdict": verdict, "level": level, "cost": cost,
                  "faction_ids": [r["id"] for r in faction], "faction_name":
                      ("南山", "东海", "西湖")[pfid] if isinstance(pfid, int) and 0 <= pfid <= 2 else None,
                  "御批指引": guide}

def _validate_appoint(intent, state):
    office = _num(intent.get("office"))
    if isinstance(office, bool) or not isinstance(office, int):
        return False, "appoint 须带 office(官职 id,官册内)"
    import agents
    onames = agents._office_names()
    if office not in onames:
        return False, f"官职 id={office} 不在朝臣官册"
    if not office:
        return False, "不能任命为赋闲"
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是角色 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    if role.get("type") != 1:
        return False, "只能荐任朝臣(此人不是朝臣身份)"
    holder = agents.holder_of(state, office, 1)
    if holder is not None:
        return False, f"该职已有现任({holder.get('name')}):须先罢其职才能荐任;可在游戏内先免后任"
    guide = f"游戏内官员管理: 任命 {role.get('name')} 为 {onames[office]}" + \
            (f"(由 {_office_name(role.get('guanzhi'))} 改任,原职随之为空)" if role.get("guanzhi") else "(起复赋闲之身)")
    intent["office_name"] = onames[office]
    intent["御批指引"] = guide
    return True, {"index": idx, "御批指引": guide, "office": office, "office_name": onames[office]}

def _validate_dismiss(intent, state):
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是角色 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    if not role.get("guanzhi"):
        return False, f"{role.get('name')}已是赋闲之身,无可再罢"
    guide = f"游戏内官员管理: 罢免 {role.get('name')}({_office_name(role.get('guanzhi'))})"
    intent["御批指引"] = guide
    return True, {"index": idx, "御批指引": guide}

# ---- 朝廷之外三政(2026-09-22): 调俸禄/调国税/派系差事 ----

def _tier_name(pct):
    """俸档百分比 -> 档名(给陛下的白话): -50→减五成俸 0→常俸 +20→加二成俸"""
    if not pct:
        return "常俸"
    ch = abs(pct) / 10.0
    cn = {0.5: "半", 1: "一", 2: "二", 5: "五"}.get(ch) or ("%g" % ch)
    return ("加" if pct > 0 else "减") + cn + "成俸"

def _salary_tier_of(state, office):
    """官职现行俸档: 俸囊条目键"3",无条目/无"3"键一律缺省 4(常俸)——与游戏口径一致"""
    for e in (((state.get("storageData") or {}).get("saveData") or {}).get("14") or {}).values():
        if isinstance(e, dict) and e.get("1") == office:
            t = e.get("3")
            return t if isinstance(t, int) and not isinstance(t, bool) else _SALARY_DEFAULT_TIER
    return _SALARY_DEFAULT_TIER

def _validate_salary(intent, state):
    level = _num(intent.get("level"))
    if isinstance(level, bool) or not isinstance(level, int) or not (0 <= level <= 8):
        return False, "调俸禄须带 level(俸禄九档 0-8: 0=减半俸,4=常俸,8=加倍半俸)"
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是角色 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    if role.get("type") != 1 or not role.get("guanzhi"):
        return False, "调俸对象须是在职朝臣(此人不在朝为官)"
    office = role.get("guanzhi")
    if _salary_done_this_month(office, state=state):
        return False, "此职本月已调俸(一职一月一调);候陛下圣裁后,下月可再具本"
    cur = _salary_tier_of(state, office)
    if level == cur:
        return False, f"此职已是此档({_tier_name((SALARY_TIERS.get(cur) or {}).get('percent'))}),无须再调"
    new_pct = (SALARY_TIERS.get(level) or {}).get("percent")
    cur_pct = (SALARY_TIERS.get(cur) or {}).get("percent")
    if new_pct is None or cur_pct is None:
        return False, "俸禄档位底表缺此档,无从核价;请核对档位再具本"
    base = (_OFFICER_TABLE.get(office) or {}).get("gongzi") or 0
    holders = [r for r in _in_office_chaochen(state) if r.get("guanzhi") == office]
    cost = int(round(base * (new_pct - cur_pct) / 100.0)) * max(len(holders), 1)
    oname = _office_name(office)
    intent["office"] = office
    intent["office_name"] = oname
    intent["new_tier"] = level
    intent["档名"] = _tier_name(new_pct)
    intent["代价"] = {"月俸增减两": cost}
    return True, {"index": idx, "office": office, "office_name": oname,
                  "cur_tier": cur, "new_tier": level, "代价": intent["代价"]}

def _validate_tax(intent, state):
    level = _num(intent.get("level"))
    if isinstance(level, bool) or not isinstance(level, int) or not (0 <= level <= 4):
        return False, "调国税须带 level(五档 0-4: 0=免税5% 1=减征10% 2=普通15% 3=多征20% 4=强征25%)"
    if _tax_done_this_month(state=state):
        return False, "国税一月一调,本月已具奏;候陛下圣裁后,下月可再具本"
    uim = state.get("UserInfoManager") or {}
    cur = uim.get("shuilv")
    cur = 2 if isinstance(cur, bool) or not isinstance(cur, int) else cur
    if level == cur:
        return False, f"国税已是此档({(TAX_TIERS.get(cur) or {}).get('name')}),无须再调"
    nt = TAX_TIERS.get(level) or {}
    ct = TAX_TIERS.get(cur) or {}
    intent["税档"] = f"{nt.get('name', '?')}({nt.get('value', '?')}%)"
    intent["new_tier"] = level
    intent["代价"] = {"税率%": (nt.get("value") or 0) - (ct.get("value") or 0)}
    return True, {"new_tier": level, "cur_tier": cur, "代价": intent["代价"]}

def _validate_faction(intent, state):
    op = intent.get("op")
    if op not in FACTION_OPS:
        return False, f"派系差事四选一({'/'.join(FACTION_OPS)}),收到「{op}」不在其列"
    if op in ("打压", "挑拨"):
        pi = _num(intent.get("paixi_index"))
        if isinstance(pi, bool) or not isinstance(pi, int) or not (0 <= pi <= 2):
            return False, "打压/挑拨须带派系序号 paixi_index(0=南山 1=东海 2=西湖)"
        fname = FACTION_NAMES[pi]
        if _faction_done_this_month(op, faction=fname, state=state):
            return False, "此差事本月已办(同派同差事一月一遣);候陛下圣裁后,下月可再具本"
        guide = f"游戏内派系界面: 对{fname}派行「{op}」(遣随从执行,成否随其能,月余自见分晓)"
        intent["派系"] = fname
        intent["御批指引"] = guide
        return True, {"op": op, "paixi_index": pi, "派系": fname, "御批指引": guide}
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "离间/谋害须带 target_role(角色 id)"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    pfid = role.get("paixi")
    if pfid not in (0, 1, 2):
        return False, "离间/谋害只能对派系中人(此人未入派)"
    fname = FACTION_NAMES[pfid]
    if _faction_done_this_month(op, target_role=target, state=state):
        return False, "此差事本月已办(同人同差事一月一遣);候陛下圣裁后,下月可再具本"
    guide = f"游戏内派系界面: 对{fname}派之{role.get('name')}行「{op}」(遣随从执行,成否随其能)"
    intent["派系"] = fname
    intent["御批指引"] = guide
    return True, {"op": op, "index": idx, "派系": fname, "御批指引": guide}

def _validate_rank(intent, state):
    """晋封/降位（原版 cd_positions__weiFen 口径）:
    晋位须宠爱达标(t.chongai >= weiFen[new].chongai)并扣册封费(money 字段,国库出);
    降位无门槛无费用;皇后(12)走立后大典,不在此路。"""
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是妃嫔 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍再具本"
    import harem
    if role.get("type") != 2 or role.get("weifen") == 12 or not harem.in_palace(role):
        return False, "位分晋降须是在册妃嫔，请先核对宫籍"
    new_wf = _num(intent.get("weifen"))
    if isinstance(new_wf, bool) or not isinstance(new_wf, int) or new_wf not in WEIFEN_TABLE:
        return False, f"weifen 须为位分档 0-{max(WEIFEN_TABLE)}"
    if new_wf >= 12:
        return False, "皇后之位须行立后大典(changQueen),不由此拟办"
    cur = role.get("weifen")
    if not isinstance(cur, int):
        return False, "此人档案缺位分数据,无法晋降"
    if new_wf == cur:
        wf_name = (WEIFEN_TABLE.get(cur) or {}).get("name") or str(cur)
        return False, f"此人已是{wf_name},无需再晋降"
    promote = new_wf > cur
    spec = WEIFEN_TABLE[new_wf]
    fee = 0
    if promote:
        need = spec.get("chongai") or 0
        have = role.get("chongai")
        if not isinstance(have, (int, float)) or have < need:
            wf_name = spec.get("name") or str(new_wf)
            return False, (f"宠爱未达晋封门槛: 封{wf_name}需宠爱 {need},"
                           f"此人现宠爱 {int(have or 0)};请先恩宠有加")
        fee = spec.get("money") or 0
        if fee:
            uim = state.get("UserInfoManager") or {}
            money = uim.get("money")
            if not isinstance(money, (int, float)) or money < fee:
                return False, (f"国库不足备册封之礼: 册封{spec.get('name')}需银 {fee//10000} 万两,"
                               f"国库现银仅约 {int((money or 0)/10000)} 万两")
    if _rank_done_this_month(target, state=state):
        return False, "此妃本月已晋降过位分(一妃一月一晋降);下月再议"
    old_name = (WEIFEN_TABLE.get(cur) or {}).get("name") or str(cur)
    new_name = spec.get("name") or str(new_wf)
    # 册封诏书(原版 zouzhe 模板: {0}=名 {1}=位分名)——放进御批指引,朱批后照此行礼
    zouzhe = ""
    if promote and spec.get("zouzhe"):
        try:
            zouzhe = spec["zouzhe"][0].format(role.get("name"), new_name)
        except Exception:
            zouzhe = ""
    if promote:
        guide = (f"晋 {role.get('name')} 为{new_name}" +
                 (f",册封费 {fee//10000} 万两已扣国库" if fee else ",该档无册封费"))
    else:
        guide = f"降 {role.get('name')} 为{new_name}(原{old_name})"
    intent["御批指引"] = guide
    if zouzhe:
        intent["诏书"] = zouzhe
    return True, {"index": idx, "new_weifen": new_wf, "fee": fee,
                  "promote": promote, "御批指引": guide,
                  "诏书": zouzhe, "位分名": new_name}

def _caimai_inventory(state):
    """西市仓库：读原版 76/77 两类存档行，缺省容量为一级 20 格。"""
    storage = state.get("storageData") or {}
    save_data = storage.get("saveData") or {}
    goods_rows = save_data.get("76") or {}
    warehouse_rows = save_data.get("77") or {}
    warehouse = next((row for row in warehouse_rows.values()
                      if isinstance(row, dict)), {}) if isinstance(warehouse_rows, dict) else {}
    level = _city_int(warehouse.get("1"), 1)
    if level < 1:
        level = 1
    spec = CAIMAI_WAREHOUSES.get(level) or CAIMAI_WAREHOUSES[1]
    capacity = int(spec.get("rongliang") or 20)
    items = {}
    used = 0
    if isinstance(goods_rows, dict):
        for row in goods_rows.values():
            if not isinstance(row, dict):
                continue
            goods_id = _city_int(row.get("1"), -1)
            quantity = max(0, _city_int(row.get("2"), 0))
            if goods_id in CAIMAI_GOODS:
                items[goods_id] = quantity
                used += quantity
    return {"level": level, "capacity": capacity, "used": used,
            "items": items}


def _validate_caipan(intent, state):
    """西市采买：校验货品、国库与原版货仓容量后入库。"""
    gid = _num(intent.get("goods_id"))
    if isinstance(gid, bool) or not isinstance(gid, int) or gid not in CAIMAI_GOODS:
        return False, f"goods_id 须为货品 id({','.join(str(k)+str((CAIMAI_GOODS[k] or {}).get('name','')) for k in sorted(CAIMAI_GOODS))})"
    count = _num(intent.get("count"))
    if isinstance(count, bool) or not isinstance(count, int) or not (1 <= count <= 99):
        return False, "count 件数须为 1-99 的整数"
    spec = CAIMAI_GOODS[gid]
    total = int((spec.get("cost") or 0)) * count
    uim = state.get("UserInfoManager") or {}
    money = uim.get("money")
    if not isinstance(money, (int, float)) or money < total:
        return False, (f"银两不足,杂买务已返回皇宫: {spec.get('name')}×{count} 需银 {total} 两,"
                       f"国库现银仅约 {int((money or 0))} 两")
    warehouse = _caimai_inventory(state)
    remaining = warehouse["capacity"] - warehouse["used"]
    if count > remaining:
        return False, (f"西市货仓余量不足: 尚余 {max(0, remaining)} 格,"
                       f"{spec.get('name')}×{count} 无法入库")
    guide = f"杂买务赴西市购{spec.get('name')}×{count},耗银 {total} 两,货入内库"
    intent["御批指引"] = guide
    return True, {"goods_id": gid, "goods_name": spec.get("name"),
                  "count": count, "total": total, "仓库": warehouse,
                  "御批指引": guide}

def _validate_intel(intent, state):
    """驿馆每十二个游戏回合迎来一位外域学者，收入随从府。"""
    sex = _num(intent.get("sex", 0))
    if isinstance(sex, bool) or sex not in (0, 1):
        return False, "sex 须为 0（士子）或 1（女学者）"
    uim = state.get("UserInfoManager") or {}
    status = _yiguan_status(state)
    huihe = status["huihe"]
    if not status["ready"]:
        return False, f"驿馆下一位外域学者还需 {status['cooldown']} 个游戏回合"
    label = "女学者" if sex == 1 else "士子"
    guide = f"驿馆接纳一位外域{label}，由御笔准奏后入随从府；不耗银两"
    intent["御批指引"] = guide
    return True, {"sex": sex, "huihe": huihe, "next_at": status["next_at"] if status["last"] >= 0 else huihe + 12,
                  "御批指引": guide}


def _validate_linxing(intent, state):
    """临幸(原版 linxing 口径): 对象须是在册妃嫔或已流牌美人;
    结算在 apply 阶段定(快乐+8~13,宠爱+5,体力+20,健康-0..2),这里只校验目标合法。
    一妃一月一幸(按游戏月限频;原版是 no_linxing_huihe 同回合闸,重建版放宽到月)。"""
    target = _num(intent.get("target_role"))
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles)
                if isinstance(r, dict) and r.get("id") == target), None)
    if idx is None:
        return False, f"目标不存在: 名册中查无此人(id={target})"
    role = roles[idx]
    import harem
    reason = harem.companionship_reason(role)
    if reason:
        return False, f"{role.get('name') or '此人'}：{reason}"
    # 一妃一月一幸（原版 linxing 闸 no_linxing_huihe 是「同回合不可再幸」；重建版按游戏月，
    # 比原版宽，但不再受墙钟跨零点影响）
    if _daily_used(intent.get("agent") or "taijian", target, "linxing", state=state):
        return False, f"{role.get('name')} 本月已侍寝,请下月再幸或换牌"
    return True, {"index": idx}


# 休憩类动作：原版由太监随侍经办；受「天色」限制（见 _validate_rest）。
_REST_GATES = {"xiuxi": "noStudyHuiHe", "shuiyitian": "noStudyHuiHe",
               "youyuan": "noYiHongYuanHuiHe"}

# ── 天色 / 回合（原版口径，逐条对齐 setDirTime 与 useTime）────────────────
# 原版 UserInfoManager.time = **第几个时段**（DataManager.timeData.time
#   = ["清晨","晌午","晚上","深夜"]），每次行动结束走 timelapse → setTime("") → time+1；
#   跨过 3 时 setDirTime 里 `time>3` 命中 → `time=0` 并推进月/年。
#   时钟本体、时段换算、体能→体力上限全在 timesys.py（原版实证见该模块 docstring）。
#   原版各处据此判天色：
#     time<2  → 白天（「深夜、晚上才能抵足而眠」据此拦）
#     time>=2 → 入夜（「夜深了」「我们该回宫了」）
#     time>0  → 今日已动过（宣政殿空无一人）
TURN_GATES = ("noShangChaouiHe", "noStudyHuiHe", "noYiHongYuanHuiHe")

# 一次行动消耗一个时辰（原版每个动作的收尾都是 timelapse() → setTime("")）。
# 只登记**真会推时间**的动作；御批指引类（_GUIDE_ONLY_ACTIONS）与纯查询不在此列。
# 睡一天单独走「过一天」语义（+4，必定跨天并触发月结），见 _charge_time。
TIME_COST = frozenset({
    "tuichao", "yizheng",            # 退朝/议政（原版实测：上朝目录只耗体力，不进时辰）
    "xiuxi", "shuiyitian", "youyuan",  # 养心殿休憩、圆明园游园
    "palace_study",                  # 藏书阁/习武场/琴音楼
    "linxing", "select_consort",     # 临幸、储秀裁定
    "gongcheng",                     # 攻城
    "chuzhen", "zhaomu_taiyi",       # 太医院
    "fanren_shifang", "fanren_chusi", "fanren_zhemo", "fanren_shouya",  # 天牢
})


def _time_of_day(uim):
    """天色：day / night。口径见 timesys（time>=2 入夜）。"""
    import timesys
    return "night" if timesys.is_night(uim) else "day"


def clear_turn_gates(state):
    """把三道上朝回合闸清 0。

    原版这三道闸由近臣性格之事(xinggeFunc)清；重建版没有那条玩法，
    故在**天色为白天(time<2)** 时视为「新的一天」，顺手清闸——
    严格按原版，time 跨天已归 0，这也是最贴近的解禁时机。
    返回被清掉的标记名列表。

    ⚠ 只有「还没上过朝」才清：上朝本身也会推一个时辰，若 time 回到 <2
      （清晨/晌午）而不判 noShangChaouiHe，刚上完朝就会把自己的闸抹掉。
    """
    uim = (state or {}).get("UserInfoManager")
    if not isinstance(uim, dict):
        return []                       # 不 setdefault：否则后续写入会落到孤儿 dict
    if (uim.get("noShangChaouiHe") or 0) == 1:
        return []                       # 今日已临朝，闸保持
    if _time_of_day(uim) != "day":
        return []
    cleared = []
    for g in TURN_GATES:
        if (uim.get(g) or 0) == 1:
            uim[g] = 0
            cleared.append(g)
    # 自愈：清掉早先版本残留的内部键
    for k in ("_turn_seq", "noStudyHuiHe_day", "noYiHongYuanHuiHe_day"):
        uim.pop(k, None)
    return cleared


def _validate_rest(intent, state):
    """养心殿休息/睡一天 与 圆明园游园。原版天色口径：
    time<2 白天，time>=3 夜深（「夜已深了，我们该回宫了」），2 为傍晚。
    上朝后当回合另受 noStudyHuiHe / noYiHongYuanHuiHe 限制（原版 xinggeEvent 置 1）。"""
    op = intent.get("action")
    uim = state.get("UserInfoManager") or {}
    gate = _REST_GATES.get(op)
    if gate and (uim.get(gate) or 0) == 1:
        why = "游园" if gate == "noYiHongYuanHuiHe" else "休息"
        return False, (f"方才临朝，当回合不宜{why}（原版近臣性格之事办毕或次日再办）")
    tili, tmax = uim.get("tili"), uim.get("tiliMax")
    if op != "shuiyitian" and isinstance(tili, (int, float)) and isinstance(tmax, (int, float)) and tili >= tmax:
        return False, f"体力已满（{int(tili)}/{int(tmax)}），无须再{('游园' if op == 'youyuan' else '休息')}"
    intent["御批指引"] = {"xiuxi": "殿内休息", "shuiyitian": "睡上一整天",
                         "youyuan": "圆明园游园"}.get(op, "休憩")
    return True, {}


def _apply_rest(intent, state, info):
    """原版分两条路：殿内休息/游园走 timelapse(+1)；睡一天走 restOneDay(+4 跨月)。
    实测月结（tools/replica/phase5/TURN_COURT_RUNTIME_FINDINGS.md 表26-38）：
    睡一天跨月恰 money-11、tili+20、jiankang+20、time 归 0、month/huihe+1；
    money-11 是原版 monthUpdate 自动扣的宫费，不由重建版重复。"""
    uim = state.setdefault("UserInfoManager", {})
    op = intent.get("action")
    if op == "shuiyitian":
        cur = uim.get("tili"); tmax = uim.get("tiliMax")
        if isinstance(cur, (int, float)):
            cap = tmax if isinstance(tmax, (int, float)) else 110
            uim["tili"] = min(cap, cur + 20)
        j = uim.get("jiankang")
        if isinstance(j, (int, float)):
            uim["jiankang"] = _clamp(j + 20, 0, 100)
        intent["结算"] = {"体力": "+20", "健康": "+20", "跨月": "过一天+4时辰，已入下月",
                         "月结": "原版 restOneDay→setTime(过一天)→monthUpdate（宫费 money-11 等由 timesys.advance_month 收尾）"}
        return info
    gain = {"xiuxi": 15, "youyuan": 10}.get(op, 10)
    cur = uim.get("tili")
    tmax = uim.get("tiliMax")
    if isinstance(cur, (int, float)):
        cap = tmax if isinstance(tmax, (int, float)) else 100
        uim["tili"] = min(cap, cur + gain)
    joy = {"xiuxi": 3, "youyuan": 6}.get(op, 3)
    k = uim.get("kuaile")
    if isinstance(k, (int, float)):
        uim["kuaile"] = _clamp(k + joy, 0, 100)
    intent["结算"] = {"体力": f"+{gain}", "快乐": f"+{joy}"}
    return info


def validate(intent, state):
    """校验一个意图能不能办。返回 `(ok, info|为什么不行)`。

    结构说明（2026-11-15 物理拆分）：本函数只留**三道门**，具体校验交给 `VALIDATORS`。

        1. 准奏预留（REQUIRE_APPROVAL）—— 不是无权，是现阶段不自动办
        2. 权限表（PERMISSIONS）
        3. 在职（agent_active）—— 所有登记动作一视同仁，不再逐个写一遍

    剩下两种"没有专属校验器"的情况走兜底：
    `zongren` 是纯指引（只填 `御批指引`），其余落到 `_validate_role_attr`（通用属性写回）。
    """
    if not isinstance(intent, dict) or not isinstance(intent.get("action"), str):
        return False, "意图须含有效动作名称"
    action = intent.get("action")
    agent = intent.get("agent")
    if action in REQUIRE_APPROVAL:
        return False, f"动作 {action} 需玩家准奏, 当前阶段不自动执行"
    # 未知动作先于权限判：否则"根本没这个动作"会被报成"你没这项权限"，
    # 查 bug 时会往权限表里找，白绕一圈。
    if action not in ACTIONS and action not in VALIDATORS and action != "zongren":
        return False, f"未知动作 {action}"
    if action not in permissions_for(agent, state):
        return False, f"无权执行 {action}: 你的身份({agent})没有这项权限,请改用你有权做的事项"
    intent["agent"] = agent = canonical_agent(agent, state)
    alive, why = agent_active(agent, state)
    if not alive:
        return False, why
    if action == "zongren":  # 宗人府议事=纯指引,无独立校验
        intent["御批指引"] = f"宗人府议「{intent.get('op','皇嗣')}」之事"
        return True, {}
    fn = VALIDATORS.get(action)
    if fn is not None:
        return fn(intent, state)
    return _validate_role_attr(intent, state)


def _validate_role_attr(intent, state):
    """通用属性写回路的校验（`adjust_*` 那一族）。"""
    spec = ACTIONS[intent["action"]]
    delta = _num(intent.get("delta"))
    target = _num(intent.get("target_role"))
    # 归一后写回: apply/journal/月度记账全用同一口径,不会 journal 存串、记账比对丢
    intent["delta"], intent["target_role"] = delta, target
    if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not math.isfinite(delta) or delta == 0:
        return False, "delta 必须为有限非零数值"
    if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) or not float(target).is_integer():
        return False, "target_role 必须是有效人物编号"
    target = int(target)
    intent["target_role"] = target
    if abs(delta) > spec["max"]:
        return False, f"单次超限: {spec['desc']}一次至多改 {spec['max']} 点,本次要改 {delta} 点;请调小幅度"
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles)
                if isinstance(r, dict) and not isinstance(r.get("id"), bool)
                and str(r.get("id", "")).lstrip("-").isdigit()
                and int(r["id"]) == target and role_present(r)), None)
    if idx is None:
        return False, f"目标不存在: 名册中查无此人(id={target});请先核对名籍,再对名册内之人具本"
    role = roles[idx]
    field = spec["field"]
    if spec.get("is_list"):
        cur = role.get(field)
        raw_index = _num(intent.get("paixi_index", 0))
        if (isinstance(raw_index, bool) or not isinstance(raw_index, (int, float))
                or not math.isfinite(raw_index) or not float(raw_index).is_integer()):
            return False, "paixi_index 必须是有效的非负整数"
        pi = int(raw_index)
        if pi < 0 or not isinstance(cur, list) or pi >= len(cur):
            return False, f"字段 {field} 非列表或索引越界"
        intent["paixi_index"] = pi
        cur_value = cur[pi]
    else:
        if field not in role:
            return False, f"此人档案缺少{spec['desc']}数据"
        cur_value = role[field]
    if (isinstance(cur_value, bool) or not isinstance(cur_value, (int, float))
            or not math.isfinite(cur_value)):
        return False, f"此人{spec['desc']}数据无效，暂不可调整"
    new = cur_value + delta
    lo, hi = spec["range"]
    if not math.isfinite(new) or not (lo <= new <= hi):
        return False, f"越界: 此人{spec['desc']}将变为 {new},须保持在 {lo}~{hi} 之间;请调整幅度或方向"
    used = _monthly_used(intent.get("agent"), target, intent["action"], state=state)
    if used + abs(delta) > spec["max"] * 2:
        return False, (f"本月超限: 对此人{spec['desc']}本月已累计变动 {used} 点,"
                       f"月度上限 {spec['max'] * 2} 点;请下月再办或换人")
    return True, {"index": idx, "field": field, "new": new}

def _apply_chufa(intent, state, info):
    """按代价清单落档（对齐原版 `changeMembersZhongchengdu` 的落点）：

    · 皇威 → `UserInfoManager.huangwei`（钳 0 起）
    · 主谋派系 / 目标派系 → **各自派系成员**的忠诚（`paixi == 0/1/2` 匹配）
    · 全体忠诚（lv4）→ **全体在职官员**，且**含被罚本人**
    ⚠ 原版从不单独改「被罚目标本人」的忠诚 —— 除非被 lv4 的全员项扫到。
    """
    cost = info["cost"]
    uim = state.get("UserInfoManager")
    if isinstance(uim, dict) and isinstance(uim.get("huangwei"), (int, float)) and cost.get("皇威"):
        uim["huangwei"] = max(0, int(uim["huangwei"]) + cost["皇威"])
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    target = _num(intent.get("target_role"))
    g, c, allc = cost.get("主谋派系", 0), cost.get("目标派系", 0), cost.get("全体忠诚", 0)
    # 派系归属：主谋=告发御史所隶派系（faction_ids 即其成员）；目标=被弹劾者所隶派系
    _, tgt_role = _find_role(state, target)
    tgt_paixi = tgt_role.get("paixi") if isinstance(tgt_role, dict) else None
    for r in roles:
        if not isinstance(r, dict) or r.get("type") != 1 or not r.get("guanzhi"):
            continue
        if not isinstance(r.get("zhongcheng"), (int, float)):
            continue
        delta = 0
        if g and r.get("id") in info.get("faction_ids", []):
            delta += g
        if c and tgt_paixi is not None and r.get("paixi") == tgt_paixi:
            delta += c
        if allc:
            delta += allc
        if delta:
            r["zhongcheng"] = _clamp(int(r["zhongcheng"]) + delta, 0, 100)
    return info

def _apply_salary(intent, state, info):
    """落俸档: storageData 俸囊(saveData["14"],键"1"=官职,"3"=档)。
    已有条目改键"3";新职建条目须续 uidData["14"] 计数(与游戏 getSaveDataUId 同口径)。
    月忠诚倾向不在此落——游戏按俸档概率表月结自会兑。"""
    sd = state.setdefault("storageData", {})
    bag = sd.setdefault("saveData", {}).setdefault("14", {})
    office, tier = info["office"], info["new_tier"]
    entry = next((e for e in bag.values() if isinstance(e, dict) and e.get("1") == office), None)
    if entry is None:
        uids = sd.setdefault("uidData", {})
        uid = int(uids.get("14") or 0) + 1
        if str(uid) in bag:
            uid = len(bag) + 1
        bag[str(uid)] = {"1": office, "3": tier, "uid": uid}
        uids["14"] = uid
    else:
        entry["3"] = tier
    return info

def _apply_tax(intent, state, info):
    uim = state.get("UserInfoManager")
    if isinstance(uim, dict):
        uim["shuilv"] = info["new_tier"]
    return info

def _apply_rank(intent, state, info):
    """落位分: role.weifen = 新档;晋封扣国库册封费(原版 money 字段)。"""
    role = state["roleManagr"]["dataMap"][info["index"]]
    role["weifen"] = info["new_weifen"]
    if info.get("fee"):
        uim = state.get("UserInfoManager")
        if isinstance(uim, dict) and isinstance(uim.get("money"), (int, float)):
            _spend(uim, info["fee"])
    return info


# 皇嗣识别 —— 逐字复刻原版 `cd_roleAuthority__classic[10]`（`getJichengList` 的筛选源）：
#
#   states = [0, 60, 140]          ← 外层先按 state 过滤（三态之一）
#   types  = []                    ← 外层不按 type 过滤
#   factor = 4 组，**组间 OR、组内 AND**：
#     [0] jicheng==1 AND guishu==1  AND zhuangtai==废太子?  → 具体是
#         `jicheng 1 0, guishu 1 0, zhuangtai "废太子" 2, state 413 2`
#     [1] 同上但 guishu==-1
#     [2] type==50 AND shenfen==14 AND shouming>=1 AND state∉{10,20,80,11,160,413}
#     [3] type==50 AND shenfen==16 AND shouming>=1 AND state∉{10,20,80,11,160,413}
#   数组三元组语义：`[key, value, cmp]`，cmp：0 ==、1 >、-1 <、2 !=、3 >=、4 <=
#   再叠加 `getJichengList` 的 `sex === SEX_TYPE.MEN`（除非有 womanLiTaiZiEffect 卡）。
#
# ⚠ 关键：shenfen 行还要求 **type==50**。此前只查 shenfen 与 state，缺 type 闸与
#   states 闸（审查 B 的 P1-6）。
HUANG_SI_STATES = (0, 60, 140)
HUANG_SI_SHENFEN = (14, 16)
HUANG_SI_BAD_STATE = (10, 20, 80, 11, 160, 413)
HUANG_SI_TYPE = 50
SEX_MEN = 0


def _cmp(v, val, op):
    """原版 `isRoleAttrOrAndCompare` 的比较算子。"""
    if v is None:
        return False
    try:
        if op == 0:
            return v == val
        if op == 1:
            return v > val
        if op == -1:
            return v < val
        if op == 2:
            return v != val
        if op == 3:
            return v >= val
        if op == 4:
            return v <= val
    except TypeError:
        return False
    return False


def _is_huangsi(r):
    """是否皇嗣（可入继位名单）—— 复刻 classic[10] 的四组 OR。"""
    if not isinstance(r, dict):
        return False
    # 外层 states 闸
    if r.get("state") not in HUANG_SI_STATES and r.get("state") is not None:
        return False
    # 组 2 / 组 3
    for sf in HUANG_SI_SHENFEN:
        if (r.get("type") == HUANG_SI_TYPE and r.get("shenfen") == sf
                and _cmp(r.get("shouming"), 1, 3)
                and r.get("state") not in HUANG_SI_BAD_STATE):
            return True
    # 组 0 / 组 1（jicheng 行：已列入继承名单者）
    jc = r.get("jicheng")
    if jc == 1 and r.get("state") != 413 and r.get("guishu") in (1, -1):
        return True
    return False


def _huangsi_sex_ok(r):
    """`getJichengList` 的性别闸：须为男（SEX_TYPE.MEN=0）。无卡牌层时不做豁免。"""
    return r.get("sex") == SEX_MEN


def zongren_children(state):
    """allChild 与宗人府 classic[9] 的孙辈名册，保留全年龄和已立太子。"""
    roles = ((state or {}).get("roleManagr") or {}).get("dataMap") or []
    return [r for r in roles if role_present(r)
            and r.get("type") in (3, 7, 90, 150, 50, 51, 52, 53)
            and _cmp(_num(r.get("shouming")), 0, 1)
            and isinstance(r.get("id"), int) and not isinstance(r["id"], bool)
            and r["id"] >= 0]


def zeshi_teachers(state):
    """原版 getTeacherList 的闲官条件，兼顾旧档中已经授业的闲官。"""
    roles = ((state or {}).get("roleManagr") or {}).get("dataMap") or []
    occupied = set()
    for student in roles:
        if not role_present(student):
            continue
        teacher_id = _num(student.get("taifuId"))
        if isinstance(teacher_id, int) and not isinstance(teacher_id, bool):
            occupied.add(teacher_id)
    return [r for r in roles if role_present(r)
            and r.get("type") == 1 and not isinstance(r.get("type"), bool)
            and r.get("state") == 0 and not isinstance(r.get("state"), bool)
            and r.get("guanzhi") == 0 and not isinstance(r.get("guanzhi"), bool)
            and _cmp(_num(r.get("shouming")), 0, 1)
            and isinstance(r.get("id"), int) and not isinstance(r["id"], bool)
            and r["id"] >= 0 and r["id"] not in occupied]


def zeshi_reason(child, state=None):
    """原版太傅入口 cfg[2]，年龄无上限；七岁入学标记在御批时兼容补齐。"""
    if not isinstance(child, dict) or child.get("type") not in (3, 50, 90):
        return "此人不在宗人府太傅择师名册中"
    if not role_present(child) or not _cmp(_num(child.get("shouming")), 0, 1):
        return "此人已不在世，不能安排择师"
    if isinstance(child.get("state"), bool) or child.get("state") not in (0, 5, 140):
        return "此人现有差事或处置未结，暂不能更换老师"
    age = _num(child.get("age"))
    if isinstance(age, bool) or not isinstance(age, (int, float)) or not math.isfinite(age):
        return "年龄待核实，暂不能安排择师"
    if age < 7:
        return "未满七岁，未及择师"
    if state is not None:
        _, current = _find_role(state, _num(child.get("taifuId")))
        if role_present(current) and current.get("state") not in (0, 140):
            return "现任老师差事未结，须待其返回后更换"
    return ""


def _zongren_identity(role):
    """新拟办绑定当时的姓名、立绘及身份，御批时再次核对。"""
    return {key: role.get(key) for key in ("id", "name", "icon", "type", "shenfen")}


def _validate_lichu(intent, state):
    """立储 —— 原版 `HuangZiCreater.setTaiZi → createTaiZi`：
    太子 shenfen=8、isFuZheng=0、生母（皇后）遭际 +10~15。

    classic[10] 的孙辈与既有 jicheng 分支统一交由 _is_huangsi；
    getJichengList 再叠加男性门。新拟办绑定人物身份，已立本人拒绝重复册立。
    """
    t = _num(intent.get("target_role"))
    if isinstance(t, bool) or not isinstance(t, int) or t < 0:
        return False, "请选定宗室继承名册中的人选"
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    matches = [i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == t]
    if len(matches) != 1:
        return False, "宗室名籍已变，请重新读取名册"
    idx = matches[0]
    r = roles[idx]
    if isinstance(r.get("id"), bool):
        return False, "宗室名籍待核实，请重新读取名册"
    if r.get("shenfen") == 8:
        return False, "此人已立为太子"
    if not _is_huangsi(r) or not _huangsi_sex_ok(r):
        return False, "此人不在当前可立储的宗室继承名册中"
    # 已有太子且不是本人 → 原版须先废储（皇威>=500、皇威-200）方可再立
    cur = next((x for x in roles if isinstance(x, dict) and x.get("shenfen") == 8), None)
    if cur is not None and cur.get("id") != t:
        return False, (f"东宫已有人（{cur.get('name')}）；原版须先废储"
                       f"（皇威≥500 且皇威-200）方可再立")
    identity = _zongren_identity(r)
    if intent.get("target_name", r.get("name")) != r.get("name") or intent.get("_royal_target", identity) != identity:
        return False, "立储人选的姓名或身份已变，请重新拟办"
    intent["target_role"] = t
    intent["target_name"] = r.get("name")
    intent["_royal_target"] = identity
    intent["御批指引"] = f"立 {r.get('name')} 为太子（shenfen=8，原版 createTaiZi）"
    return True, {"index": idx}


def _apply_lichu(intent, state, info):
    """立储真落档：shenfen=8（太子）、isFuZheng=0，生母遭际 +10~15（原版 setTaiZi 环）。"""
    import random
    roles = state["roleManagr"]["dataMap"]
    r = roles[info["index"]]
    r["shenfen"] = 8
    uim = state.setdefault("UserInfoManager", {})
    uim["isFuZheng"] = 0
    teacher_id = _num(r.get("taifuId"))
    if type(teacher_id) is int and teacher_id >= 0:
        # createTaiZi → confirmTaiFu 会为现任老师重新授太子太傅职。
        matches = [row for row in roles if isinstance(row, dict) and row.get("id") == teacher_id]
        teacher = matches[0] if len(matches) == 1 else None
        if (role_present(teacher) and _cmp(_num(teacher.get("shouming")), 0, 1)
                and type(teacher.get("id")) is int and type(teacher.get("type")) is int
                and teacher["type"] == 1 and type(teacher.get("guanzhi")) is int
                and teacher["guanzhi"] in (0, 14, 15) and type(teacher.get("state")) is int
                and teacher["state"] in (0, 140)):
            teacher["guanzhi"] = 14
            teacher["_guanzhi_huihe"] = uim.get("huihe", 0)
    mother = r.get("mother") or r.get("muqin")
    if mother is not None:
        for m in roles:
            if isinstance(m, dict) and m.get("id") == mother:
                m["__zaoyu"] = int(m.get("__zaoyu") or 0) + random.randint(10, 15)
                break
    intent["结算"] = {"立储": r.get("name"), "shenfen": 8, "摄政": "关闭(isFuZheng=0)"}
    return info

def _apply_caipan(intent, state, info):
    """购买货品：扣库并增加 76 型货仓的实际库存。"""
    uim = state.get("UserInfoManager")
    if not isinstance(uim, dict) or not isinstance(uim.get("money"), (int, float)):
        raise ValueError("国库银两数据缺失,无法结算采买")
    storage = state.setdefault("storageData", {})
    if not isinstance(storage, dict):
        raise ValueError("货仓存档结构损坏,无法入库")
    save_data = storage.setdefault("saveData", {})
    if not isinstance(save_data, dict):
        raise ValueError("货仓存档结构损坏,无法入库")
    rows = save_data.setdefault("76", {})
    if not isinstance(rows, dict):
        raise ValueError("货仓存档结构损坏,无法入库")
    _spend(uim, info["total"])
    goods_id = info["goods_id"]
    row = next((value for value in rows.values()
                if isinstance(value, dict) and _num(value.get("1")) == goods_id), None)
    if row is None:
        uid_data = storage.get("uidData") if isinstance(storage.get("uidData"), dict) else {}
        uid = max((_city_int(key, 0) for key in rows), default=0) + 1
        uid = max(uid, _city_int(uid_data.get("76"), 0) + 1)
        row = {"uid": uid, "1": goods_id, "2": 0, "3": 0,
               "4": 0, "5": 0, "6": 0, "7": 0}
        rows[str(uid)] = row
        storage.setdefault("uidData", {})["76"] = uid
    old_count = max(0, _city_int(row.get("2"), 0))
    old_avg = max(0, _city_int(row.get("7"), 0))
    row["2"] = old_count + info["count"]
    row["7"] = math.ceil((old_count * old_avg + info["total"]) / row["2"])
    xs = state.setdefault("xiShiData", {})
    if isinstance(xs, dict):
        recs = xs.setdefault("records", [])
        if isinstance(recs, list):
            recs.append({"goods_id": goods_id, "name": info["goods_name"],
                         "count": info["count"], "cost": info["total"],
                         "t": time.time(), "by": "杂买务"})
    intent["结算"] = {"采买": f"{info['goods_name']}×{info['count']}",
                     "实付": info["total"], "入库": row["2"]}
    return info

def _apply_intel(intent, state, info):
    """生成一位西域来客，记录驿馆来源与游戏回合冷却。"""
    import rolegen
    creator = rolegen.Creator(state)
    role = creator.follower(sex=info["sex"], culture=2)
    if not isinstance(role, dict) or not role.get("id") or not role.get("name"):
        raise ValueError("驿馆来客未能入册")
    role["from"] = 42
    role["jianjie_id"] = 0
    uim = state.setdefault("UserInfoManager", {})
    uim["yizhan_zm_huihe"] = info["huihe"]
    label = "女学者" if role.get("sex") == 1 else "士子"
    role["jianjie"] = f"通过驿馆前来交流学习中原文化的外域{label}"
    intent["结算"] = {"驿馆来客": role["name"],
                     "身份": label,
                     "随从府": "已收入", "人物编号": role["id"],
                     "下次来客": info["next_at"]}
    return {**info, "sex": role.get("sex"), "visitor": role}

# ============================================================
# 场合动作（全部对齐原版：二级界面 → 朱批 → 真写档）
# ============================================================

def _find_country(state, cid):
    """shiLiMap 是 list；按 id 或名找外藩"""
    for c in (state.get("shiLiMap") or []):
        if isinstance(c, dict) and (c.get("id") == cid or c.get("name") == cid):
            return c
    return None


def _relation_pair(country, other_id):
    """读取国家 `_guanxi` 中指向 other_id 的一槽。

    原版 `_guanxi` 是按下标存放的数组：`_guanxi[对方国家id] = [关系, 好感]`。
    旧重建版曾把唯一关系固定写到 `[0]`，因此只对明确只有一槽的旧档做兼容读；
    新写入始终进入真实国家下标，绝不继续覆盖 `[0]`。
    """
    if not isinstance(country, dict) or "_guanxi" not in country:
        return "missing", None
    gx = country.get("_guanxi")
    if isinstance(gx, list):
        if type(other_id) is int and 0 <= other_id < len(gx):
            pair = gx[other_id]
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                return "found", pair
            if pair not in (None, []):
                return "invalid", None
        # 兼容旧版只写了一个槽位、且把目标关系放在 [0] 的存档。
        if len(gx) == 1 and other_id != 0:
            pair = gx[0]
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                return "found", pair
            if pair not in (None, []):
                return "invalid", None
        return "missing", None
    if isinstance(gx, dict):
        string_key = str(other_id)
        if string_key in gx:
            pair = gx[string_key]
        elif other_id in gx:
            pair = gx[other_id]
        else:
            # 字典键就是对方国家编号，不能像旧列表单槽那样猜键。
            return "missing", None
        if pair in (None, []):
            return "missing", None
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            return "found", pair
        return "invalid", None
    return "invalid", None


def _country_relation(state, country, own_id=1):
    """返回本国对该国关系类型；0=普通/不知，1=联盟，2=臣属，None=资料异常。"""
    relations = []
    own = _find_country(state, own_id)
    target_id = _city_int((country or {}).get("id"), -1)
    if target_id < 0 or target_id == own_id or own is None:
        return None
    for side, other_id in ((country, own_id), (own, target_id)):
        status, pair = _relation_pair(side, other_id)
        if status == "invalid":
            return None
        if status == "found":
            code = _city_int(pair[0], -1)
            if code not in (0, 1, 2):
                return None
            relations.append(code)
    nonzero = {code for code in relations if code}
    if len(nonzero) > 1:
        return None
    return next(iter(nonzero), 0)


def _diplomacy_relation_pair(state, country, own_id=1):
    """读外交页展示用的双边关系 [类型, 好感]，优先采用本国台账。

    新写入同时落本国与对方国两本台账；若旧档只保留一侧，仍可回显。旧重建版曾
    把唯一关系固定放进 ``[0]``，仅在正规槽位均不存在时作为兼容兜底，避免把
    非零的叛军槽误当成所有邦交国关系。
    """
    own = _find_country(state, own_id)
    target_id = _city_int((country or {}).get("id"), -1)
    if own is None or target_id < 0 or target_id == own_id:
        return 0, 0

    own_status, own_pair = _relation_pair(own, target_id)
    target_status, target_pair = _relation_pair(country, own_id)
    if "invalid" in (own_status, target_status):
        return 0, 0

    def _normalize(pair):
        code = _city_int(pair[0], -1)
        favor = _finite_nonnegative_number(pair[1])
        if code not in (0, 1, 2) or favor is None:
            return None
        return code, favor

    pairs = []
    if own_status == "found":
        pairs.append(own_pair)
    if target_status == "found":
        pairs.append(target_pair)
    normalized = [_normalize(pair) for pair in pairs]
    if any(value is None for value in normalized):
        return 0, 0
    if normalized:
        nonzero = [value for value in normalized if value[0] != 0]
        if len({code for code, _ in nonzero}) > 1:
            return 0, 0
        if nonzero:
            return nonzero[0]
        if any(favor for _, favor in normalized):
            return normalized[0]

    # 兼容旧版单槽/全零数组中写在 0 号槽的非空关系；字典仍只认国家编号键。
    for row in (country, own):
        gx = (row or {}).get("_guanxi")
        if not isinstance(gx, list) or not gx:
            continue
        raw = gx[0]
        value = _normalize(raw) if isinstance(raw, (list, tuple)) and len(raw) >= 2 else None
        if value and (value[0] != 0 or value[1] != 0):
            return value
    return 0, 0


def _write_relation_slot(country, other_id, relation, favor):
    """把关系写入真实国家下标；旧单槽在首次写入时迁成正常索引数组。"""
    if not isinstance(country, dict) or type(other_id) is not int or other_id < 0:
        raise ValueError("外交关系归属国家编号异常")
    gx = country.get("_guanxi")
    if isinstance(gx, dict):
        migrated = []
        for key, pair in gx.items():
            if type(key) is int and key >= 0:
                slot = key
            elif type(key) is str and key.isdecimal() and str(int(key)) == key:
                slot = int(key)
            else:
                continue
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            if len(migrated) <= slot:
                migrated.extend([[0, 0] for _ in range(slot + 1 - len(migrated))])
            migrated[slot] = [pair[0], pair[1]]
        gx = migrated
    if not isinstance(gx, list) or (len(gx) == 1 and other_id > 0):
        gx = []
    if len(gx) <= other_id:
        gx.extend([[0, 0] for _ in range(other_id + 1 - len(gx))])
    gx[other_id] = [relation, favor]
    country["_guanxi"] = gx


def _set_country_relation(state, country, relation, favor):
    """按原版 saveWaiJiaoGuanXi 同时写双方关系，返回目标国编号。"""
    target_id = _city_int((country or {}).get("id"), -1)
    if target_id < 0 or target_id == 1:
        raise ValueError("外交关系目标国家编号异常")
    _write_relation_slot(country, 1, relation, favor)
    own = _find_country(state, 1)
    if own is None or own is country:
        raise ValueError("本国外交关系记录缺失")
    _write_relation_slot(own, target_id, relation, favor)
    return target_id

def _validate_lihou(intent, state):
    """立后: 对象须已成年的在册妃嫔，宠爱达到原版 500 门槛且备齐册封礼。"""
    t = _num(intent.get("target_role"))
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == t), None)
    if idx is None: return False, "查无此妃"
    r = roles[idx]
    import harem
    if r.get("type") not in harem.CONSORT_TYPES or not harem.in_palace(r):
        return False, "立后对象须是在册妃嫔"
    if r.get("weifen") == 12:
        return False, "此人已在中宫"
    if intent.get("target_name") is not None and intent["target_name"] != r.get("name"):
        return False, "所拟人名与最新宫籍不符，请重选人选"
    age = r.get("age")
    try:
        age = int(age)
    except (TypeError, ValueError, OverflowError):
        return False, "年岁资料不全，暂不能册立，请先核实名籍"
    if isinstance(r.get("age"), bool) or age < 18:
        return False, "册立中宫须年满十八岁"
    # 立后门槛：原版的闸在 `HouGongCreater.getQueenOther`：
    #   e.shouming>0 && (card_2297 || e.chongai>=500) && 12!==e.weifen
    # 空则 toast「没有宠爱度大于500的妃子」。
    # ⚠ weiFen 表里皇后档的 chongai=450 是**晋封到该档**的门槛，不是立后门槛。
    # 重建版曾误用表值 450（还自认为"比原版严 50"），实际比原版松了 50。
    need = 500
    have = r.get("chongai") or 0
    if have < need:
        return False, f"没有宠爱度达到500的妃子（{r.get('name')} 现宠爱 {int(have)}）"
    q = WEIFEN_TABLE.get(12) or {}
    fee = q.get("money") or 0
    money = (state.get("UserInfoManager") or {}).get("money")
    if fee and (not isinstance(money, (int, float)) or money < fee):
        return False, (f"国库不足备立后之礼: 册立皇后需银 {fee//10000} 万两,"
                       f"国库现银仅约 {int((money or 0)/10000)} 万两")
    old = next((i for i, candidate in enumerate(roles)
                if isinstance(candidate, dict) and candidate is not r
                and candidate.get("type") == 4 and candidate.get("weifen") == 12
                and harem.in_palace(candidate)), None)
    if old is not None and _canonical_queen_seal_owner_id(state) == roles[old].get("id"):
        return False, "现任皇后尚持册宝，请先收回诏册与宝印，再议改立"
    intent["御批指引"] = (f"册立 {r.get('name')} 为皇后(宠爱 {int(have)}"
                         + (f",册封费 {fee//10000} 万两" if fee else "") + ")")
    return True, {"index": idx, "old_index": old, "fee": fee,
                  "target_id": r.get("id"), "target_name": r.get("name")}


def _queen_seal_record(state, *, create=False):
    """Resolve SaveDataType.HG_QUANLI (80), retaining its game's uid record shape."""
    storage = state.get("storageData")
    if not isinstance(storage, dict):
        if not create:
            return None
        storage = state["storageData"] = {}
    save_data = storage.get("saveData")
    if not isinstance(save_data, dict):
        if not create:
            return None
        save_data = storage["saveData"] = {}
    records = save_data.get("80")
    if not isinstance(records, dict):
        if not create:
            return None
        records = save_data["80"] = {}
    record = records.get("1")
    if not isinstance(record, dict):
        if not create:
            return None
        record = records["1"] = {"uid": 1}
    if create:
        storage.setdefault("uidData", {}).setdefault("80", 1)
    return record


def _queen_seal_owner_id(state, queen=None):
    record = _queen_seal_record(state)
    if record is not None and "roleId" in record:
        return _num(record.get("roleId"))
    # Some synthetic and early reconstructed saves put the derived property on
    # the role. Keep reading those while the canonical state uses saveData 80.
    return queen.get("id") if isinstance(queen, dict) and queen.get("hg_quanli") else None


def _canonical_queen_seal_owner_id(state):
    record = _queen_seal_record(state)
    if isinstance(record, dict) and "roleId" in record:
        return _num(record.get("roleId"))
    return None


def _validate_hg_quanli(intent, state):
    target = _num(intent.get("target_role"))
    op = intent.get("op")
    if op not in ("collect", "restore"):
        return False, "册宝办理须选择收回或奉还"
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, role in enumerate(roles)
                if isinstance(role, dict) and role.get("id") == target), None)
    if idx is None:
        return False, "查无现任皇后"
    queen = roles[idx]
    import harem
    if (queen.get("type") != 4 or queen.get("weifen") != 12
            or not harem.in_palace(queen)):
        return False, "册宝只交由在位皇后办理"
    if intent.get("target_name", queen.get("name")) != queen.get("name"):
        return False, "中宫名籍有变，请重核册宝归属"
    has_seal = _queen_seal_owner_id(state, queen) == queen.get("id")
    if op == "collect" and not has_seal:
        return False, "现任皇后并未掌理册宝"
    if op == "restore" and has_seal:
        return False, "册宝仍由现任皇后掌理"
    intent["御批指引"] = (f"收回{queen['name']}的皇后册宝与掌理六宫之权"
                         if op == "collect" else f"奉还{queen['name']}的皇后册宝与掌理六宫之权")
    return True, {"index": idx, "op": op, "target_id": queen["id"],
                  "target_name": queen.get("name"), "has_seal": has_seal}

def _validate_feihou(intent, state):
    t = _num(intent.get("target_role"))
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == t), None)
    if idx is None: return False, "查无此人"
    r = roles[idx]
    import harem
    if r.get("type") != 4 or not harem.in_palace(r):
        return False, "请先核对中宫名籍"
    if intent.get("target_name", r.get("name")) != r.get("name"):
        return False, "中宫名籍有变，请重新核对"
    if r.get("weifen") != 12: return False, f"{r.get('name')} 非皇后(weifen={r.get('weifen')})"
    if _canonical_queen_seal_owner_id(state) == r.get("id"):
        return False, "现任皇后尚持册宝，请先收回诏册与宝印，再办理废后"
    intent["御批指引"] = f"废 {r.get('name')} 皇后之位,降为贵嫔"
    return True, {"index": idx, "target_id": t, "target_name": r.get("name")}

def _validate_chuzhen(intent, state):
    """出诊（原版 TaiYiLouManager.showChuZhenUI → outCall）。

    原版**查表**算治愈率，不是乘法：
        yiShuLv = max(min(role.yishu, 6), 医道经验等级)
        s = cd_roleEvent.fineGaiLv[yiShuLv][bingLv]   （%）
    病级 4 永远到不了 100%（满级 60%）。详见 docs/orig_deep/17 §6。
    """
    t = _num(intent.get("target_role"))
    if isinstance(t, bool) or not isinstance(t, int):
        return False, "须指定病人（原版从病人表点选，不需要手填 id）"
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == t), None)
    if idx is None:
        return False, "查无病人"
    r = roles[idx]
    # 原版只列 getIllList()：必须是真生病的人。
    # ⚠ shengbing 是 **int**（getValue(126)||0），病级另取 shengbingstate。
    sb = r.get("shengbing")
    if not (isinstance(sb, (int, float)) and not isinstance(sb, bool) and sb > 0):
        return False, f"{r.get('name')} 并无疾患，不必遣医"
    ti = _num(intent.get("taiyi"))
    taiyi = next((x for x in roles if isinstance(x, dict) and x.get("id") == ti), None)
    if taiyi is None:
        return False, "须选派一名御医（原版从太医表点选）"
    # 原版 isTaiYiChuZhen 会拦住已在出诊的太医
    for rec in (state.get("chuZhenData") or []):
        if isinstance(rec, dict) and rec.get("taiYi") == ti and (rec.get("huihe") or 0) > 0:
            return False, f"御医 {taiyi.get('name')} 已在出诊，未可再派"
    # 治愈率（查表）：医术等级取 max(yishu, exp 反查 level 表)；病级取 disease[id].lv。
    lv = _yishu_lv(taiyi)
    blv = _bing_lv(r) or 1
    pct = _FINE_GAI_LV.get(lv, _FINE_GAI_LV[0])[max(0, min(3, blv - 1))]
    intent["治愈率"] = f"{pct}%"
    intent["御批指引"] = (f"遣御医 {taiyi.get('name')} 为 {r.get('name')} 出诊"
                         f"（医术{lv}级·病{blv}级，治愈率 {pct}%，24回合过期）")
    return True, {"index": idx, "name": r.get("name"), "cure": pct}

def _validate_zhaomu(intent, state):
    """征召御医：按真实太医角色数校验十人上限。"""
    # 原版没有 taiyi_count 这个全局键；在册人数只认 type=TAI_YI(5) 的角色。
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    cur = sum(1 for r in roles if isinstance(r, dict) and r.get("type") == RT_TAIYI
              and (r.get("shouming") or 1) > 0)
    if cur >= 10:
        return False, f"太医已满十人（现有 {cur}），无可再征"
    intent["御批指引"] = f"征民间良医入太医院(现有御医 {cur}/10，御批后增补一人)"
    return True, {"cur": cur, "next": cur + 1}


def _validate_lianyao(intent, state):
    lv = _num(intent.get("level")) or 1
    # 原版没有「lv999 中毒无解」这条输入；真实机制是 UserInfoManager.zhongdu>0
    # → 皇帝必死且无清毒手段（见 docs/orig_deep/17 §8）。这里只做品级合理性校验。
    if isinstance(lv, bool) or not isinstance(lv, int) or lv < 1:
        return False, "炼丹须带品级 level（正整数）"
    intent["御批指引"] = f"青炉房开炉炼丹(lv{int(lv)})"
    return True, {"level": int(lv)}

def _validate_zeshi(intent, state):
    target = _num(intent.get("target_role"))
    teacher_id = _num(intent.get("teacher"))
    if isinstance(target, bool) or not isinstance(target, int) or target < 0:
        return False, "请先选定宗人府名册中的人选"
    if isinstance(teacher_id, bool) or not isinstance(teacher_id, int) or teacher_id < 0:
        return False, "请先选定一位可授业的赋闲朝臣"
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    students = [i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == target]
    teachers = [i for i, r in enumerate(roles) if isinstance(r, dict) and r.get("id") == teacher_id]
    if len(students) != 1 or len(teachers) != 1:
        return False, "学生或老师名籍已变，请重新读取宗人府名册"
    child, teacher = roles[students[0]], roles[teachers[0]]
    if isinstance(child.get("id"), bool):
        return False, "宗室名籍待核实，请重新读取名册"
    why = zeshi_reason(child, state)
    if why:
        return False, why
    if _num(child.get("taifuId")) == teacher_id:
        return False, "此人已由这位老师授业"
    if not any(row is teacher for row in zeshi_teachers(state)):
        return False, "这位老师现不可授业，须选择尚未授徒的在世赋闲朝臣"
    identity = {"child": _zongren_identity(child), "teacher": _zongren_identity(teacher),
                "previous_teacher": child.get("taifuId")}
    if (intent.get("target_name", child.get("name")) != child.get("name")
            or intent.get("teacher_name", teacher.get("name")) != teacher.get("name")
            or intent.get("_zeshi_pair", identity) != identity):
        return False, "学生、老师的姓名或师承已变，请重新拟办"
    intent.update(target_role=target, target_name=child.get("name"),
                  teacher=teacher_id, teacher_name=teacher.get("name"), _zeshi_pair=identity)
    intent["御批指引"] = f"请 {teacher.get('name')} 为 {child.get('name')} 授业"
    return True, {"index": students[0], "teacher_index": teachers[0]}


def _apply_zeshi(intent, state, info):
    """setHuangZiTeacher 的师承与任职写回，保护旧档共师及已转任的旧老师。"""
    roles = state["roleManagr"]["dataMap"]
    child, teacher = roles[info["index"]], roles[info["teacher_index"]]
    old_id = _num(child.get("taifuId"))
    _, old = _find_role(state, old_id)
    child["taifuId"] = teacher["id"]
    child["_7sui"] = 1
    child["taifu_kaiguan"] = 1
    turn = (state.get("UserInfoManager") or {}).get("huihe", 0)
    teacher["guanzhi"] = 14 if child.get("shenfen") == 8 else 15
    teacher["_guanzhi_huihe"] = turn
    shared = any(r is not child and role_present(r) and _num(r.get("taifuId")) == old_id
                 for r in roles)
    if (old is not None and old is not teacher and role_present(old)
            and old.get("type") == 1 and old.get("guanzhi") in (0, 14, 15) and not shared):
        old.update(state=0, guanzhi=0, _guanzhi_huihe=turn,
                   xianGuangData={"cfgId": -1, "isTouch": 0})
    intent["结算"] = {"学生": child.get("name"), "老师": teacher.get("name"),
                       "师职": "太子太傅" if child.get("shenfen") == 8 else "学士"}
    return info

def _validate_chajan(intent, state):
    intent["御批指引"] = "御史台查案(随从能力≥80定罪)"
    return True, {}

def _validate_paiqian(intent, state):
    op = intent.get("op") or "赈灾"
    intent["御批指引"] = f"遣御史出差{op},三回合回报"
    return True, {"op": op}


# ══════════════════════════════════════════════════════════════
# 衙门 · 天牢（原版实证：main.min.js `daLaoUpdate` /
#   `createTianLaoFanRen` / cd_tianlao__tianlao / cd_yamen__crime）
#
# 犯人口径（实测枚举，勿改）：
#   ROLE_TYPE.FAN_REN = 214（不是 26）
#   ROLE_STATE.NORMAL = 0 / ON_PRISON = 10 / ON_DIE_PRISON = 11
#   刑期字段 = 角色上的 zuolao_data = {type, stayTime, crimeName}
#   到期 = userInfo.huihe >= zuolao_data.stayTime → deleteRoleFromMap（出狱销号）
#   自动生成 = yaMenData.createFanRenHuiHe（cd_yamen__cfg fanRenHuiHe "3;9"），
#             上限 fanRenMax=20，名人率 fanRenMingRenRate=5
# ══════════════════════════════════════════════════════════════

ROLE_TYPE_FAN_REN = 214
ROLE_STATE_NORMAL = 0
ROLE_STATE_ON_PRISON = 10
ROLE_STATE_ON_DIE_PRISON = 11
FANREN_MAX = 20                       # cd_yamen__cfg.fanRenMax


# ══════════════════════════════════════════════════════════════
# 西殿学习类宫殿（C 项：口谕 → 二级界面真做）
# 原版 `XiDianManager.cangShuGe / xiWuChang / qinYinLou`，见 halls.py 头注释
# ══════════════════════════════════════════════════════════════

def _validate_palace_study(intent, state):
    import halls
    hid = intent.get("hall")
    if hid not in halls.HALLS:
        return False, f"未知宫殿「{hid}」（可用：{'/'.join(halls.HALLS)}）"
    if halls.tili(state) <= 0:
        return False, "体力已尽，须先歇息（养心殿休息/睡一天）再学"
    if not halls.can_study(state, hid):
        return False, f"{halls.HALLS[hid]['hall']}对应属性已至上限，无可再学"
    h = halls.HALLS[hid]
    intent["御批指引"] = f"在{h['hall']}用功（{h['name']}）"
    return True, {"hall": hid}


def _apply_palace_study(intent, state, info):
    """按原版抽一次结果并落档（属性 + [2,4,6,8][num]，体力 −基数+num）。"""
    import halls
    r = halls.study(state, info["hall"])
    if not r.get("ok"):
        raise ValueError(r.get("reason") or "学习失败")
    intent["结算"] = {"宫殿": r["hall"], r["attrName"]: f"+{r['gain']}（roll {r['roll']}）",
                     "体力": r["cost"], "当前体力": r["tili"], "际遇": r["line"],
                     "capped": bool(r.get("capped"))}
    return info


def _crime_table():
    """cd_yamen__crime.json → [{id, zuiming, huihe[2], xingfa}]（按 id 升序）。"""
    p = os.path.join(ROOT, "tables", "cd_yamen__crime.json")
    try:
        with open(p, encoding="utf-8") as f:
            rows = json.load(f)
    except Exception:
        return []
    out = [dict(v) for v in rows.values() if isinstance(v, dict)]
    return sorted(out, key=lambda r: r.get("id", 0))


def _prisoners(state):
    """在世犯人：type=214 且 state ∈ {NORMAL, ON_PRISON}；已正法（11）单列。"""
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    return [r for r in roles
            if isinstance(r, dict) and r.get("type") == ROLE_TYPE_FAN_REN
            and r.get("state") in (ROLE_STATE_NORMAL, ROLE_STATE_ON_PRISON)]


def _find_prisoner(state, rid):
    """→ (index, role)；只认在押犯（已正法不可再处置）。"""
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    for i, r in enumerate(roles):
        if isinstance(r, dict) and r.get("id") == rid:
            if r.get("type") != ROLE_TYPE_FAN_REN:
                return None, None
            if r.get("state") == ROLE_STATE_ON_DIE_PRISON:
                return None, None
            return i, r
    return None, None


def _validate_fanren_shifang(intent, state):
    rid = _num(intent.get("target_role"))
    idx, r = _find_prisoner(state, rid)
    if idx is None:
        return False, f"查无此犯（id={rid}）；只可释放天牢在押人犯（已正法者不可）"
    intent["御批指引"] = f"下旨免去 {r.get('name')} 之罪，即日开释"
    return True, {"index": idx}


def _validate_fanren_chusi(intent, state):
    rid = _num(intent.get("target_role"))
    idx, r = _find_prisoner(state, rid)
    if idx is None:
        return False, f"查无此犯（id={rid}）；只可正法天牢在押人犯"
    intent["御批指引"] = f"狱监将 {r.get('name')} 就地正法"
    return True, {"index": idx}


def _validate_fanren_zhemo(intent, state):
    rid = _num(intent.get("target_role"))
    idx, r = _find_prisoner(state, rid)
    if idx is None:
        return False, f"查无此犯（id={rid}）；只可折磨天牢在押人犯"
    # 同人一月一次（原版天牢折磨不连按，取较宽但可复现的口径）
    used = _monthly_used(intent.get("agent") or "taijian", rid, "fanren_zhemo", state=state)
    if used >= 1:
        return False, f"{r.get('name')} 本月已被折磨过一次；下月再动刑"
    intent["御批指引"] = f"命狱监折磨 {r.get('name')}（十大酷刑）"
    return True, {"index": idx}


def _validate_fanren_shouya(intent, state):
    """下狱：朝臣 → 犯人。原版 `createTianLaoFanRen(role, crime)`。"""
    rid = _num(intent.get("target_role"))
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    idx = next((i for i, r in enumerate(roles)
                if isinstance(r, dict) and r.get("id") == rid), None)
    if idx is None:
        return False, f"查无此人（id={rid}）"
    r = roles[idx]
    if r.get("type") == ROLE_TYPE_FAN_REN:
        return False, f"{r.get('name')} 已在狱中"
    if not (r.get("name") or "").strip():
        return False, "此人无姓名，不可下狱"
    if len(_prisoners(state)) >= FANREN_MAX:
        return False, f"天牢已满（{FANREN_MAX} 人），须先开释或正法"
    cid = _num(intent.get("crime_id"))
    crimes = _crime_table()
    if cid is None:
        return False, "下狱须指定罪名（crime_id）"
    crime = next((c for c in crimes if c.get("id") == cid), None)
    if crime is None:
        return False, f"查无罪名为「{cid}」的条目（可用：0-{len(crimes)-1}）"
    intent["御批指引"] = f"将 {r.get('name')} 下狱，罪「{crime.get('zuiming')}」，刑「{crime.get('xingfa')}」"
    return True, {"index": idx, "crime": crime}


def _apply_fanren_shifang(intent, state, info):
    """释放（原版 `_createTianLaoFanRen` 的逆：`reCreateOfficerAndTaiYi`）：

    原文下狱时改了三样：`type→FAN_REN`、`guanzhi=0`、`city=-1`。
    开释必须**把角色类型还原成官员**（否则名册里躺着一个 type=214 却不在狱的幽灵），
    否则 /api/state/prisoners 与月结 `daLaoUpdate` 都对不上。
    ⚠ 原版具体还原成哪个 type 取决于入狱前的身份（CHENG_ZI / NeiTin / TAI_YI）；
       离线存档里官位 `guanzhi` 已在下狱时清零，无从还原，故按「朝臣」口径落 type=1
       并在结算里如实写明「官位需另行任命」。
    """
    r = state["roleManagr"]["dataMap"][info["index"]]
    r["state"] = ROLE_STATE_NORMAL
    r["type"] = 1                      # 还原为朝臣（原版 reCreateOfficer）
    r.pop("zuolao_data", None)
    r.pop("crimeName", None)
    r.pop("tianLaoCheck", None)
    if r.get("city") in (-1, None):
        r["city"] = 0
    intent["结算"] = {"开释": r.get("name"), "身份": "还原为朝臣",
                     "官位": "已随下狱清零，须另行任命"}
    return info


def _apply_fanren_chusi(intent, state, info):
    """正法：state→ON_DIE_PRISON（原版 11），名册保留（原版亦不 deleteRoleFromMap）。"""
    r = state["roleManagr"]["dataMap"][info["index"]]
    r["state"] = ROLE_STATE_ON_DIE_PRISON
    intent["结算"] = {"正法": r.get("name"), "罪名": (r.get("zuolao_data") or {}).get("crimeName") or "—"}
    return info


def _apply_fanren_zhemo(intent, state, info):
    """折磨：忠诚/野心各 -3（原版十大酷刑无独立数值字段，取可复现的最小落点）。"""
    r = state["roleManagr"]["dataMap"][info["index"]]
    for k in ("zhongcheng", "yexin"):
        if isinstance(r.get(k), (int, float)):
            r[k] = max(0, r[k] - 3)
    intent["结算"] = {"折磨": r.get("name"), "忠诚": r.get("zhongcheng"), "野心": r.get("yexin")}
    return info


def _apply_fanren_shouya(intent, state, info):
    """下狱（原版 `_createTianLaoFanRen` 逐字段照搬）：

    e.type → FAN_REN(214)；e.state → ON_PRISON(10)；e.crimeName = 罪名id；
    e.guanzhi = 0；e.city = -1；e.tianLaoCheck = 0；e.strong = 1；
    zuolao_data.stayTime = 当回合 + cd_yamen__crime.huihe 随机。
    （原版此路**不进** daLaoUpdate 的刑满销号，须玩家开释/正法。）
    """
    import random
    r = state["roleManagr"]["dataMap"][info["index"]]
    crime = info["crime"]
    uim = state.setdefault("UserInfoManager", {})
    lo, hi = (crime.get("huihe") or [6, 20])[:2]
    stay = _num(uim.get("huihe")) + random.randint(int(lo), int(hi))
    r["zuolao_data"] = {"chufaId": crime.get("id"), "type": crime.get("id"),
                        "stayTime": stay, "crimeName": crime.get("zuiming")}
    r["type"] = ROLE_TYPE_FAN_REN
    r["state"] = ROLE_STATE_ON_PRISON
    r["crimeName"] = crime.get("id")
    r["guanzhi"] = 0
    r["city"] = -1
    r["tianLaoCheck"] = 0
    r["strong"] = 1
    intent["结算"] = {"下狱": r.get("name"), "罪名": crime.get("zuiming"),
                     "刑罚": crime.get("xingfa"), "刑期至回合": stay}
    return info

def _validate_waijiao(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, f"查无此国({intent.get('country')})"
    if _num(c.get("waijiao")) > 0:
        return False, f"本月已与{c.get('name')}交涉，下月再议"
    intent["御批指引"] = f"遣使与{c['name']}交涉"
    return True, {"国": c["name"]}

def _validate_lianyin(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, "查无此国"
    intent["御批指引"] = f"与{c['name']}联姻和亲(五换一)"
    return True, {"国": c["name"]}

def _validate_lianmeng(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, "查无此国"
    diyi = _finite_nonnegative_number(c.get("_diyi"))
    if diyi is None:
        return False, f"{c.get('name') or '该国'}敌意数值缺失或异常，暂不能结盟"
    if diyi >= _DIYI_WAR:
        return False, f"{c['name']}敌意{int(diyi)}≥{_DIYI_WAR}，须先修好至友善方可结盟"
    relation = _country_relation(state, c)
    if relation is None:
        return False, f"与{c['name']}的关系名册异常，暂不能结盟"
    if relation == 1:
        return False, f"与{c['name']}已缔结盟约"
    if relation == 2:
        return False, f"{c['name']}已是臣属，无需另缔盟约"
    intent["御批指引"] = f"与{c['name']}结盟(尊敬30%/友善10%)"
    return True, {"国": c["name"]}


_DIYYI_DEADWAR = 950
_SOLDIER_CFG = _load_table("cd_soldiers__cfg.json")


def _finite_nonnegative_number(value):
    """外交与军力计算用的有限非负数；bool/NaN/Inf/负值一律视为资料异常。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = value
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    try:
        finite = math.isfinite(number)
    except OverflowError:
        return None
    if not finite or number < 0:
        return None
    return int(number) if isinstance(number, float) and number.is_integer() else number


def _candidate_army_records(state):
    """从 userjunTuan 的列表/字典/索引包装中提取真实军团 data。"""
    raw = state.get("userjunTuan")
    if raw is None:
        manager = state.get("JunTuanManager")
        raw = manager.get("junTuanList") if isinstance(manager, dict) else []
    records, seen = [], set()

    def add(record):
        if isinstance(record, dict) and id(record) not in seen:
            seen.add(id(record))
            records.append(record)

    def visit(node, depth=0):
        if depth > 8:
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                visit(item, depth + 1)
            return
        if not isinstance(node, dict):
            return
        if "junTuanMap" in node:
            visit(node.get("junTuanMap"), depth + 1)
            return
        if isinstance(node.get("data"), dict):
            add(node["data"])
            return
        if any(key in node for key in ("id", "bingzhong", "bingzhongs", "jundui")):
            add(node)
            return
        for value in node.values():
            visit(value, depth + 1)

    visit(raw)
    return records, isinstance(raw, (list, tuple, dict)) or raw is None


def _state_records(raw):
    if raw is None:
        return [], True
    if isinstance(raw, list):
        return [row for row in raw if isinstance(row, dict)], True
    if isinstance(raw, dict):
        return [row for row in raw.values() if isinstance(row, dict)], True
    return [], False


def _record_fight(record, label):
    """复刻 getSingleSoldierFight * jundui；资料不全时返回可解释问题。"""
    troops = _finite_nonnegative_number(record.get("jundui"))
    if troops is None:
        return None, f"{label}兵力缺失或异常"
    # 原版 CityData 的公开属性 `bingzhong` 落盘为 `_bingzhong`；军团则直接存
    # `bingzhong`。只认其中一种会把真实存档的城防全部判成资料缺失。
    raw_bingzhong = record.get("bingzhong")
    if raw_bingzhong is None:
        raw_bingzhong = record.get("_bingzhong")
    bingzhong = _finite_nonnegative_number(raw_bingzhong)
    if bingzhong is None or not isinstance(bingzhong, int):
        return None, f"{label}兵种缺失或异常"
    soldier = _SOLDIER_CFG.get(bingzhong)
    if not isinstance(soldier, dict):
        return None, f"{label}兵种{bingzhong}不在兵种表中"
    single = _finite_nonnegative_number(soldier.get("fight"))
    if single is None:
        return None, f"{label}兵种{bingzhong}战力表数据异常"
    fight = int(math.floor(single)) * troops
    if isinstance(fight, float) and not math.isfinite(fight):
        return None, f"{label}战力数值溢出"
    return fight, ""


def _country_total_fight(state, country_id):
    """原版 getCountryTotalFight：本国军团+本国城防；他国只计其城防。

    返回 ``(总战力, 有效记录数, 问题列表)``。本国与对方的空档都用有效记录数
    区分“确有零兵力城池”和“国势资料根本缺失”，避免把缺档误判成十倍优势。
    """
    if type(country_id) is not int or country_id < 0:
        return None, 0, ["国家编号异常"]
    total, count, issues = 0, 0, []
    if country_id == 1:
        armies, army_shape_ok = _candidate_army_records(state)
        if not army_shape_ok:
            issues.append("本国军团存档结构异常")
        for index, army in enumerate(armies):
            if "guishu" in army:
                owner = _city_int(army.get("guishu"), -1)
                if owner < 0:
                    issues.append(f"本国军团[{index}]归属字段异常")
                    continue
                if owner != 1:
                    continue
            value, issue = _record_fight(army, f"本国军团[{index}]")
            if issue:
                issues.append(issue)
                continue
            total += value
            count += 1
    cities, city_shape_ok = _state_records(state.get("cityMap"))
    if not city_shape_ok:
        issues.append("城池存档结构异常")
    for index, city in enumerate(cities):
        owner = _finite_nonnegative_number(city.get("guishu"))
        if owner is None or not isinstance(owner, int):
            issues.append(f"城池[{city.get('id', index)}]归属字段缺失或异常")
            continue
        if owner != country_id:
            continue
        label = f"{city.get('name') or '城池'}[{city.get('id', index)}]"
        value, issue = _record_fight(city, label)
        if issue:
            issues.append(issue)
            continue
        total += value
        count += 1
    return total, count, issues


def _fight_label(value):
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _validate_chenshu(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, "查无此国"
    target_id = _city_int(c.get("id"), -1)
    if target_id < 0 or target_id == 1:
        return False, "臣属目标国家编号异常"
    relation = _country_relation(state, c)
    if relation is None:
        return False, f"与{c['name']}的关系名册异常，暂不能收为臣属"
    if relation == 1:
        return False, f"与{c['name']}已缔结盟约，须先解除联盟再议臣属"
    if relation == 2:
        return False, f"{c['name']}已是臣属"
    diyi = _finite_nonnegative_number(c.get("_diyi"))
    if diyi is None:
        return False, f"{c['name']}敌意数值缺失或异常，暂不能议臣属"
    if diyi >= _DIYYI_DEADWAR:
        return False, f"{c['name']}与我方已是死战关系，必先化解死战"
    xingge = c.get("_xingge")
    if isinstance(xingge, str) and xingge.strip() in ("坚毅", "霸道"):
        return False, f"{c['name']}主君性情{xingge.strip()}，宁死不屈，不能收为臣属"
    our_fight, our_count, our_issues = _country_total_fight(state, 1)
    their_fight, their_count, their_issues = _country_total_fight(state, target_id)
    issues = our_issues + their_issues
    if issues:
        return False, "战力资料待核，暂不能收为臣属：" + "；".join(issues[:3])
    if their_count == 0:
        return False, f"{c['name']}没有可核的城池与守军名册，暂不能收为臣属"
    if our_fight == 0 and their_fight == 0:
        return False, "双方可计总战力均为零，无法确认十倍优势"
    required = their_fight * 10
    if their_fight > 0 and our_fight < required:
        return False, (
            f"我方总战力{_fight_label(our_fight)}，{c['name']}为"
            f"{_fight_label(their_fight)}；须至少十倍（{_fight_label(required)}）"
        )
    if their_fight == 0 and our_fight <= 0:
        return False, "我方没有可核总战力，无法确认对零守军国家的优势"
    intent["臣属核验"] = {
        "我方总战力": our_fight,
        "对方总战力": their_fight,
        "所需战力": required,
        "有效记录": {"我方": our_count, "对方": their_count},
    }
    intent["御批指引"] = (
        f"收{c['name']}为臣属（我{_fight_label(our_fight)} / "
        f"彼{_fight_label(their_fight)}，达到十倍门槛）"
    )
    return True, {"国": c["name"], "target_id": target_id}

def _validate_maoyi(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, "查无此国"
    maoyi = c.get("maoyi")
    if isinstance(maoyi, list) and maoyi:
        return False, f"与{c['name']}已有商队在途"
    if _num(c.get("waijiao")) > 0:
        return False, f"本月已与{c['name']}交涉，下月再议通商"
    intent["御批指引"] = f"与{c['name']}通商贸易"
    return True, {"国": c["name"]}

def _validate_suoyao(intent, state):
    c = _find_country(state, intent.get("country"))
    if not c: return False, "查无此国"
    if _num(c.get("suoyao")) > 0:
        return False, f"本月已向{c['name']}索贡，下月再议"
    intent["御批指引"] = f"遣使向{c['name']}索要进贡"
    return True, {"国": c["name"]}

def _validate_keju(intent, state):
    op = intent.get('op', 'kejv')
    if intent.get('agent') == 'taijian' and op != 'xuanxiu':
        return False, '司礼监可传选秀诏，科举请交礼部会同丞相拟办'
    if op == 'xuanxiu':
        import harem
        reason = harem.selection_block(state)
        if reason:
            return False, reason
    if op not in ("kejv", "xuanxiu"):
        return False, "op 须为 kejv（科举）或 xuanxiu（选秀）"
    intent["御批指引"] = "开科举" if op == "kejv" else "开选秀"
    return True, {"op": op}

def _validate_anquan(intent, state):
    """宫禁安检（`safeCheck`）—— 原版语义与重建版**相反**（考据见 docs/orig_deep/17 §18）：

    原文 `n = 3 + (safeCheck > 0 ? 10 : 0)` 是**提高** `officerMayBetray` 的触发率；
    真正降风险的是另一条：`safeCheck === 0 && 忠诚均值 < 50` → 每月必出一次 spyEvent。
    即：安检是「有代价的排查」，会惊动百官；不做安检才在忠诚低迷时留下暗杀口子。
    此前重建版写「降谋反风险」，并允许无限续，两者都不对。
    """
    uim = state.get("UserInfoManager") or {}
    raw = uim.get("safeCheck")
    sc = 0 if raw is None else _finite_nonnegative_number(raw)
    if sc is None:
        return False, "宫禁安检剩余回合资料异常，暂不能下令"
    if sc > 0:
        return False, f"宫禁已在进行安检（safeCheck={sc}），尚未结束，不可重复下令"
    loy = [r.get("zhongcheng") for r in (state.get("roleManagr") or {}).get("dataMap") or []
           if isinstance(r, dict) and r.get("guanzhi") and isinstance(r.get("zhongcheng"), (int, float))]
    avg = round(sum(loy) / len(loy)) if loy else 100
    intent["御批指引"] = (f"紫禁城安检 6 回合：期间百官惶恐"
                         f"（`safeCheck>0` 会提高叛变触发率）；"
                         f"不做安检时，若百官均忠<50 则每月必遇刺杀（现均忠 {avg}）")
    return True, {"avg_loyalty": avg}

# ── 上朝仪式 ──
# 原版口径（game_raw/main.min.js → MainManager.xuanZhengDian），逐条搬：
#   shangChaoTimeEffect            → 卡片效果不能上朝
#   非本城 / wuShiJunDuiBingBian>4 → 紫禁城兵荒马乱，没有大臣来上朝
#   userInfo.time > 0              → 「宣政殿空无一人」
#   tili < 40                      → 身体不适，无法进行早朝
#   tili < 10                      → 体力不足，请皇上保重龙体
#   进殿后 shangChaoCost()：addTiLi(-15)、健康-10、快乐-10
#   进殿后 xinggeEvent()：noShangChaouiHe / noStudyHuiHe / noYiHongYuanHuiHe 置 1
#
# ⚠ 关键：`time` 是「**今天已推进的次数**」（0–3，跨天由 setDirTime 归 0），
#   不是「第几个时辰」。故 `time>0` 的真实含义是
#   **今天已经动过一次了 → 大臣已散，不再有朝会**。
#   重建版此前自造过「一月一朝」，又把 time 误读成时辰序号，两次都不对，此处按原版重写。
_TILI_NO_COURT = 40      # 身体不适
_TILI_EXHAUSTED = 10     # 体力不足


def _validate_shangchao(intent, state):
    """临朝（原版 xuanZhengDian 闸门逐条）：今天已动过 → 宣政殿空无一人；
    体力<10 → 体力不足；体力<40 → 身体不适；通过后扣 15/10/10 并置三道回合闸。"""
    uim = state.get("UserInfoManager") or {}
    # ① 今天已推进过（原版 userInfo.time>0）或本回合已临朝 → 宣政殿空无一人
    #
    # ⚠ 不要把 `noShangChaouiHe` 当上朝闸：原文 `QianChaoUI.onViewShow` 进殿**第一件事**
    #   就是 setUserInfo("noShangChaouiHe",0,!1) 把它清 0；置 1 只发生在
    #   `JinChenManager.xinggeEvent`（近臣性格事件，前提 jinChenOpen==1），
    #   解除靠性格事件结束后的 `xinggeFunc`。它是「近臣性格事」的闸，不是「上朝冷却」。
    import timesys
    t = timesys.time_num(uim)
    if t > 0:
        return False, ("宣政殿空无一人：今日已动过一步，大臣已散；"
                       "待明日（时辰归零）再升殿")
    if (uim.get("shangChao") or 0) == 1:
        return False, "陛下已在朝堂，尚未退朝，不可再次升殿"
    # ② 体力两档（原版顺序：先判 <40，再判 <10；两档措辞不同）
    tili = uim.get("tili")
    if isinstance(tili, (int, float)):
        if tili < _TILI_NO_COURT:
            if tili < _TILI_EXHAUSTED:
                return False, f"体力不足（{int(tili)}<{_TILI_EXHAUSTED}），请皇上保重龙体"
            return False, f"身体不适，无法进行早朝（体力 {int(tili)}<{_TILI_NO_COURT}）"
    intent["御批指引"] = ("临朝升殿:体力-15、健康-10、快乐-10;"
                         "今日不宜再临朝,当回合亦不可休息/游园")
    return True, {}


def _apply_shangchao(intent, state, info):
    uim = state.setdefault("UserInfoManager", {})
    for k, d in (("tili", -15), ("jiankang", -10), ("kuaile", -10)):
        cur = uim.get(k)
        if isinstance(cur, (int, float)):
            uim[k] = max(0, cur + d)
    # 原版实测 3/3（tools/replica/phase5/TURN_COURT_RUNTIME_FINDINGS.md）：
    # 进殿恰 4 差分：tili-15/jiankang-10/kuaile-10/**shangChao 0→1**；
    # noShangChaouiHe/noStudyHuiHe/noYiHongYuanHuiHe 保持 0——
    # 三闸只在 jinChenOpen==1 的近臣性格事件后才置（xinggeEvent），不进殿。
    uim["shangChao"] = 1
    intent["结算"] = {"体力": -15, "健康": -10, "快乐": -10, "shangChao": "0→1"}
    return info


def _validate_tuichao(intent, state):
    """退朝闸：须在朝堂（shangChao==1），无未批御笔。"""
    uim = state.get("UserInfoManager") or {}
    if (uim.get("shangChao") or 0) != 1:
        return False, "尚未升殿，无朝可退"
    intent["御批指引"] = "散朝归宫：time +1，scene 回宫城"
    return True, {}


def apply_tuichao(intent, state, info):
    """退朝（原版 xuanzheng 退 → MainManager.timePass+setScene(0)）：
    实测 3/3：time 0→1（经 ``_charge_time`` 统一推进）、scene 36→0、shangChao 归 0。"""
    uim = state.setdefault("UserInfoManager", {})
    uim["shangChao"] = 0
    state["currentScene"] = 0
    intent["结算"] = {"time": "+1（_charge_time 落账）", "scene": "36→0"}
    return info

def _find_army(state, aid):
    """按 id 找本国军团 data（原版 `userjunTuan[i].junTuanMap[j].data`）。"""
    for grp in (state.get("userjunTuan") or []):
        if not isinstance(grp, dict):
            continue
        for item in (grp.get("junTuanMap") or []):
            d = (item or {}).get("data") if isinstance(item, dict) else None
            if isinstance(d, dict) and d.get("id") == aid:
                return d
    return None


# 出征/攻城的六道闸（原版 `JunTuanManager.isAllowWar`，逐条搬）：
#   ① 主将 ② 将领数≥2 ③ 三军将领 ④ 战阵兵额 ⑤ 可用兵力 ⑥ 士气>5
# 回合上限 6（`fightTenResult(...,6)` / `fightHuiHeMax` 均写死）
def _war_gates(a):
    """返回不可战的原因列表（空列表=可战）。"""
    import mapview as _mv
    return _mv.army_brief(a)["不可战因"]


def _validate_chuzheng(intent, state):
    """出征（原版 `ChuZhengUI` → `JunTuanManager.isAllowWar` 六道闸）。

    重建版无战斗引擎，故本动作**只出御批指引**（`_GUIDE_ONLY_ACTIONS`）：
    校验六闸 + 目标城，给出「照此办理」的步骤与回合上限。
    """
    aid = _num(intent.get("army_id"))
    if isinstance(aid, bool) or not isinstance(aid, int):
        return False, "出征须指定军团（army_id）"
    a = _find_army(state, aid)
    if a is None:
        return False, f"查无此军团(id={aid})；或该军团不属本国"
    bad = _war_gates(a)
    if bad:
        return False, "士气不足，无法开战" if any("士气" in x for x in bad) \
            else f"军团尚不可战：{'；'.join(bad)}"
    tgt = _num(intent.get("city_id"))
    if isinstance(tgt, bool) or not isinstance(tgt, int):
        return False, "出征须指定目标城池（city_id）"
    city = next((c for c in (state.get("cityMap") or [])
                 if isinstance(c, dict) and c.get("id") == tgt), None)
    if city is None:
        return False, f"查无此城(id={tgt})"
    if _num(city.get("guishu")) == 1:
        return False, f"{city.get('name')} 已是我国属地，无须出征"
    import mapview as _mv
    intent["御批指引"] = (
        f"遣 {a.get('name') or a.get('roleName')} 率军出征 {city.get('name')}"
        f"（兵 {_num(a.get('jundui')):,}、士气 {_num(a.get('shiqi'))}）；"
        f"行军力 {_num(a.get('moveForce'))}，最多 {_mv.MAX_FIGHT_ROUNDS} 回合"
    )
    intent["战事"] = {"军团": a.get("name"), "目标": city.get("name"),
                     "上限回合": _mv.MAX_FIGHT_ROUNDS,
                     "守军": _num(city.get("jundui"))}
    return True, {"army": aid, "city": tgt}


def _validate_gongcheng(intent, state):
    """攻城（原版 `getCityFightResult` 纯权重随机 + 战后结算，**真写档**）。

    三档判定（逐条照抄 `war.py` 头注释）：
      惨败：双方 ×0.6，城不换手
      普通：双方 ×0.7，城归我方
      简单：双方 ×0.8，城归我方
    权重由守军数、守城总兵武/智决定 —— 城越空、总兵越弱，越容易「简单」攻克。
    """
    import war
    aid = _num(intent.get("army_id"))
    if isinstance(aid, bool) or not isinstance(aid, int):
        return False, "攻城须指定军团（army_id）"
    a = _find_army(state, aid)
    if a is None:
        return False, f"查无此军团(id={aid})；或该军团不属本国"
    bad = _war_gates(a)
    if bad:
        return False, "士气不足，无法开战" if any("士气" in x for x in bad) \
            else f"军团尚不可战：{'；'.join(bad)}"
    tgt = _num(intent.get("city_id"))
    if isinstance(tgt, bool) or not isinstance(tgt, int):
        return False, "攻城须指定目标城池（city_id）"
    city = war.find_city(state, tgt)
    if city is None:
        return False, f"查无此城(id={tgt})"
    if _num(city.get("guishu")) == 1:
        return False, f"{city.get('name')} 已是我国属地，无须攻城"

    fc = war.forecast(state, city)
    intent["御批指引"] = (
        f"攻 {city.get('name')}：我军 {_num(a.get('jundui')):,} 对守军 {fc['守军']:,}"
        f"（总兵 {fc['总兵'] or '缺'} 武{fc['总兵武力']}/智{fc['总兵智力']}）；"
        f"惨败 {fc['概率']['惨败']}% / 普通 {fc['概率']['普通']}% / 简单 {fc['概率']['简单']}%"
    )
    intent["战事"] = {"军团": a.get("name"), "目标": city.get("name"), **fc}
    return True, {"army": aid, "city": tgt, "forecast": fc}


def _apply_gongcheng(intent, state, info):
    """掷骰定三档 → 按原版系数扣兵 → 攻克则改 guishu，甩奏折战报。"""
    import war
    a = _find_army(state, info["army"])
    city = war.find_city(state, info["city"])
    if a is None or city is None:
        raise ValueError("军团或城池已不存在（档已变，请重新拟办）")
    zb = war.zongbing_of(state, city)
    outcome, w = war.roll_outcome(city, zb)
    r = war.settle(state, a, city, outcome, my_country=1)

    # 守将处置：攻克则押送京都（原版 cityBackToCaptial / otherRoleDead），
    # 惨败则守城总兵获功勋 +10（原文 roleDataUpdate(e.zongbing,"gongxun",10,!0)）
    note = ""
    if zb is not None:
        if r["易手"]:
            zb["city"] = 0
            zb["guanzhi"] = 0
            note = f"；守将 {zb.get('name')} 押送京都"
        else:
            zb["gongxun"] = _num(zb.get("gongxun")) + 10
            note = f"；守将 {zb.get('name')} 获功勋 +10"

    intent["结算"] = {
        "战报": ("我军英勇作战，" + str(city.get("name")) + "已被攻克占领。")
        if r["易手"] else (str(city.get("name")) + "守住了。"),
        "结果": outcome,
        "权重": w,
        "我军": f"{r['我军']['前']:,} → {r['我军']['后']:,}",
        "守军": f"{r['守军']['前']:,} → {r['守军']['后']:,}（折损 {r['守军']['折损']:,}）",
        "归属": r["归属"],
        "备注": note.lstrip("；"),
    }
    return info


def _validate_yizheng(intent, state):
    """议政插曲: yztype(0迟到/1议论/2罢朝) × choice(0惩/1宽) × 涉事朝臣。
    掷骰 (daode+huangwei+10*均忠诚)/15% 定成败,按 YIZHENG_TABLE 落 [稳定,皇威,忠诚]。"""
    yz = _num(intent.get("yztype"))
    if yz not in (0, 1, 2) or isinstance(yz, bool):
        return False, "yztype 须为 0迟到/1议论/2罢朝"
    choice = _num(intent.get("choice"))
    if choice not in (0, 1) or isinstance(choice, bool):
        return False, "choice 须为 0(惩戒)或 1(宽恕)"
    target = _num(intent.get("target_role"))
    if isinstance(target, bool) or not isinstance(target, int):
        return False, "target_role 必须是涉事官员 id"
    idx, role = _find_role(state, target)
    if role is None:
        return False, f"查无此官(id={target})"
    if role.get("type") != 1 or not role.get("guanzhi"):
        return False, "涉事者须是在职朝臣"
    spec = YIZHENG_TABLE[yz]
    intent["御批指引"] = (f"{spec['name']}插曲:{role.get('name')}——"
                         f"行「{spec['btn'][choice]}」,掷骰定成败,落朝局稳定/皇威/该官忠诚")
    return True, {"index": idx, "yztype": yz, "choice": choice}

def _apply_shangchao_stale(intent, state, info):
    """已由上方 _apply_shangchao 接管（含回合闸）；此副本留空壳，防旧 import 撞名。"""
    return info

def _apply_yizheng(intent, state, info):
    import random
    yz, choice, idx = info["yztype"], info["choice"], info["index"]
    spec = YIZHENG_TABLE[yz]
    # 掷骰: (daode + huangwei + 10*全体在职朝臣平均zhongcheng) / 15 %
    uim = state.get("UserInfoManager") or {}
    daode = uim.get("daode") or 0
    huangwei = uim.get("huangwei") or 0
    chaochen = _in_office_chaochen(state)
    avg_loy = (sum(r.get("zhongcheng") or 0 for r in chaochen) / len(chaochen)) if chaochen else 0
    p = (daode + huangwei + 10 * avg_loy) / 15.0
    # 罢朝无失败分支(原版 fail 为空),恒按 success 落
    success = True if yz == 2 else (random.random() * 100 < p)
    key = ("success" if success else "fail") + str(choice)
    delta = spec.get(key) or spec["success" + str(choice)]
    # 原版 updateReward=[朝局稳定Δ,皇威Δ,该官忠诚Δ]。
    # 但存档无全局 wending 键——朝局稳定=「皇威+在任均忠诚×5」实时近似(anchor.court_stability)。
    # 故「稳定Δ」落到它的真实驱动项:皇威 + 全体在职官员忠诚(各 +稳定Δ/10,钳 0..100),
    # 皇威Δ、该官忠诚Δ 仍按表直落——三者联动即改变 court_stability 的算值,朝局闸随动。
    chaochen = _in_office_chaochen(state)
    per_official = round(delta[0] / 10)
    if per_official:
        for r in chaochen:
            r["zhongcheng"] = _clamp((r.get("zhongcheng") or 0) + per_official, 0, 100)
    hw_cur = uim.get("huangwei")
    if isinstance(hw_cur, (int, float)):
        uim["huangwei"] = max(0, hw_cur + delta[1])
    role = state["roleManagr"]["dataMap"][idx]
    role["zhongcheng"] = _clamp((role.get("zhongcheng") or 0) + delta[2], 0, 100)
    # 结算回执(朱批浮层呈成败与文案)
    prompt = spec.get(("s" if success else "f") + str(choice)) or ""
    intent["结算"] = {"事件": spec["name"], "处置": spec["btn"][choice],
                    "掷骰": f"{p:.1f}%", "成败": "成" if success else "败",
                    "稳定": delta[0], "皇威": delta[1], "该官忠诚": delta[2],
                    "断语": prompt}
    return info


def _apply_linxing(intent, state, info):
    """临幸落档 —— 逐条对齐原版 `HouGongManager.chongXingFeiZi`（见
    docs/orig_deep/10-后宫与子嗣.md）：

        var i = MathUtils.indexRandom(6) + 8;          // 快乐 8~13
        ... i = i*o + (r?r[0]:0) + u;                  // 卡牌加成
        a.setUserInfoByMax("kuaile", cd_items[7], i);
        cdr1.cdr3.roleDataUpdate(e.id, "chongai", n);  // 宠爱（无卡时 n=0）
        var c = -1 * MathUtils.indexRandom(3);         // 健康 -0~-2
        a.setUserInfoByMax("jiankang", cd_items[5], c);
        ... "tili", cd_items[6], ...                   // 体力 +20

    此前实现有三处错：快乐上限写成 14、宠爱凭空造 3~8 随机、**体力符号反了(-5 应为 +20)**。
    原文宠爱在 `_linXing` 里固定 +5（chongXingFeiZi 的 n 无卡为 0），这里按「+5 基准」落。
    """
    import random
    role = state["roleManagr"]["dataMap"][info["index"]]
    uim = state.get("UserInfoManager")
    kuai = random.randint(8, 13)      # indexRandom(6)+8
    jian = random.randint(0, 2)       # -1*indexRandom(3)
    chong = 5                         # _linXing 里的固定 +5（卡牌加成不在离线档里）
    if isinstance(uim, dict):
        if isinstance(uim.get("kuaile"), (int, float)):
            uim["kuaile"] = _clamp(uim["kuaile"] + kuai, 0, 100)
        if isinstance(uim.get("jiankang"), (int, float)):
            uim["jiankang"] = _clamp(uim["jiankang"] - jian, 0, 100)
        if isinstance(uim.get("tili"), (int, float)):
            tmax = uim.get("tiliMax")
            uim["tili"] = (min(int(tmax), int(uim["tili"]) + 20)
                           if isinstance(tmax, (int, float))
                           else int(uim["tili"]) + 20)
    if isinstance(role.get("chongai"), (int, float)):
        role["chongai"] = role["chongai"] + chong
    # 原版 e.shiqincishu++（角色侧侍寝次数）+ e.jingyan += 1（经验）。
    # ⚠ 此前写成 shi__qin_ci_shu —— 该字符串在 bundle 里 0 命中，是自造字段，
    #   真实的 shiqincishu 永不增长。
    role["shiqincishu"] = int(role.get("shiqincishu") or 0) + 1
    if isinstance(role.get("jingyan"), (int, float)):
        role["jingyan"] = role["jingyan"] + 1
    uim0 = state.get("UserInfoManager") or {}
    if isinstance(uim0.get("linxing_num"), (int, float)):
        uim0["linxing_num"] = int(uim0["linxing_num"]) + 1
    intent["结算"] = {"快乐": kuai, "宠爱": chong, "健康损": jian, "体力": "+20"}
    return info


def _change_queen_seal(state, queen, grant, *, adjust_stats=True):
    """按 HgQuanliManager.setHgQuanli 同步存档、宠爱和额外势力。"""
    _queen_seal_record(state, create=True)["roleId"] = queen["id"] if grant else -1
    queen["hg_quanli"] = int(grant)
    favor = queen.get("chongai") or 0
    power = 0
    if adjust_stats:
        queen["chongai"] = max(0, favor + (50 if grant else -100))
        power = 25 if grant else -50
        queen["ext_effectPower"] = (queen.get("ext_effectPower") or 0) + power
    return {"册宝": "奉还" if grant else "收回", "皇后": queen["name"],
            "宠爱": queen["chongai"] - favor, "势力": power}


def _apply_hg_quanli(intent, state, info):
    queen = state["roleManagr"]["dataMap"][info["index"]]
    intent["结算"] = _change_queen_seal(state, queen, info["op"] == "restore")
    return info


def _apply_lihou(intent, state, info):
    """changeHuangHou 先行册立礼，再由 HgQuanliManager 授册宝。"""
    roles = state["roleManagr"]["dataMap"]
    new = roles[info["index"]]
    if (new.get("id") != info.get("target_id")
            or new.get("name") != info.get("target_name")):
        raise ValueError("册立对象在审批时已变更，请重新核对人选")
    old = roles[info["old_index"]] if info.get("old_index") is not None else None
    old_name = old.get("name") if isinstance(old, dict) else None
    if isinstance(old, dict):
        old["type"] = 2
        old["weifen"] = 11
        old["gongdian"] = -1
        # 收回旧后册宝，避免旧的皇后权限继续出现在后续月度事件和身份判断中。
        old["hg_quanli"] = 0
        if isinstance(old.get("chongai"), (int, float)):
            old["chongai"] = max(0, old["chongai"] - 100)
    new["weifen"] = 12
    if isinstance(new.get("chongai"), (int, float)):
        new["chongai"] = new["chongai"] + 50
    new["type"] = 4                     # ROLE_TYPE.QUEEN（存档实测皇后 type=4）
    new["gongdian"] = 0                 # 中宫 0 号殿
    # 原版 changeHuangHou 先加宠爱 +50，随后 HgQuanliManager.changeHgQuanli
    # 授册宝再加宠爱 +50、势力 +25，合计宠爱 +100。
    _change_queen_seal(state, new, True)
    uim = state.setdefault("UserInfoManager", {})
    number = max(int(uim.get("houquanId") or 0),
                 max((int(r.get("queen_idx") or 0) for r in roles
                      if isinstance(r, dict)), default=0)) + 1
    new["queen_idx"] = number
    uim["houquanId"] = number
    uim["liHou"] = 1
    if info.get("fee"):
        _spend(uim, info["fee"])
    intent["结算"] = {"立后": new.get("name"), "宠爱": "+100", "势力": "+25",
                     "册封礼": info["fee"], "册宝": "已授予新后",
                     "旧后": f"{old_name}降为贵嫔，宠爱减100" if old_name else "中宫新立"}
    return info

def _apply_feihou(intent, state, info):
    """废后 —— 原版降为 weifen=11 贵嫔。"""
    role = state["roleManagr"]["dataMap"][info["index"]]
    removed_seal = None
    if role.get("hg_quanli"):
        # 旧档没有 SaveDataType.HG_QUANLI 时，角色派生标记就是唯一册宝证据。
        # 废后须按 HgQuanliManager.setHgQuanli(false) 同步收宝与减宠爱/势力。
        removed_seal = _change_queen_seal(state, role, False)
    role["weifen"] = 11
    role["type"] = 2
    role["gongdian"] = -1
    role["hg_quanli"] = 0
    _queen_seal_record(state, create=True)["roleId"] = -1
    uim = state.get("UserInfoManager")
    if isinstance(uim, dict):
        uim["liHou"] = 0
    intent["结算"] = {"废后": role.get("name"), "降为": "贵嫔(weifen=11)"}
    if removed_seal:
        intent["结算"].update({
            "册宝": "已收回",
            "宠爱": removed_seal["宠爱"],
            "势力": removed_seal["势力"],
        })
    return info

def _apply_chuzhen(intent, state, info):
    """出诊：记 `chuZhenData`（原版字段名逐字对齐，24 回合过期）。

    原版记录形如：
      {"id":1,"taiYi":47,"illId":312,"bingState":0,"time":"盛乾 1年 三月-春 清晨 ",
       "info":"...","pi":false,"huihe":22}
    ⚠ 是 `taiYi` / `illId`，**不是** `taiyi` / `target`（审查 A 的 S3：
      字段名写错会让「御医已在出诊」的判定永远读不到 → 同一御医可无限重复派出）。
    """
    cz = state.setdefault("chuZhenData", [])
    if isinstance(cz, list):
        uim = state.get("UserInfoManager") or {}
        target_id = _num(intent.get("target_role"))
        cz.append({
            "id": (max([_num(x.get("id")) for x in cz if isinstance(x, dict)] or [0]) + 1),
            "taiYi": _num(intent.get("taiyi")),
            "illId": target_id,
            "bingState": 0,
            "time": f"{uim.get('_nianhao') or ''} {_num(uim.get('year'))}年 "
                    f"{_num(uim.get('month'))}月-{uim.get('season') or ''}",
            "info": intent.get("御批指引", ""),
            "pi": False,
            "huihe": 24,
        })
    return info

def _apply_zhaomu(intent, state, info):
    """征召御医：由原版角色生成器创建一名真实太医并收入名册。

    上限以现存 type=5 角色计；结算后人物立刻可在太医院点选，也会出现在
    `/api/state/ill`，不再只写一个无法参与出诊的计数或私有月份记号。
    """
    import rolegen

    roles = (state.setdefault("roleManagr", {})).setdefault("dataMap", [])
    cur = sum(1 for r in roles if isinstance(r, dict) and r.get("type") == RT_TAIYI
              and (r.get("shouming") or 1) > 0)
    if cur >= 10:
        raise ValueError(f"太医已满十人（现有 {cur}），无可再征")

    role = rolegen.Creator(state).create(RT_TAIYI)
    if (not isinstance(role, dict) or role.get("type") != RT_TAIYI
            or not role.get("id") or not role.get("name")):
        raise ValueError("征召御医未能入册")

    after = cur + 1
    intent["结算"] = {
        "征召御医": role["name"],
        "现有": f"{after}/10",
        "人物编号": role["id"],
    }
    return {**info, "cur": after, "new_id": role["id"], "new_name": role["name"]}

def _apply_waijiao_field(intent, state, key, delta=None, setval=None):
    """外交通用落档: 改 shiLiMap 该国字段。
    返回原 intent(回执面共用),原先误写成 return info——函数里无此名,外交六事必 NameError。"""
    c = _find_country(state, intent.get("country"))
    if not c:
        return intent
    if setval is not None:
        c[key] = setval
    elif delta is not None:
        c[key] = (c.get(key) or 0) + delta
    return intent


# shiLiMap 里各字段的**真实语义**（考据见 docs/orig_deep/12-军事外交.md）：
#   _diyi        敌意数值。>=950 死战 / >=800 交战 / >=600 厌恶
#                >=400 普通 / >=100 友善 / 其余 尊敬
#   _guanxi      按国家 id 下标存放的关系表 [[关系类型 0/1/2, 好感], ...]
#   waijiao      0/1 **布尔标记**「本月已外交」，原文 shiLiDataUpdate(id,"waijiao",1)，
#                月末 `if(waijiao>0) shiLiDataUpdate(...,-1)` 归零 —— **不是数值**
#   suoyao       0/1 **布尔标记**「本月已索要」，同上
#   suoYaoNum    索贡点数（数值），索贡消耗它
#   touxiang     **使者头像文件名**（原文拼 "waijiao/"+touxiang+".jpg"）—— 与投降无关
#   effect_power 战力；maoyi[] 通商剩余回合
#
# ⚠ 重建版此前把 waijiao/suoyao 当数值加、把 touxiang 当「投降」写 —— 全错；
#   真正的敌意 `_diyi` 反而一次没写过。此处按原文重写。
_DIYI_COMBAT = 800
_DIYI_WAR = 400


def _apply_diplomacy(intent, state, info):
    """外交六事真落档（逐条对齐原版数值，考据见 12-军事外交.md）。"""
    import random
    c = _find_country(state, intent.get("country"))
    if not c:
        return intent
    act = intent.get("action")
    name = c.get("name")
    diyi = int(c.get("_diyi") or 0)
    msg = {}

    if act == "lianyin":
        if random.randint(1, 6) <= 5:          # 原文远嫁约五成一
            c["_diyi"] = 500 if diyi >= _DIYI_COMBAT else diyi - 100
            msg = {"联姻": f"与{name}和亲", "敌意": f"{diyi}→{c['_diyi']}"}
        else:
            c["_diyi"] = diyi + 100
            msg = {"联姻": f"{name}拒婚", "敌意": f"{diyi}→{c['_diyi']}"}
    elif act == "waijiao":
        c["waijiao"] = 1
        msg = {"交涉": f"遣使与{name}交涉", "本月外交": "已用"}
    elif act == "lianmeng":
        # 项目未接卡牌层，按原版无卡普通路线结算：尊敬 30%、友善 10%，
        # 成约写双边好感 36，失败不改关系；普通路线不消耗皇威。
        if diyi >= _DIYI_WAR:
            return intent
        tier = "尊敬" if diyi < 100 else "友善"
        rate = 30 if tier == "尊敬" else 10
        roll = random.randrange(100)
        if roll < rate:
            _set_country_relation(state, c, 1, 36)
            uim = state.setdefault("UserInfoManager", {})
            relation_round = _finite_nonnegative_number(uim.get("huihe"))
            if relation_round is not None:
                c["relation_huihe"] = relation_round
            msg = {"结盟": f"与{name}结盟", "好感": 36,
                   "判定": f"{tier}成功率{rate}%，掷得{roll}"}
        else:
            msg = {"结盟": f"{name}希望保持中立，目前并不想与任何外国势力联盟。",
                   "关系": "未变",
                   "判定": f"{tier}成功率{rate}%，掷得{roll}"}
    elif act == "chenshu":
        # 原版：校验通过后只写双方关系 [2,36] 与关系元数据，不改敌意。
        _set_country_relation(state, c, 2, 36)
        uim = state.setdefault("UserInfoManager", {})
        relation_round = _finite_nonnegative_number(uim.get("huihe"))
        c["chenshu_duration"] = 1
        if relation_round is not None:
            c["relation_huihe"] = relation_round
            c["init_c_chenshu_start"] = relation_round
        msg = {"臣属": f"收{name}为臣属", "好感": 36,
               "敌意": f"{_fight_label(diyi)}（未改）"}
    elif act == "maoyi":
        c["waijiao"] = 1
        maoyi = c.get("maoyi")
        if not isinstance(maoyi, list):
            maoyi = []
        maoyi.append(12)                        # 原版占用大臣 12 回合
        c["maoyi"] = maoyi
        msg = {"通商": f"与{name}通商", "占用": "12回合"}
    elif act == "suoyao":
        cost = int(c.get("suoYaoNum") or 0)
        c["suoyao"] = 1
        if cost > 0:
            c["suoYaoNum"] = max(0, cost - 1)
        c["_diyi"] = diyi + random.randint(10, 15)
        uim = state.setdefault("UserInfoManager", {})
        if isinstance(uim.get("effect_power"), (int, float)):
            uim["effect_power"] = uim["effect_power"] + 50
        msg = {"索贡": f"向{name}索要", "敌意": f"{diyi}→{c['_diyi']}"}

    intent["结算"] = msg
    return intent


def _charge_time(intent, state):
    """动作收尾：推进一个时辰（原版每个动作末尾的 timelapse → setTime("")）。

    * 只有登记在 ``TIME_COST`` 的动作才计时；御批指引类不消耗时间。
    * 睡一天走「过一天」语义（+4）：必定跨天，并跑一次月度结算。
    * 普通行动跨过深夜和「过一天」共用 ``timesys.elapse``，年月和世界各结算一次。

    结果写进 ``intent["结算"]["时辰"]``，界面直接可见。
    """
    action = intent.get("action")
    if action not in TIME_COST:
        return None
    import timesys
    if action == "shuiyitian":
        res = timesys.advance_month(state)
    else:
        res = timesys.elapse(state)
    if isinstance(intent.get("结算"), dict):
        intent["结算"]["时辰"] = f"{res.get('时辰名')}（今日余 {res.get('今日剩余')} 步）"
    else:
        intent["结算"] = {"时辰": f"{res.get('时辰名')}（今日余 {res.get('今日剩余')} 步）"}
    if res.get("跨天") and isinstance(intent.get("结算"), dict):
        after = res["跨天后"]
        intent["结算"]["跨天"] = f"已入{after['年']}年{after['月'] + 1}月，世界事务已结算"
        intent["结算"]["月结"] = res["月结"]
    return res


def apply(intent, state, check=None):
    before = deepcopy(state)
    before_intent = deepcopy(intent)
    try:
        info = _apply_inner(intent, state, check)
        # 体力归零 → 晕倒惩罚（原版 tiLiPunish），与动作和时间一起提交。
        _charge_faint(intent, state)
        _charge_time(intent, state)
        _sync_study_outcome(intent, state)
        return info
    except Exception:
        # save_store 可在同批中继续办理后续拟办，失败行动不得遗留扣款或奖励。
        state.clear()
        state.update(before)
        intent.clear()
        intent.update(before_intent)
        raise


def _charge_faint(intent, state):
    """动作后判体力归零，触发一次晕倒惩罚（原版 tiLiPunish）。"""
    try:
        import timesys
        res = timesys.faint_check(state)
    except Exception as exc:                      # 惩罚失败不能回滚已落的账
        if isinstance(intent.get("结算"), dict):
            intent["结算"]["晕倒失败"] = f"{type(exc).__name__}: {exc}"
        return None
    if not res:
        return None
    if not isinstance(intent.get("结算"), dict):
        intent["结算"] = {}
    intent["结算"]["晕倒"] = (f"体力 {res['体力']}·健康 {res['健康']:+d}·寿元 {res['寿元']:+d}"
                          if res.get("寿元") else f"体力 {res['体力']}·健康 {res['健康']:+d}")
    intent["结算"]["晕倒台词"] = res.get("台词")
    return res


def _sync_study_outcome(intent, state):
    """Expose the committed body/time values after faint and monthly settlement."""
    settlement = intent.get("结算")
    if not isinstance(settlement, dict):
        return
    fainted = "晕倒" in settlement
    if intent.get("action") != "palace_study" and not fainted:
        return
    uim = (state or {}).get("UserInfoManager") or {}
    if "tili" in uim:
        settlement["当前体力"] = uim["tili"]
    if fainted and "jiankang" in uim:
        settlement["健康"] = uim["jiankang"]
    if fainted and "shouming" in uim:
        settlement["寿元"] = uim["shouming"]


def _apply_inner(intent, state, check=None):
    """落档。真正的动作体在 `APPLIERS` 里；这里只做分发与兜底。

    三类落档面（2026-11-15 物理拆分后写在一处，省得再靠读 if/elif 猜）：

        NOOP       路线甲/乙：不落档，校验器给的 `御批指引` 就是结算面
        APPLIERS   有专属函数：后宫 / 衙门 / 外交 / 攻城 / 上朝 / 休息 …
        其它       通用属性写回（`adjust_*`），由 `_apply_role_attr` 处理
    """
    if check is not None and intent.get("action") in ("lihou", "feihou", "hg_quanli"):
        ok, info = validate(intent, state)
        if ok and info != check:
            raise ValueError("宫籍或册宝归属有变，请重新核对")
    else:
        ok, info = validate(intent, state) if check is None else (True, check)
    if not ok:
        raise ValueError(info)
    fn = APPLIERS.get(intent.get("action"))
    if fn is NOOP:
        return info
    if fn is not None:
        return fn(intent, state, info)
    return _apply_role_attr(intent, state, info)


def _apply_role_attr(intent, state, info):
    """通用属性写回：`info` 里带 index/new 才动档，否则原样返回。

    兜底分支只服务 `adjust_*` 通用路；info 无 index 说明该动作没有落档面。
    """
    if isinstance(info, dict):
        if "index" not in info:
            return info
        role = state["roleManagr"]["dataMap"][info["index"]]
        spec = ACTIONS[intent["action"]]
        if spec.get("is_list"):
            li = list(role[info["field"]])
            pi = int(intent.get("paixi_index", 0))
            li[pi] = info["new"]
            role[info["field"]] = li
        else:
            role[info["field"]] = info["new"]
    return info


def _apply_anquan_check(intent, state, info):
    """宫禁安检：原版 `safeCheck` 是「安检剩余回合」，>0 期间百官惶恐（提高叛变触发率）。

    朱批一次置 6 回合；结束后归 0，才轮到「均忠<50 → 每月刺杀」那条口子。
    """
    uim = state.setdefault("UserInfoManager", {})
    uim["safeCheck"] = 6
    intent["结算"] = {"安检": "已遣禁军彻查宫禁（6回合）",
                     "效果": "期间百官惶恐，叛变触发率上升"}
    return info


def _apply_kejuxuanju(intent, state, info):
    """科举/选秀：原版 EventLockMap 计数闸，朱批一次计一次。"""
    op = intent.get("op") or "kejv"
    elm = state.setdefault("EventLockMap", {})
    if isinstance(elm.get("dataCfg"), dict):
        elm = elm["dataCfg"]
    key = "xuanXiuNum" if op == "xuanxiu" else "keJuNum"
    elm[key] = (int(elm.get(key) or 0) + 1)
    intent["结算"] = {"科举" if op == "kejv" else "选秀": f"本月第 {elm[key]} 次"}
    if op == "xuanxiu":
        import harem
        intent["结算"].update(harem.begin_selection(state))
    return info


def _validate_select_consort(intent, state):
    import harem
    return harem.validate_selection(intent, state)


def _apply_select_consort(intent, state, info):
    import harem
    return harem.apply_selection(intent, state, info)


# ============================================================
# 动作注册表 —— 「一个动作对应哪个校验器/应用器」现在是一张可查的表
# ============================================================
# 为什么值得单列：原先这层映射写在 `validate()` 体内的局部 `_V` 字典里，
# 应用侧则是一串 30 多个 `if action == ...`。想知道「这条动作落档落在哪」
# 只能通读 2,300 行。表化之后 `core/actions/contract.py` 可以按名字核对覆盖率。

#: 校验器：action → fn(intent, state) -> (ok, info)
#: 三道门（准奏预留 / 权限 / 在职）在 `validate()` 里统一判，表里只放专属校验。
VALIDATORS = {
    "chufa_case": _validate_chufa,
    "appoint": _validate_appoint,
    "dismiss": _validate_dismiss,
    "adjust_salary": _validate_salary,
    "adjust_tax": _validate_tax,
    "faction_action": _validate_faction,
    "adjust_rank": _validate_rank,
    "caipan_buy": _validate_caipan,
    "yiguan_intel": _validate_intel,
    "linxing": _validate_linxing,
    "xiuxi": _validate_rest,
    "shuiyitian": _validate_rest,
    "youyuan": _validate_rest,
    "chuzheng": _validate_chuzheng,
    "gongcheng": _validate_gongcheng,
    "lihou": _validate_lihou,
    "feihou": _validate_feihou,
    "hg_quanli": _validate_hg_quanli,
    "chuzhen": _validate_chuzhen,
    "zhaomu_taiyi": _validate_zhaomu,
    "lianyao": _validate_lianyao,
    "zeshi": _validate_zeshi,
    "lichu": _validate_lichu,
    "chajan": _validate_chajan,
    "paiqian_yushi": _validate_paiqian,
    "waijiao": _validate_waijiao,
    "lianyin": _validate_lianyin,
    "lianmeng": _validate_lianmeng,
    "chenshu": _validate_chenshu,
    "maoyi": _validate_maoyi,
    "suoyao": _validate_suoyao,
    "kejuxuanju": _validate_keju,
    "select_consort": _validate_select_consort,
    "anquan_check": _validate_anquan,
    "shangchao": _validate_shangchao,
    "tuichao": _validate_tuichao,
    "yizheng": _validate_yizheng,
    "palace_study": _validate_palace_study,
    "fanren_shifang": _validate_fanren_shifang,
    "fanren_chusi": _validate_fanren_chusi,
    "fanren_zhemo": _validate_fanren_zhemo,
    "fanren_shouya": _validate_fanren_shouya,
}

#: 应用器哨兵：该动作不落档（路线甲/乙，指引即结算面）
NOOP = "__noop__"

#: 应用器：action → fn(intent, state, info) | NOOP
APPLIERS = {
    # 后宫 / 宗人府 / 西殿
    "lihou": _apply_lihou,
    "feihou": _apply_feihou,
    "hg_quanli": _apply_hg_quanli,
    "lichu": _apply_lichu,
    "palace_study": _apply_palace_study,
    # 衙门 · 天牢
    "fanren_shifang": _apply_fanren_shifang,
    "fanren_chusi": _apply_fanren_chusi,
    "fanren_zhemo": _apply_fanren_zhemo,
    "fanren_shouya": _apply_fanren_shouya,
    # 太医院
    "chuzhen": _apply_chuzhen,
    "zhaomu_taiyi": _apply_zhaomu,
    # 宣政殿外交（6 个动作共用一条落档路径：shiLiMap 真实字段）
    "waijiao": _apply_diplomacy,
    "lianyin": _apply_diplomacy,
    "lianmeng": _apply_diplomacy,
    "chenshu": _apply_diplomacy,
    "suoyao": _apply_diplomacy,
    "maoyi": _apply_diplomacy,
    # 上朝 / 议政 / 攻城 / 临幸 / 弹劾
    "shangchao": _apply_shangchao,
    "tuichao": apply_tuichao,
    "yizheng": _apply_yizheng,
    "gongcheng": _apply_gongcheng,
    "linxing": _apply_linxing,
    "chufa_case": _apply_chufa,
    # 户部/吏部/派系/内廷
    "adjust_salary": _apply_salary,
    "adjust_tax": _apply_tax,
    "adjust_rank": _apply_rank,
    "caipan_buy": _apply_caipan,
    "yiguan_intel": _apply_intel,
    # 休息三路
    "xiuxi": _apply_rest,
    "shuiyitian": _apply_rest,
    "youyuan": _apply_rest,
    # 计数闸 / 置位类
    "anquan_check": _apply_anquan_check,
    "kejuxuanju": _apply_kejuxuanju,
    "select_consort": _apply_select_consort,
    "zeshi": _apply_zeshi,
    # 路线甲/乙：不落档
    "appoint": NOOP,
    "dismiss": NOOP,
    "faction_action": NOOP,
    "chuzheng": NOOP,
    "chajan": NOOP,
    "paiqian_yushi": NOOP,
    "zongren": NOOP,
    "lianyao": NOOP,
}


def registry_audit():
    """注册表自检：每个允许的动作都得能查到「怎么校验」和「落不落档」。

    返回 `{"missing_validator": [...], "missing_applier": [...], "noop": [...]}`。
    `noop` 不是问题——它是"指引即结算面"的那一类，列出来是为了别被误当漏项。
    """
    allowed = set()
    for acts in PERMISSIONS.values():
        allowed |= set(acts)
    missing_v = sorted(a for a in allowed
                       if a not in VALIDATORS and a not in ACTIONS and a != "zongren")
    missing_a = sorted(a for a in allowed if a not in APPLIERS and a not in ACTIONS)
    return {"missing_validator": missing_v,
            "missing_applier": missing_a,
            "noop": sorted(a for a, v in APPLIERS.items() if v is NOOP)}

if __name__ == "__main__":
    print("动作表:", json.dumps(ACTIONS, ensure_ascii=False, indent=1))
    print("权限表:", json.dumps(PERMISSIONS, ensure_ascii=False, indent=1))
    print("弹劾处置:", "/".join(CHUFU_VERDICTS), "刑:", "/".join(CHUFU_PUNISH))
