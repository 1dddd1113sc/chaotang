# -*- coding: utf-8 -*-
"""tools.py —— 正式工具层（关键事实的事实源）

设计依据（来自四篇顶会论文 + 我们的实测）
------------------------------------------
实测：纯文本注入数据 → 编造（0/3）；工具调用 → 准确（16/16）
文献：
  Lost in the Middle (TACL 2023)  → 中段信息被忽略
  Self-Correct 失效 (ICLR 2024)   → 无外部反馈无法自纠
  Grounding (NAACL 2024)          → 检索建立证据认知
  MRKL (AI21 2022)                → 知识外置为模块

四条工程原则
------------
1. 关键事实不写进 prompt，改走工具
2. 工具返回**极小且紧邻**（本层单值返回 ~20 字符）
3. 每个字段必须**验证数据源**（血泪教训：renkou 恒为 0）
4. 工具错误要**如实报错**，绝不返回可疑的 0

关于字段验证（重要）
--------------------
实验 3b 踩坑：`UserInfoManager.renkou` 恒为 0，
真实人口在 `cityMap[].renkou` 之和（3,793 万）。
模型"忠实地"报了"0 人"——因为工具给了它 0。

教训：**工具准确 = 模型准确**。工具错，模型就错，且不会自我怀疑。
所以本层对每个字段都有 **sanity check**（合理性校验）。
"""
from __future__ import annotations

import math
import os
import re
import sys
from collections import Counter
from copy import deepcopy
from functools import partial
from typing import Any, Callable

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import make_brief                      # noqa: E402
from .toolcall import Tool             # noqa: E402
from .semantic import to_chinese_amount  # noqa: E402


# ============================================================
# 数据访问（逐次读档，或由一轮对话提供同一快照）
# ============================================================

StateProvider = Callable[[], dict | None]
# 保留旧诊断脚本及 clear_cache 接口；权威状态不再存入进程级缓存。
_CACHE: dict[str, Any] = {}


def _deep(state_provider: StateProvider | None = None):
    """取本轮快照；未指定快照时每次读取最新权威档。"""
    if state_provider is not None:
        deep = state_provider()
        if deep is not None:
            return deep
    return make_brief.deep_state()[0]


def clear_cache():
    """兼容旧调用方；本模块不再长期缓存深度状态。"""
    _CACHE.clear()


# ============================================================
# 字段表：字段名 → (取值函数, 单位, 合理性校验)
# ============================================================

def _uim(state_provider: StateProvider | None = None):
    return (_deep(state_provider) or {}).get("UserInfoManager") or {}


def _val_money(state_provider: StateProvider | None = None):
    """国库现银。"""
    return _uim(state_provider).get("money")


def _val_military_budget(state_provider: StateProvider | None = None):
    """军费只计本月京兵与军团，调用月结支出函数，排除工匠、俸禄和宫费。"""
    import economy

    deep = _deep(state_provider) or {}
    uim = deep.get("UserInfoManager") or {}
    money, capital = uim.get("money"), uim.get("jundui")
    groups = deep.get("userjunTuan")

    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    def troop_count():
        if not isinstance(groups, list):
            return None
        count = 0
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("junTuanMap"), list):
                return None
            for entry in group["junTuanMap"]:
                data = entry.get("data") if isinstance(entry, dict) else None
                troops = data.get("jundui") if isinstance(data, dict) else None
                if type(troops) is not int or troops < 0:
                    return None
                count += troops
        return count

    army = troop_count()
    if type(capital) is not int or capital < 0:
        capital = None
    fields = ["国库现银" + (f"{money}两" if number(money) else "未载"),
              "在京兵额" + (f"{capital}人" if capital is not None else "未载"),
              "军团兵额" + (f"{army}人" if army is not None else "未载")]
    allowance = uim.get("junfei_er_pay", 0)
    if capital is None or army is None or not number(allowance):
        fields.append("军费资料不全，暂不能核算")
    else:
        cost = economy.zhi_chu({"userjunTuan": groups},
                               {"jundui": capital, "junfei_er_pay": allowance}, {})
        fields.append(f"按现有兵额估算每月军费{cost}两")
    return "，".join(fields) + "。"


def _val_huangwei(state_provider: StateProvider | None = None):
    return _uim(state_provider).get("huangwei")


