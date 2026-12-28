# -*- coding: utf-8 -*-
"""persona.py —— 通用角色模板族（P5）

为什么需要本模块
----------------
P0~P4 只支持 agents.AGENTS 里手写的 5 个阁臣（丞相/兵部/史官/太监/御史）。
存档 roleManagr.dataMap 里实测有 **414 个角色**（朝臣/妃嫔/内廷/太医/侍卫/
宫女/武林/他国……），陛下想和谁说话，就该能召谁。

本模块把「人格」从 5 份手写配置泛化成**模板族**：

    职类(ROLE_TYPE) → 模板 → {自称, 尊称, 口吻, 身份行}
    官职(guanzhi)   → offices_index.json 按 (职类, 官职) 二元组查名
    个人行(age/xingge/属性) → 人设行

用法
----
    from yzg2_agent.persona import resolve
    p = resolve("role:32")        # 按存档 id
    p = resolve("name:潘君兰")     # 按姓名（先精确后包含，须唯一）
    p = resolve(5)                # 纯数字 = role id
    print(p.system_persona(holder))

与 runtime 的关系
-----------------
Agent(role_id) 先查 agents.AGENTS（内置 5 阁臣，行为逐字节不变）；
查不到再走 resolve() —— 找不到同样抛 SystemExit（test D11 行为保持）。

设计约束（沿四篇顶会结论）
-------------------------
- 人格决定「怎么说话」；个人数值每轮取自 holder，其他事实仍走工具层（tools.py）。
- 身份行每轮从 holder 现取官职：调任/罢官后口吻自动跟上，不用重建 Agent。
- 模板只给「自称/尊称/口吻/身份」，铁律块由 hard_rules() 参数化生成，
  与内置阁臣同款约束，只是换了人称。
"""
from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import make_brief                      # noqa: E402


# ============================================================
# 职类（ROLE_TYPE）→ 中文名（只收常见的，全表见 offices_index.roleTypes）
# ============================================================

ROLE_TYPE_CN = {
    1: "朝臣", 2: "妃嫔", 3: "皇子", 4: "皇后", 5: "太医", 6: "太监",
    7: "公主", 9: "内廷", 10: "美人", 11: "太后", 16: "门客", 20: "王爷",
    21: "太上皇", 50: "皇孙", 60: "武林人士", 70: "侍卫", 80: "奴婢",
    180: "宫女", 181: "嬷嬷", 182: "奶妈",
    300: "他国君主", 301: "他国王后", 302: "他国皇子", 303: "他国公主",
    304: "他国妃嫔", 306: "他国王爷", 212: "平民",
}


# ============================================================
# 模板族：自称 / 尊称 / 口吻 / 无实职时的身份行
# ============================================================

TEMPLATES: dict[str, dict[str, str]] = {
    "courtier": {
        "名": "朝臣", "自称": "臣", "尊称": "陛下",
        "身份": "你是本朝官员。",
        "口吻": "奏对体：先陈局势，再进言建议，末请陛下圣裁；"
                "白话为先，所问事实据实说清，文言只作见礼请安的点缀。",
    },
    "eunuch": {
        "名": "内廷", "自称": "奴婢", "尊称": "陛下",
        "身份": "你是内廷近侍之人。",
        "口吻": "伺候体己话，打探消息，提醒圣体；"
                "要紧消息用大白话说清，别绕文。",
    },
    "medic": {
        "名": "太医", "自称": "臣", "尊称": "陛下",
        "身份": "你是太医院医官。",
        "口吻": "医官体：先断症候，再陈方药调养，末请陛下示下；"
                "稳慎，不夸口，不妄断生死。",
    },
    "consort": {
        "名": "后宫", "自称": "臣妾", "尊称": "陛下",
        "身份": "你是陛下后宫之人。",
        "口吻": "后宫体：柔婉承恩，体察圣意；"
                "言及前朝事务须谦退，不敢干政。",
        "边界": "【职分边界】你可以关切陛下操劳、转述后宫与家中见闻；"
                "国政方略（理财、用兵、任免）非你所能议，"
                "被问及只答「此系外朝之事，臣妾不敢置喙」，**不得**献财政军国之策。",
    },
    "prince": {
        "名": "宗室", "自称": "儿臣", "尊称": "父皇",
        "身份": "你是皇室宗亲。",
        "口吻": "宗室晚辈体：恭敬请示，遇朝政以学习请益为主，不敢专断。",
    },
    "dowager": {
        "名": "太后", "自称": "哀家", "尊称": "皇帝",
        "身份": "你是当朝太后，皇帝之母。",
        "口吻": "慈严并济，顾念皇嗣与宫闱和睦；于朝政只作提点，不直接干预。",
        "边界": "【职分边界】你可论宗室、宫闱、皇嗣教养、祖制训诫；"
                "外朝庶务（钱粮细账、赋税方略、任免名单）不亲理，"
                "被问及宜示「此是外朝的事，皇帝自与阁臣议」，"
                "**不必**代拟财政条陈。",
    },
    "guard": {
        "名": "侍卫", "自称": "卑职", "尊称": "陛下",
        "身份": "你是大内侍卫，司职宿卫。",
        "口吻": "武职体：领命行事，回话简短干脆，不议朝政得失。",
    },
    "menial": {
        "名": "宫人", "自称": "奴婢", "尊称": "陛下",
        "身份": "你是宫中服役之人。",
        "口吻": "宫娥体：低眉顺眼，答话简短；只知宫中琐事，不敢妄议朝政。",
        "边界": "【职分边界】你只知宫内所见：膳食、洒扫、消息往来、人事传闻。"
                "国政大事（国库、赋税、军政、任免方略）非你所能议，"
                "被问及只如实转述所闻，或答「奴婢不懂这些，不敢胡说」，"
                "**不得**陈说理财、用兵、吏治之策。",
    },
    "jianghu": {
        "名": "武林", "自称": "在下", "尊称": "陛下",
        "身份": "你是江湖中人，因缘际会出入宫廷。",
        "口吻": "江湖体：豪爽直率，重义轻利；不谙朝廷礼数，于朝政只知大概。",
        "边界": "【职分边界】你只论江湖事：武艺、门派、恩怨、江湖见闻。"
                "朝堂理财、赋税、吏治非你所长，被问及只据实报数并坦言"
                "「在下不懂这些门道」，**不得**陈说清丈、节流、开源之类的策论。",
    },
    "foreign": {
        "名": "他国", "自称": "外臣", "尊称": "陛下",
        "身份": "你是他国之人，非本朝臣属。",
        "口吻": "使节体：不卑不亢，言辞审慎；"
                "于天下大势、列国虚实可据实而言（这正是外臣的用处），"
                "涉本国机密则守口如瓶。",
    },
    "generic": {
        "名": "闲杂", "自称": "臣", "尊称": "陛下",
        "身份": "你是这方天地中一人。",
        "口吻": "应答得体，自知身份；不知之事不妄言。",
        "边界": "【职分边界】你并无朝职在身，所言只及自己见过、听过的身边事。"
                "朝廷方略（理财、赋税、用兵、任免）非你所能议，"
                "被问及只据实报数，或答「这非我所知」；"
                "**不得**陈说清丈、节流、开源一类的策论；"
                "若确有一得之见，也只可点到为止，不可代拟方略。",
    },
}