def _val_renkou(state_provider: StateProvider | None = None):
    """人口：★ 踩坑修正
    UserInfoManager.renkou 恒为 0（假字段），
    真实人口 = cityMap[].renkou 之和。
    """
    city = (_deep(state_provider) or {}).get("cityMap") or []
    total = sum((c or {}).get("renkou") or 0
                for c in city if isinstance(c, dict))
    return total or None


def _val_year(state_provider: StateProvider | None = None):
    u = _uim(state_provider)
    y, m = u.get("year"), u.get("month")
    if y is None or m is None:
        return None
    return f"{y}年{int(m) + 1}月"


def _val_phase(state_provider: StateProvider | None = None):
    from core.clock import GameClock
    return GameClock(_deep(state_provider)).phase


def _val_energy(state_provider: StateProvider | None = None):
    return _uim(state_provider).get("tili")


def _val_turn(state_provider: StateProvider | None = None):
    return _uim(state_provider).get("huihe")


def _val_role_count(state_provider: StateProvider | None = None):
    dm = ((_deep(state_provider) or {}).get("roleManagr") or {}).get("dataMap") or []
    return len(dm)


# 字段定义：(中文名, 取值函数, 单位, 最小值, 最大值)
# 最大值用于 sanity check —— 超出即判为数据异常，不返回
FIELDS = {
    "国库现银": ("国库现银", _val_money, "两", 1, 10 ** 12),
    "军费":     ("军费",     _val_military_budget, "", None, None),
    "皇威":     ("皇威",     _val_huangwei, "", 0, 100000),
    "人口":     ("人口",     _val_renkou, "人", 1, 10 ** 11),
    "年月":     ("年月",     _val_year, "", None, None),   # 字符串，不做数值校验
    "时辰":     ("时辰",     _val_phase, "", None, None),
    "体力":     ("体力",     _val_energy, "", 0, 10000),
    "回合":     ("回合",     _val_turn, "", 0, 10 ** 9),
    "角色总数": ("角色总数", _val_role_count, "人", 1, 10000),
}


# ============================================================
# 工具实现
# ============================================================

def get_fact(field: str = "国库现银", *,
             state_provider: StateProvider | None = None) -> dict:
    """查询单个朝局实数。

    返回极小：{"国库现银": "约 412.8 万两"}   ← ~20 字符

    校验逻辑：
      - 字段必须在 FIELDS 表内
      - 数值必须落在合理区间
      - 取不到 / 不合理 → 返回错误（绝不返回可疑的 0）
    """
    if field not in FIELDS:
        return {"错误": f"未知字段「{field}」，可选：{list(FIELDS)}"}

    cname, getter, unit, lo, hi = FIELDS[field]
    try:
        v = getter() if state_provider is None else getter(state_provider)
    except Exception as e:
        return {"错误": f"读取 {field} 失败：{type(e).__name__}"}

    if v is None:
        return {"错误": f"{field} 数据缺失（存档中无此值）"}

    # 字符串型（年月）
    if lo is None and hi is None:
        return {cname: str(v)}

    # 数值型：类型 + 区间校验
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return {"错误": f"{field} 值类型异常：{type(v).__name__}"}
    if v < lo or v > hi:
        return {"错误": f"{field} 数值异常（{v}），疑为脏数据，不敢奏报"}

    return {cname: f"{to_chinese_amount(v)}{unit}"}


def _office_name(职类, 官职):
    """(职类, 官职) → 正式官职名（复用 persona.office_name，失败返回空串）。"""
    try:
        from .persona import office_name
        return office_name(职类, 官职)[0]
    except Exception:
        return ""