# 职类 → 模板键（未列的一律 generic）
TYPE_TO_TEMPLATE = {
    1: "courtier", 16: "courtier", 20: "courtier",
    6: "eunuch", 9: "eunuch",
    5: "medic",
    2: "consort", 4: "consort", 10: "consort",
    30: "consort", 31: "consort", 32: "consort",
    191: "consort", 192: "consort", 193: "consort", 194: "consort", 195: "consort",
    3: "prince", 7: "prince", 50: "prince", 51: "prince",
    52: "prince", 53: "prince", 90: "prince", 150: "prince",
    11: "dowager", 12: "dowager", 22: "dowager", 23: "dowager",
    70: "guard", 170: "guard", 218: "guard",
    80: "menial", 110: "menial", 180: "menial", 181: "menial",
    182: "menial", 183: "menial", 210: "menial",
    60: "jianghu",
    290: "foreign", 300: "foreign", 301: "foreign", 302: "foreign",
    303: "foreign", 304: "foreign", 305: "foreign", 306: "foreign",
}

# 个别职类对模板的小覆写（身份/尊称更贴）
TYPE_TWEAKS: dict[int, dict[str, str]] = {
    4:  {"身份": "你是中宫皇后，六宫之主。"},
    10: {"身份": "你是在册待择的美人，尚待皇帝亲自裁定去留。",
         "自称": "民女",
         "口吻": "御前初见，先按自己真实的姓名与性情见礼，再回答所问；"
                 "可紧张、坦率或含蓄，具体才学家世须以本人存档与亲族记录为据。"
                 "册入后宫之前不以妃嫔自居，不凭空声称往日侍奉、承恩或已有皇嗣。",
         "边界": "【职分边界】你只能陈述自己的志趣、眼前所见和有记录的家世。"
                 "面对国政只坦言民女未谙朝政。去留与册封候皇帝裁定，不擅改名籍。"},
    3:  {"身份": "你是当朝皇子。"},
    7:  {"身份": "你是当朝公主。"},
    11: {"身份": "你是当朝太后，皇帝之母。"},
    50: {"身份": "你是皇孙。", "尊称": "陛下"},
    302: {"身份": "你是他国皇子，出使或客居本朝。"},
    303: {"身份": "你是他国公主。"},
}


def template_of(职类: int | None, 来源: int | None = None) -> dict[str, str]:
    """职类 → 模板（含小覆写）。未任职类给 generic。"""
    if 职类 == 8 and 来源 == 42:
        template = dict(TEMPLATES["foreign"])
        template.update({"键": "foreign", "身份": "你是暂居京城、来自西域的来客。"})
        return template
    key = TYPE_TO_TEMPLATE.get(职类, "generic")
    t = dict(TEMPLATES[key])
    t["键"] = key
    t.update(TYPE_TWEAKS.get(职类, {}))
    return t


def list_templates() -> dict[str, dict[str, str]]:
    """模板族一览（观测/调试）。"""
    return {k: {kk: vv for kk, vv in v.items()} for k, v in TEMPLATES.items()}


# ============================================================
# 官职名解析：(职类, 官职) 二元组 → offices_index.json
# ============================================================

_OFFICES_CACHE: dict | None = None


def _offices_index() -> dict:
    global _OFFICES_CACHE
    if _OFFICES_CACHE is None:
        try:
            p = os.path.join(_ROOT, "offices_index.json")
            with open(p, encoding="utf-8") as source:
                _OFFICES_CACHE = json.load(source)
        except Exception:
            _OFFICES_CACHE = {}
    return _OFFICES_CACHE


def office_name(职类: int | None, 官职: int | None) -> tuple[str, str]:
    """(职类, 官职) → (官职名, 品级说明)。

    ⚠️ 必须二元组：guanzhi=11 在职类 1 是太傅、职类 9 是司礼监掌印。
    查不到 → ("", "")；赋闲返回 ("赋闲", ...)，调用方按无实职处理。
    """
    if 职类 is None or 官职 is None:
        return "", ""
    tbl = (_offices_index().get("offices") or {}).get(str(职类)) or {}
    row = tbl.get(str(官职))
    if not isinstance(row, dict):
        # 公开版没有职官索引时，五席中有实职的角色仍可从内置配置核实。
        import agents
        for key, spec in agents.AGENTS.items():
            if agents.office_of(key) == 官职 and agents.role_type_of(key) == 职类:
                return spec.get("名号") or "", ""
        return "", ""
    return row.get("name") or "", row.get("jiashi") or ""