def query_roster(name: str = "", *,
                 state_provider: StateProvider | None = None) -> dict:
    """查人：不传 name 返回名册首页；传 name 按名检索。

    返回紧凑行 [id, 名, 正式官职, 忠诚, 野心] —— 供 target_role 取数。

    ⚠️ 口径修正（实测踩坑）：角色行有**两个**职任字段，语义不同——
      `guanzhi` = 正式官职（丞相/兵部尚书），摘要头锚点用的就是这个；
      `zhiwu`   = 差遣兼任（常遇春本职兵部尚书，差遣督察院使）。
    实测 42/42 在职朝臣两字段**全不一致**。早先本工具返回 `zhiwu`，
    与锚点口径打架，导致模型时而说"常遇春是兵部尚书"、时而说"查无此人"。
    现改为以 `guanzhi` 为准（与锚点一致），差遣另列 `差遣` 键。
    """
    dm = ((_deep(state_provider) or {}).get("roleManagr") or {}).get("dataMap") or []
    from core.role_state import is_present
    rows = [r for r in dm if is_present(r)]

    def _row(r):
        gz = r.get("guanzhi")
        职类 = r.get("type")
        office = _office_name(职类, gz) if gz else ""
        if office == "赋闲":
            office = ""
        return [r.get("id"), r.get("name"), office,
                r.get("zhongcheng"), r.get("yexin")]

    if name:
        hit = [r for r in rows if name in str(r.get("name"))]
        hit.sort(key=lambda row: row.get("name") != name)
        if not hit:
            # 兜底：按官职名检索（模型常拿「丞相」「兵部尚书」当人名来查，
            # 实测白耗两轮工具且回「查无此人」，反把活人说成不存在）。
            by_office = [r for r in rows
                         if _row(r)[2] and name in _row(r)[2]]
            if by_office:
                return {"检索": name, "匹配": [_row(r) for r in by_office[:10]],
                        "列": "[id, 名, 正式官职, 忠诚, 野心]",
                        "说明": f"「{name}」是官职名，以下为在任者"}
            return {"检索": name, "匹配": [],
                    "提示": "名册中查无此人，须如实回禀，不得杜撰"}
        out = {"检索": name, "匹配": [_row(r) for r in hit[:10]],
               "列": "[id, 名, 正式官职, 忠诚, 野心]"}
        # 差遣（与正式官职不同才列，避免噪音）
        diff = [(r.get("name"), r.get("zhiwu")) for r in hit[:10]
                if r.get("zhiwu") and r.get("zhiwu") != _row(r)[2]]
        if diff:
            out["差遣"] = diff
        return out

    return {"总数": len(rows), "名册": [_row(r) for r in rows[:20]],
            "列": "[id, 名, 正式官职, 忠诚, 野心]"}


def list_offices(top: int = 12, *,
                 state_provider: StateProvider | None = None) -> dict:
    """查官职空缺（供丞相荐任参考）。

    附带「可补之人」——实测（qwen3.8max）只给空缺官职名时，模型会反复
    翻名册找候选人，4 轮工具上限耗尽、正文变成「[超出工具调用轮数上限]」。
    荐任何缺这个动作天然需要「空位 + 人选」，一次给全才能一轮定案。
    只列赋闲（guanzhi 为空）者，按 忠诚+政治 粗排，避免噪音。
    """
    try:
        import anchor
        deep = _deep(state_provider)
        out = anchor.vacant_brief(deep, top)
    except Exception as e:
        return {"错误": f"读取失败：{type(e).__name__}"}
    try:
        dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
        from core.role_state import is_present
        idle = [r for r in dm
                if is_present(r)
                and r.get("type") == 1 and not r.get("guanzhi")]
        idle.sort(key=lambda r: -((r.get("zhongcheng") or 0)
                                  + (r.get("zhengzhi") or 0)))
        if idle:
            out["可补之人"] = [[r.get("id"), r.get("name"), r.get("zhongcheng"),
                                r.get("yexin"), r.get("zhengzhi")]
                               for r in idle[:8]]
            out["可补之人列"] = "[id, 名, 忠诚, 野心, 政治]（赋闲待用）"
    except Exception:
        pass
    return out


def royal_names_to_confirm(deep, names):
    """口谕须以完整原始名籍消歧，不能因另一人离场或无资格就替陛下选人。"""
    roles = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
    counts = Counter(r["name"] for r in roles if isinstance(r, dict)
                     and isinstance(r.get("name"), str) and r["name"])
    return sorted({name for name in names if isinstance(name, str) and counts[name] > 1})


def query_zongren(name: str = "", teacher: str = "", affair: str = "", *,
                  child_id: int | None = None, state_provider: StateProvider | None = None) -> dict:
    """宗人府只读名册，礼单、择师与立储资格复用正式动作规则。"""
    import actions

    if not isinstance(name, str) or not isinstance(teacher, str):
        return {"错误": "请以姓名查询皇嗣或师傅"}
    if child_id is not None and (type(child_id) is not int or child_id < 0):
        return {"错误": "请核对皇嗣编号"}
    if affair not in ("", "择师", "立储", "礼仪"):
        return {"错误": "宗室事务可查择师、立储或礼仪"}
    deep = _deep(state_provider)
    children = actions.zongren_children(deep)
    teachers = actions.zeshi_teachers(deep)
    roles = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
    if child_id is not None and sum(isinstance(r, dict) and r.get("id") == child_id for r in roles) != 1:
        return {"错误": "皇嗣编号有变，请重新读取名册。"}
    identities = actions._load_table("cd_positions__shenfen.json")
    type_names = {3: "皇子", 7: "公主", 90: "养子", 150: "养女",
                  50: "皇孙", 51: "皇孙女", 52: "皇外孙", 53: "皇外孙女"}
    rows = []
    for child in children:
        if child_id is not None and (child["id"] != child_id or (name and name != child.get("name"))):
            continue
        if name not in str(child.get("name") or ""):
            continue
        teacher_id = actions._num(child.get("taifuId"))
        master = "尚未延师"
        if type(teacher_id) is int and teacher_id >= 0:
            mentor = actions.royal_story.current_teacher(deep, child)
            if mentor:
                master = mentor["name"]
            else:
                master = "师傅名籍待核"
        teaching_reason = actions.zeshi_reason(child, deep)
        can_crown, crown_reason = actions._validate_lichu({"target_role": child["id"]}, deep)
        identity = identities.get(actions._num(child.get("shenfen"))) or {}
        if identity.get("zongren") != 1:
            identity = {}
        rows.append({"id": child["id"], "姓名": child.get("name"),
                     "身份": identity.get("name") or type_names.get(child.get("type"), "宗室"),
                     "年龄": child.get("age"), "培养": child.get("peiyang"),
                     "礼单": actions.royal_story.snapshot(deep, child),
                     "师傅": master, "择师": teaching_reason or "可择师",
                     "立储": "可立储" if can_crown else str(crown_reason)})
    if affair == "礼仪":
        rows = [row for row in rows if row["礼单"]["events"]]
    elif affair:
        rows = [row for row in rows if row[affair] == f"可{affair}"]
    if name:
        rows.sort(key=lambda row: row["姓名"] != name)
    available = [person for person in teachers if teacher in str(person.get("name") or "")]
    names = [row["姓名"] for row in rows[:20]] + [t.get("name") for t in available[:20]]
    return {"在册皇嗣": len(children), "匹配皇嗣": len(rows), "皇嗣": rows[:20],
            "可聘师傅总数": len(teachers), "匹配师傅": len(available),
            "可聘师傅": [{"id": person["id"], "姓名": person.get("name"),
                           "智力": person.get("zhili"), "武力": person.get("wuli"),
                           "道德": person.get("daode")} for person in available[:20]],
            "同名须核对": royal_names_to_confirm(deep, names),
            "办理说明": "同名请到宗人府核对人选。只问不拟，具名明示一项才呈案，御批时重验当下资格与礼单。"}


def verify_heir_question(question, deep):
    """宗人府点名核对编号与全名。查档不受名册分页影响，也不赋予同名口谕拟案权。"""
    if "皇嗣编号" not in question:
        return ""
    records = re.findall(r"皇嗣编号\s*([0-9]{1,16})\s*[（(]([^（）()\n]+)[）)]", question)
    if not records or len(records) != question.count("皇嗣编号") or len(records) > 2:
        return "请从宗人府名册选取一至两位皇嗣，同时核对编号和全名。"
    lines = []
    for rid, name in records:
        facts = query_zongren(name=name, child_id=int(rid), state_provider=lambda: deep)
        rows = facts.get("皇嗣") or []
        if len(rows) != 1:
            return "皇嗣编号与姓名未能在当前玉牒中核实，请重新读取宗人府名册。"
        row = rows[0]
        training = "未载" if row["培养"] is None else str(row["培养"])
        lines.append(f"皇嗣编号{rid}（{name}），{row['身份']}，培养{training}，{row['立储']}。")
    return "臣据本轮玉牒核实。" + "".join(lines) + "册立须另行拟案，御批时重核资格。"


# ============================================================
# 工具集装配
# ============================================================