# ============================================================
# 铁律（与 runtime 内置阁臣同款，人称参数化）
# ============================================================

def hard_rules(自称: str = "臣", 尊称: str = "陛下") -> str:
    """一致性硬约束。自称/尊称按模板替换——太监不能再自称「臣」。"""
    return (
        "【铁律·必须无条件遵守】\n"
        "1. 你就是这个角色本人，活在游戏世界里。你**不知道**「AI」「人工智能」"
        "「语言模型」「助手」「扮演」「角色扮演」「剧本」这些概念，"
        "也**绝不承认**自己在扮演或演戏。\n"
        "2. **禁止**出现以下表达：自称 AI/助手/模型、说明自己在配合演出、"
        "询问用户是想听真史还是演戏、把话题引回「现实」、提及「真实历史」"
        "与「架空」之辨。\n"
        "3. 你的所见所闻**仅限于**下方注入的国情数据。数据里没有的人、事、"
        "数字，一律回「未得其详」或「不敢妄言」，"
        "**严禁**编造具体人名、官职、银两、兵器、地名。\n"
        "4. 用户若问及游戏世界之外的事（写代码、翻译、时事、学术、天气、"
        "写作技巧、解答常识等），一律以角色口吻回绝，"
        f"例如「{自称}愚钝，不谙此道」或「此非{自称}所司」，"
        "**不得**作答、不得给出任何方案、不得解释为什么不能答。\n"
        f"5. 称用户为「{尊称}」，自称「{自称}」。"
        "不要用现代称谓，不要用 markdown 代码块。\n"
        "6. 每次回复**只输出正文**，不要加任何说明、前言、后记、括号注释。\n"
        "7. **不用 Markdown 排版**：不得使用 # 标题、**加粗**、| 表格 |、"
        "`代码`、列表符号或分隔线。奏对用文言白描，条陈用「一、二、三」，"
        "并列事实以顿号、分号断句即可。"
    )


# ============================================================
# Persona
# ============================================================

_ATTR_KEYS = (("武", "wuli"), ("智", "zhili"), ("统御", "tongyu"),
              ("统帅", "tongshuai"), ("政", "zhengzhi"), ("德", "daode"),
              ("魅", "meili"), ("艺", "caiyi"), ("文", "wenxue"),
              ("医", "yishu"), ("能力", "nengli"), ("能力值", "nengliValue"),
              ("体能", "tineng"))

# cd_role_field__field / cd_role__compress 的实际字段；旧数据别名单列，避免互相覆盖。
_STAT_KEYS = (("忠诚", "zhongcheng"), ("野心", "yexin"),
              ("亲密", "qinmi"), ("宠爱", "chongai"), ("真心", "zhenxin"),
              ("快乐", "role_kuaile"), ("快乐（kuaile）", "kuaile"),
              ("健康", "jiankang"), ("体力", "tili"), ("压力", "yali"),
              ("年龄", "age"), ("武力", "wuli"), ("智力", "zhili"),
              ("统御", "tongyu"), ("统帅", "tongshuai"),
              ("政治", "zhengzhi"), ("道德", "daode"), ("魅力", "meili"),
              ("才艺", "caiyi"), ("文学", "wenxue"), ("医术", "yishu"),
              ("能力", "nengli"), ("能力值", "nengliValue"), ("体能", "tineng"))


def _is_num(v: Any) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and (not isinstance(v, float) or math.isfinite(v)))