def build_tools(state_provider: StateProvider | None = None, *, role_id=None) -> list[Tool]:
    """构造标准工具集；provider 可固定本轮共用的存档快照。"""
    tools = [
        Tool(
            name="get_fact",
            description=(
                "查询当前存档实数（国库现银/军费/皇威/人口/年月/时辰/体力/回合/角色总数）。"
                "军费同时提供国库现银、京兵及军团兵额和月费估算。"
                "**凡陛下问及具体数字或时间，必须先调用本工具取得准确值**，"
                "严禁凭记忆或推测作答，严禁推诿说「须查户部账册」。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "field": {
                        "type": "string",
                        "enum": list(FIELDS.keys()),
                        "description": "要查询的项目",
                    }
                },
                "required": ["field"],
            },
            handler=partial(get_fact, state_provider=state_provider),
        ),
        Tool(
            name="query_roster",
            description=(
                "查朝臣名册。不传参数返回前 20 人；传 name 按人名检索详情。"
                "行格式=[id, 名, 正式官职, 忠诚, 野心]（正式官职即现任之职，"
                "与国情里的「在位重臣」口径一致）。"
                "name 传名不传職：问「丞相是谁」应传具体人名；"
                "若只想查某官职的在任者，传官职名亦可（如 name='丞相'）。"
                "提及任何人物前应先查本册；查无此人须如实回禀，不得杜撰。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string",
                             "description": "人名或片段（也接受官职名）；不传则返回名册首页"}
                },
                "required": [],
            },
            handler=partial(query_roster, state_provider=state_provider),
        ),
        Tool(
            name="list_offices",
            description="查当前空缺官职（丞相荐任时参考）；同时返回可补的赋闲人选。",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=partial(list_offices, state_provider=state_provider),
        ),
    ]
    if role_id == "shiguan":
        tools.append(Tool(
            name="query_zongren",
            description="查询宗人府在世皇嗣的身份、年龄、培养、现任师傅、择师和立储资格、礼单及已办记录，"
                        "同时列可聘的赋闲朝臣。按name查皇嗣，按teacher查可聘师傅，"
                        "每类最多20人，返回匹配总数，缺项须照实说明未载。"
                        "礼单的events列出当下事项op与选项choices，history为已办记录。"
                        "同名请先核对，问话不拟案。具名口谕须另调check_action候御批。",
            parameters={"type": "object", "properties": {
                "name": {"type": "string", "description": "皇嗣姓名或片段，省略则查名册首页"},
                "child_id": {"type": "integer", "minimum": 0,
                             "description": "宗人府所选皇嗣编号，同时传入name时须与全名相符。仅供查证。"},
                "teacher": {"type": "string", "description": "可聘师傅姓名或片段，省略则查候选首页"},
                "affair": {"type": "string", "enum": ["", "择师", "立储", "礼仪"],
                           "description": "只查当前可办理某事务的皇嗣，省略则查全部"}},
                "required": []},
            handler=partial(query_zongren, state_provider=state_provider)))
    return tools


def build_action_tool(role_id, state_provider: StateProvider | None = None) -> Tool:
    """本角色的拟办预检；只在副本运行正式校验器，不暂存或执行。"""
    def check_action(intent: dict) -> dict:
        if not isinstance(intent, dict):
            return {"可拟办": False, "原因": "须提供具体动作及所需参数"}
        import actions
        from core.clock import GameClock

        state = deepcopy(_deep(state_provider))
        proposed = dict(deepcopy(intent), agent=role_id)
        ok, detail = actions.validate(proposed, state)
        if not ok:
            return {"可拟办": False, "原因": detail}
        if proposed["action"] in ("zeshi", "lichu", "royal_rite"):
            names = royal_names_to_confirm(state, [proposed.get("target_name"), proposed.get("teacher_name")])
            if names:
                return {"可拟办": False, "原因": "、".join(names) + "有同名记录，请到宗人府核对具体人选。"}
        phase_cost = 4 if proposed["action"] == "shuiyitian" else int(
            proposed["action"] in actions.TIME_COST)
        result = {"可拟办": True, "拟案": proposed, "耗时段数": phase_cost,
                  "将跨月": phase_cost >= GameClock(state).steps_left,
                  "执行条件": "御笔确认后在当时存档上重新校验并结算"}
        if proposed.get("御批指引"):
            result["御批指引"] = proposed["御批指引"]
        if actions.APPLIERS.get(proposed["action"]) is actions.NOOP:
            result["办理方式"] = "此动作提供御批指引，后续须按指引完成游戏中的实际办理"
        return result

    return Tool(
        name="check_action",
        description="在提出具体拟案前，按本人当前职分预检动作、目标、条件和耗时。"
                    "传入动作菜单要求的完整 intent 参数。返回可拟办或具体受阻原因，"
                    "可拟办后才呈案候旨，工具调用本身不执行事务。",
        parameters={"type": "object", "properties": {
            "intent": {"type": "object", "properties": {
                "action": {"type": "string", "description": "动作菜单中的动作名"}},
                "required": ["action"], "additionalProperties": True}},
            "required": ["intent"]},
        handler=check_action,
    )