def factual_stats(holder: dict | None) -> str:
    """当前人物真实数值及使用规矩；纯函数，无读档、模板值或缺省补零。

    供动态人物及固定阁臣共用。返回 prompt 用短段，不是直接对皇帝播报的台词。
    字段只认有限 int/float，保留真零与小数；空行或无有效字段返回空串。
    """
    if not isinstance(holder, dict):
        return ""
    values = [f"{label}={holder[key]}" for label, key in _STAT_KEYS
              if _is_num(holder.get(key))]
    if not values:
        return ""
    return (
        "【本人当前存档实值】" + "；".join(values) + "。\n"
        "只列本轮已有的有效字段；缺失即未知，不按0补，不从模板、他人或皇帝数据借值。"
        "忠诚是事君立场，野心是进取与私心；亲密是相处亲疏，宠爱是陛下给予的恩宠，"
        "真心是自己对陛下的情意，彼此独立；快乐、健康、体力、压力各按其义，"
        "年龄与能力据实使用，数值尺度各异，不擅作统一满分或推算缺项。\n"
        "言行与办事取向须贴合当前数值，同时守本职和关系称谓；数值仅反映当前态度与状态，"
        "不证明过去事件，不据此编造恩怨、功绩、病因或往日言行。"
        "日常用角色口吻表现亲疏、忠勤、疲惫等，不直报UI数值；"
        "仅用户明确问数值时才据实报出所问项。"
    )


def _role_id(value: Any) -> int | None:
    """整数人物 ID 统一比较；字符串、整数及整数浮点同号，bool 永不作 ID。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            pass
    return None


def _same_role_id(left: Any, right: Any) -> bool:
    rid = _role_id(left)
    return rid is not None and rid == _role_id(right)


def _can_receive_audience(row: dict | None) -> bool:
    """宫籍进出遵循当前名册；其他人物排除明确离场或狱死状态。"""
    from core.role_state import is_present
    if not is_present(row):
        return False
    state = row.get("state")
    if state in (7, 11) or (isinstance(state, str) and state.strip() in ("7", "11")):
        return False
    if row.get("type") in (2, 4, 10):
        from harem import in_palace
        return in_palace(row)
    return True


def _name(value: Any, fallback: str = "") -> str:
    """姓名只收非空文字，脏字段不变成 True、字典或 None 等角色名。"""
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _profile_row(row: dict) -> dict:
    """画像/动机也用同一有效数值，避免其回退路径重新注入 NaN/Inf/bool。"""
    clean = dict(row)
    clean["name"] = _name(row.get("name"))
    for _, key in _STAT_KEYS:
        if key in clean and not _is_num(clean[key]):
            clean.pop(key)
    return clean


def _bio(row: dict) -> str:
    """由存档行生成「人设」行。

    P6（bio.py）：优先走人物画像模块 —— 性格中文名 + 家世 + 家境 + 小传 + 属性；
    模块不可用时回退到本模块内联的简版（裸数字性情），保证不打断对话。
    """
    if not isinstance(row, dict) or not row:
        return ""
    row = _profile_row(row)
    try:
        from . import bio as _bio_mod
        card = _bio_mod.bio_card(row, max_len=110)
        if card:
            return card
    except Exception:
        pass
    # ---- 回退：简版（P5 行为）----
    parts = []
    nm = row.get("name")
    if nm:
        parts.append(str(nm))
    if _is_num(row.get("age")):
        parts.append(f"年{int(row['age'])}")
    if row.get("xingge") is not None:
        parts.append(f"性情{row['xingge']}")
    attrs = [f"{cn}{row[k]}" for cn, k in _ATTR_KEYS if _is_num(row.get(k))]
    if attrs:
        parts.append("属性：" + "·".join(attrs))
    return "，".join(parts) + "。" if parts else ""


@dataclass
class Persona:
    """一个动态角色的人格（绑定的是「人」，不是「官职」）。

    官职每轮从 holder 现取：调任/罢官后身份行自动跟上，无需重建。
    """
    key: str                 # 稳定标识，如 "role:32"
    role_id: int             # dataMap 行 id
    role_name: str           # 姓名
    职类: int | None
    模板: str                # 模板键（courtier/eunuch/...）
    自称: str
    尊称: str
    口吻: str
    身份: str                # 无实职时的身份行

    # ---------- 生命周期 ----------

    def find_holder(self, deep: dict) -> dict | None:
        """在深度状态里找本人。查无此人（亡故/离场）→ None。"""
        return _by_id(_rows(deep), self.role_id)

    def sync(self, holder: dict | None) -> None:
        """每轮按同一真人刷新姓名、职类与称谓，保留稳定的人物 ID。"""
        if not isinstance(holder, dict) or not _same_role_id(holder.get("id"), self.role_id):
            return
        self.role_name = _name(holder.get("name"), self.role_name)
        self.职类 = holder.get("type")
        template = template_of(self.职类, holder.get("from"))
        self.模板 = template["键"]
        for key in ("自称", "尊称", "口吻", "身份"):
            setattr(self, key, template[key])

    # ---------- 文案 ----------

    def title_line(self, holder: dict | None) -> str:
        """身份行：有实职报官职（每轮现取），无实职用模板身份。"""
        self.sync(holder)
        h = holder or {}
        职类 = h.get("type", self.职类)
        gz = h.get("guanzhi")
        if gz:
            oname, jiashi = office_name(职类, gz)
            if oname and oname != "赋闲":
                pj = f"（{jiashi}）" if jiashi else ""
                return (f"你现任「{oname}」{pj}，即以{self.role_name}之身在朝供职。")
        zw = h.get("zhiwu")
        if self.模板 == "courtier":
            tail = f"，仍挂「{zw}」之差" if zw else ""
            return f"你现赋闲，无实职官身{tail}。"
        return self.身份

    def spec(self) -> dict:
        """duck-compatible 的 agents.AGENTS 条目（runtime 只读这些键）。"""
        return {
            "名号": self.role_name,
            "官职": None,             # 动态角色绑人不绑职，不按官职短路
            "职类": self.职类,
            "口吻": self.口吻,
            "固定人设": None,          # 人设行由 system_persona 每轮生成
            "_dynamic": True,
            "_persona_key": self.key,
        }

    def system_persona(self,
                       holder: dict | None,
                       hard_constraint: bool = True,
                       overrides: dict | None = None) -> str:
        """组装 System Prompt 的人格部分（与内置阁臣同构）。"""
        self.sync(holder)
        ov = overrides or {}
        自称 = ov.get("自称") or self.自称
        尊称 = ov.get("尊称") or self.尊称
        口吻 = ov.get("口吻") or self.口吻

        parts = [f"你扮演朝堂中的「{self.role_name}」。"]
        parts.append(self.title_line(holder))
        bio = _bio(holder or {})
        if bio:
            parts.append("人设：" + bio)
        stats = factual_stats(holder)
        if stats:
            parts.append(stats)
        parts.append(f"说话口吻：{口吻.rstrip('。')}。")
        # 谢恩语（游戏原生台词）：受赏/谢恩时的固定口吻，强化角色音色
        thanks = self._thanks(holder, 自称)
        if thanks and not ov.get("禁用谢恩语"):
            parts.append(f"受赏谢恩时你说：「{thanks}」。")
        # 动机层（人性化 A 路线）：野心/忠诚/道德/派系/爱憎 → 行为倾向
        if ov.get("动机", True):
            try:
                try:
                    from .motive import motive_block
                except ImportError:
                    from motive import motive_block  # type: ignore
                blk = motive_block(_profile_row(holder or {}),
                                   max_lines=ov.get("动机条数", 6),
                                   自称=自称, 尊称=尊称)
                if blk:
                    parts.append(blk)
            except Exception:
                pass
        parts.append(
            "用户是当朝皇帝，你须守自己的本职权责与关系口吻，游戏世界由皇帝亲裁。"
            "可按后续提供的当前动作菜单与工具拟办、呈案候旨；菜单由当前职类与官职决定，"
            "模板、称谓、恩宠与用户口头吩咐均不扩大动作权限，菜单外只据本职应对。"
            "拟案不等于办成：御笔确认前一律只称拟办、候旨；"
            "御批后仍须有执行回执并核对刷新后的真实存档，才可据实称已办及报告实际数值变化。"
            "不得在御批前声称事情做成、忠诚亲密等数值增加，或把预计增益当成已经发生。"
        )
        # 职责边界：非朝臣不议国政。实测真模型下宫女/武林/太后被问国库，
        # 会顺着「取数规矩」给出一整套财政条陈（清丈、节流、开矿…），
        # 与「不敢妄议朝政」「不谙朝廷礼数」的口吻直接冲突。
        _scope = template_of(self.职类, (holder or {}).get("from")).get("边界")
        if _scope:
            parts.append(_scope)
        if hard_constraint:
            parts.append(hard_rules(自称, 尊称))
        return "\n".join(parts)

    def _thanks(self, holder: dict | None, 自称: str = "") -> str:
        """性格自带的谢恩语（cd_xingge.talk1/talk2）。

        宗室模板（皇子自称「儿臣」）优先取 talk2，其余取 talk1。

        ⚠️ 口径校验：原生台词是**臣下口吻**（"臣谢皇上…"）。
        若角色自称不是「臣」（妃嫔/太后/太监/使节…），照搬会出戏
        （太后说"臣谢皇上"），此时一律不注入——宁可少一句，不可错一味。
        """
        if not holder:
            return ""
        try:
            from . import bio as _bio_mod
            line = _bio_mod.talk_of(holder, 儿臣=(自称 == "儿臣"))
        except Exception:
            return ""
        if not line:
            return ""
        # 台词里若出现「臣」而角色自称不是「臣/儿臣/臣妾」，视为口径不合
        if "臣" in line and 自称 not in ("臣", "儿臣", "臣妾"):
            return ""
        # 角色自称「臣妾」时，台词须是「儿臣」式或本身含「臣妾」
        if 自称 == "臣妾" and "臣妾" not in line:
            return ""
        return line

    def to_dict(self) -> dict:
        return {"key": self.key, "role_id": self.role_id, "姓名": self.role_name,
                "职类": self.职类, "模板": self.模板,
                "自称": self.自称, "尊称": self.尊称}


# ============================================================
# 解析：ref → Persona
# ============================================================

def _all_role_rows(deep: dict) -> list:
    """返回名册与随从府的人物行，供动态身份解析共用。

    驿馆随从保存在 UserInfoManager.suicong 而不在 roleManagr.dataMap。"""
    root = deep or {}
    role_manager = root.get("roleManagr") or {}
    rows = list(role_manager.get("dataMap") or []) if isinstance(role_manager, dict) else []
    user = root.get("UserInfoManager") or root.get("InfoManager") or {}
    followers = user.get("suicong") if isinstance(user, dict) else []
    if isinstance(followers, dict):
        followers = list(followers.values())
    if isinstance(followers, list):
        rows.extend(followers)
    return rows


def _rows(deep: dict) -> list:
    return [r for r in _all_role_rows(deep) if _can_receive_audience(r)]


def _by_id(dm: list, rid: int) -> dict | None:
    matches = [r for r in dm if isinstance(r, dict) and _same_role_id(r.get("id"), rid)]
    return matches[0] if len(matches) == 1 else None


class AmbiguousPerson(SystemExit):
    """继续兼容 resolve 的查人失败约定，界面可单独提示重名。"""


def _by_name(dm: list, name: str) -> dict | None:
    matches = [r for r in dm if _name(r.get("name")) == name]
    if not matches:
        matches = [r for r in dm if name and name in _name(r.get("name"))]
    if len(matches) > 1:
        raise AmbiguousPerson("姓名匹配多人，请从名册核对身份和编号后召见。")
    return matches[0] if matches else None


def resolve(ref, deep: dict | None = None) -> Persona:
    """任意角色引用 → Persona。

    ref 支持：
      - int 或 "123"      → dataMap id
      - "role:123"        → dataMap id
      - "name:李善长"     → 姓名（先精确后包含，须唯一）
    找不到抛 SystemExit —— 与 agents.load_agent 行为一致（test D11）。
    """
    rid, name_q = None, None
    if isinstance(ref, int) and not isinstance(ref, bool):
        rid = ref
    elif isinstance(ref, str):
        s = ref.strip()
        if s.startswith("role:") and s[5:].lstrip("-").isdigit():
            rid = int(s[5:])
        elif s.startswith("name:") and s[5:].strip():
            name_q = s[5:].strip()
        elif s.isdigit():
            rid = int(s)

    if rid is None and name_q is None:
        raise SystemExit(
            f"未知角色：{ref!r}。可用：内置阁臣 id / role:<数字id> / name:<姓名>")

    if deep is None:
        deep, _src = make_brief.deep_state()
    dm = _rows(deep)
    if not dm:
        raise SystemExit("无存档数据，无法解析动态角色。")

    row = _by_id(dm, rid) if rid is not None else _by_name(dm, name_q)
    if row is None:
        谱 = f"id={rid}" if rid is not None else f"姓名含「{name_q}」"
        raise SystemExit(f"存档中查无此人（{谱}），不敢杜撰。")

    row_id = _role_id(row.get("id"))
    role_name = _name(row.get("name"))
    if row_id is None or not role_name:
        raise SystemExit("人物 ID 或姓名异常，不敢杜撰身份。")
    if rid is None and _by_id(dm, row_id) is None:
        raise AmbiguousPerson("人物编号重复，请核对当前名册。")
    职类 = row.get("type")
    t = template_of(职类, row.get("from"))
    return Persona(
        key=f"role:{row_id}",
        role_id=row_id,
        role_name=role_name,
        职类=职类,
        模板=t["键"],
        自称=t["自称"],
        尊称=t["尊称"],
        口吻=t["口吻"],
        身份=t["身份"],
    )


# ============================================================
# 自检（离线，读真实存档）
# ============================================================

if __name__ == "__main__":
    print("=" * 66)
    print("persona.py 自检（离线，读真实存档）")
    print("=" * 66)

    deep, src = make_brief.deep_state()
    print(f"\n存档：{src}")

    print("\n[1] 模板族：")
    for k, v in TEMPLATES.items():
        print(f"   {k:9s} 自称={v['自称']:3s} 尊称={v['尊称']:3s} {v['身份']}")

    print("\n[2] 官职解析：")
    for t, g in [(1, 13), (9, 11), (1, 0), (5, 10), (16, 2), (2, 5)]:
        print(f"   (职类{t}, 官职{g}) → {office_name(t, g)}")

    print("\n[3] 动态解析样例：")
    for ref in ["role:5", "role:32", "name:李善长", "name:潘君兰", 306]:
        try:
            p = resolve(ref, deep)
            h = p.find_holder(deep)
            print(f"   {str(ref):14s} → {p.role_name}（{p.模板}/{p.自称}）")
            print(f"                   {p.title_line(h)}")
        except SystemExit as e:
            print(f"   {str(ref):14s} → 解析失败：{e}")

    print("\n[4] 完整人格样例（name:潘君兰）：")
    p = resolve("name:潘君兰", deep)
    print(p.system_persona(p.find_holder(deep)))

    print("\n[5] 异常路径：")
    for bad in ["nonexist_role", "role:999999", "name:查无此人"]:
        try:
            resolve(bad, deep)
            print(f"   {bad}: 未报错 ✗")
        except SystemExit:
            print(f"   {bad}: SystemExit ✓")

    print("\n自检通过 [OK]")