def build_quota_tool(role_id,
                     state_provider: StateProvider | None = None, *,
                     history_scope: str | None = None) -> Tool:
    """构造「月额自查」工具：拟办前查 (本官,此人,此事) 本月剩余额度。

    与守门口径同源（actions._monthly_used / spec["max"]*2）——
    让阁臣自己看见额度，额度不足时如实回奏「本月额已尽」，
    而不是硬拟一条注定被守门驳回的意图（白占奏对、白耗 token）。
    """
    def quota_left(action: str = "", target_role: int = 0) -> dict:
        try:
            import actions as _act
            # 模型常按中文简述来问（「调忠诚」「压野心」），先归一化到内部动作名；
            # 打不中时**不得回列全部动作名**——那等于把本官权限表摊给模型，
            # 实测（qwen3.8max）会让它据此断言「臣只有 adjust_loyalty 之权」。
            _alias = {
                "调忠诚": "adjust_loyalty", "忠诚": "adjust_loyalty",
                "压野心": "adjust_yeexin", "调野心": "adjust_yeexin",
                "野心": "adjust_yeexin",
                "调派系": "adjust_paixi", "派系": "adjust_paixi",
            }
            key = action if _act.ACTIONS.get(action or "") else _alias.get(
                (action or "").strip(), action)
            spec = _act.ACTIONS.get(key or "")
            if not spec:
                # 内部动作名（含下划线）打不中 → 如实报「无此动作」；
                # 中文简述打不中 → 是职分问题，不得回列权限表（见上注）。
                if "_" in str(action or ""):
                    return {"结果": f"无此动作：{action}"}
                return {"结果": "此事不在本官职分内，无从查额；"
                                "须回「非臣所司」或据实奏明，不得代拟。"}
            deep = _deep(state_provider)
            actor = _act.canonical_agent(role_id, deep)
            if key not in _act.permissions_for(actor, deep):
                return {"结果": "此事不在本官职分内，无从查额；"
                                "须回「非臣所司」或据实奏明，不得代拟。"}
            cap = spec["max"] * 2
            used = _act._monthly_used(actor, int(target_role), key, state=deep,
                                      scope=history_scope)
            left = max(0, cap - used)
            return {
                "target": int(target_role),
                "本月已用": used, "月上限": cap, "剩余": left,
                "提示": ("剩余不足拟提幅度时，本月勿再拟办此事，"
                         "如实回奏「本月额已尽，请俟下月」"),
            }
        except Exception as e:
            return {"错误": f"查额失败：{type(e).__name__}"}

    return Tool(
        name="quota_left",
        description=(
            "查本官对某人某事的本月剩余拟办额度（月度配额）。"
            "**凡欲提议处置某人（调其忠诚、野心、派系等）之前，先调用本工具**："
            "剩余不足则本月不拟办、如实回奏额度已尽，不得硬拟。"
            "注：查额度不等于有此权——所问之事若不在本官职分内，"
            "仍须回「非臣所司」，请陛下另旨。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string",
                           "description": "拟办之事（用中文简述，如「调忠诚」「压野心」）"},
                "target_role": {"type": "integer",
                                "description": "目标角色 id"},
            },
            "required": ["action", "target_role"],
        },
        handler=quota_left,
    )


def _memory_context(role_id, holder, deep, state_provider):
    """显式 deep 是本轮快照；否则在调用时取档并重找本人。"""
    if state_provider is None and deep is not None:
        return holder, deep
    current = _deep(state_provider)
    import actions
    import agents
    if role_id in agents.AGENTS:
        current_holder = agents.holder_of(
            current, agents.office_of(role_id), agents.role_type_of(role_id))
    else:
        # name: 引用重命名后仍追随原人物；查不到时不沿用旧关系。
        ref = (f"role:{holder['id']}"
               if isinstance(holder, dict) and holder.get("id") is not None
               else role_id)
        current_holder = actions.actor_role(ref, current)
    return current_holder, current


def build_memory_tool(role_id: str, holder: dict | None,
                      deep: dict | None = None, *,
                      state_provider: StateProvider | None = None,
                      history_scope: str | None = None) -> Tool:
    """构造「回忆」工具；显式 deep 固定本轮，无快照则逐次读取。

    与 P3 的取数工具同哲学：**关键信息不写进 prompt，模型自己来查**。
    模型在以下情形应调用：问及与某人的关系、派系立场、此前与陛下的对话。

    返回值极小：命中即一小段，未命中如实说无。
    """
    def recall_memory(about: str = "") -> dict:
        """回忆与某人/某事的关联，或此前与陛下的对话。"""
        try:
            current_holder, current_deep = _memory_context(
                role_id, holder, deep, state_provider)
            out: dict[str, Any] = {}
            # 关系网
            try:
                from . import memory as _mem
                rel = _mem.recall(about or "", current_holder, current_deep)
                if rel:
                    out["关系"] = rel
            except Exception:
                pass
            # 对话史
            try:
                from . import history_store as _hs
                scope = history_scope if history_scope is not None else _hs.save_scope(current_deep)
                # 真人别名与职务入口都召回当前任职者的记忆，调任后不沿用前任。
                history_role = (f"role:{current_holder['id']}"
                                if current_holder and current_holder.get("id") is not None
                                else role_id if role_id == "shiguan" else None)
                hist = (_hs.recall_line(history_role, about or "", k=2,
                                        deep=current_deep, scope=scope)
                        if history_role else "")
                if hist:
                    out["对话史"] = hist
            except Exception:
                pass
            if not out:
                return {"结果": "无相关记忆，须如实回禀，不得杜撰"}
            return out
        except Exception as e:
            return {"错误": f"回忆失败：{type(e).__name__}"}

    return Tool(
        name="recall_memory",
        description=(
            "回忆与某人的关系、派系立场、亲族，或此前与陛下的对话。"
            "**凡陛下问到人际关系（你与某人交情/是否同党/派系）、"
            "问到此前说过什么、问到你的家人，必须先调用本工具**，"
            "不得凭印象作答，更不得杜撰关系。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "about": {"type": "string",
                          "description": "要回忆的对象或话题（人名/派系/家事；留空则返回近期）"}
            },
            "required": [],
        },
        handler=recall_memory,
    )


def build_jianghu_tool(deep: dict | None = None, *,
                       state_provider: StateProvider | None = None) -> Tool:
    """构造「江湖见闻」工具。

    为什么要有这个：实测模型被问到「江湖上有什么传闻」时，
    因为取数工具里根本没有江湖数据源，只能答「非臣所司」——
    这不是模型失职，是**我们没给工具**。给了它才会查。

    返回**极小**：每类最多几条，不整表倾倒。
    """
    def jianghu(what: str = "传闻") -> dict:
        """查江湖见闻：城中人物 / 武林人物 / 江湖传闻。"""
        try:
            _d = (deep if state_provider is None and deep is not None
                  else _deep(state_provider))
        except Exception as e:
            return {"错误": f"取档失败：{type(e).__name__}"}
        w = (what or "").strip()
        try:
            # ⚠ 用「包含」而不是相等匹配：schema 给的枚举是「武林人物」，
            #   模型可能原样回传，也可能简说「武林」「门派」。曾用相等判断，
            #   导致「武林人物」落进默认的城中人物分支。
            if any(k in w for k in ("传闻", "风闻", "消息")):
                import rumor as _rm
                arr = _rm.current_rumors(_d)
                if not arr:
                    return {"传闻": [], "说明": "江湖上暂时风平浪静"}
                # 只给最近 3 条，多了挤占上下文
                return {"传闻": arr[-3:], "条数": len(arr)}
            if any(k in w for k in ("武林", "高手", "门派", "江湖人")):
                import wulin as _wl
                dm = ((_d.get("roleManagr") or {}).get("dataMap")) or []
                wl = [r for r in dm if isinstance(r, dict) and _wl.is_wulin(r)]
                # 按等级从高到低取前 5，等级相同按名望
                wl.sort(key=lambda r: (-(_wl.level_of(r) or 0), -(_wl.fame_of(r) or 0)))
                rows = []
                for r in wl[:5]:
                    p = _wl.profile(r)
                    rows.append({
                        "姓名": p["姓名"], "等级": p["武林等级"], "称号": p["称号"],
                        "门派": p["门派"], "职务": p["职务"], "名望": p["名望"],
                        "入朝": (p["入朝态度"] or {}).get("态度"),
                    })
                return {"武林人物": rows, "总数": len(wl)}
            # 默认：城中人物，按场景给个数与前几个名字
            import cityevent as _ce
            s = _ce.summary(_d)
            groups = []
            for g in s["分组"][:6]:
                groups.append({"所在": g["场景名"] or g["场景"],
                               "人数": g["人数"],
                               "有谁": g["人物"][:4]})
            return {"城中人数": s["总数"], "分布": groups}
        except Exception as e:
            return {"错误": f"查询失败：{type(e).__name__}"}

    return Tool(
        name="jianghu",
        description=(
            "查京城市井与江湖之事：城里有哪些人（城中人物）、"
            "武林有哪些高手门派（武林人物）、江湖上最近传什么（传闻）。"
            "**凡陛下问及江湖传闻、武林人物、门派高手、"
            "或问京城里有什么人、市井见闻，必须先调用本工具**，"
            "不得答「非臣所司」，也不得凭空编造传闻。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "what": {"type": "string",
                         "enum": ["城中人物", "武林人物", "传闻"],
                         "description": "要查哪一类：城中人物 / 武林人物 / 传闻"}
            },
            "required": [],
        },
        handler=jianghu,
    )


def build_tools_with_memory(role_id: str, holder: dict | None,
                            deep: dict | None = None, *,
                            state_provider: StateProvider | None = None) -> list[Tool]:
    """标准工具、回忆和江湖共用显式快照；无快照时逐次取新档。"""
    provider = state_provider
    if provider is None and deep is not None:
        provider = lambda: deep
    return build_tools(state_provider=provider) + [
        build_memory_tool(role_id, holder, deep, state_provider=state_provider),
        build_jianghu_tool(deep, state_provider=state_provider),
    ]


# ============================================================
# 自检（离线）
# ============================================================

if __name__ == "__main__":
    import json

    print("=" * 66)
    print("tools.py 自检（离线，读真实存档）")
    print("=" * 66)

    print("\n[1] get_fact 各字段：")
    for f in FIELDS:
        r = get_fact(f)
        print(f"   {f:8s} → {json.dumps(r, ensure_ascii=False)}")

    print("\n[2] 字段校验（异常路径）：")
    print("   未知字段：", json.dumps(get_fact("不存在"), ensure_ascii=False))

    print("\n[3] query_roster：")
    r = query_roster()
    print(f"   总数 {r['总数']}，首页 {len(r['名册'])} 行")
    print(f"   首行：{r['名册'][0] if r['名册'] else '无'}")
    r2 = query_roster("李善长")
    print(f"   检索'李善长'：{json.dumps(r2, ensure_ascii=False)[:120]}")
    r3 = query_roster("XYZ不存在")
    print(f"   检索'XYZ不存在'：{json.dumps(r3, ensure_ascii=False)[:100]}")

    print("\n[4] list_offices：")
    r = list_offices(5)
    print(f"   空缺 {r.get('空缺职数')} 个，前几：{[x.get('官职') for x in r.get('空缺', [])]}")

    print("\n[5] 工具 schema：")
    for t in build_tools():
        print(f"   {t.name}: {len(json.dumps(t.schema()))} 字符")

    # 断言
    assert get_fact("国库现银").get("国库现银"), "国库应可读"
    assert "错误" not in get_fact("人口"), "人口应可读（已修正数据源）"
    assert not query_roster()["名册"] == []
    print("\n自检通过 [OK]")
