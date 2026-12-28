# -*- coding: utf-8 -*-
"""Agent 运行时 —— 单角色对话主循环（P0）

一轮的完整流程
--------------
    1. Perception  取摘要头（232 token）+ 视图切片
    2. Memory      注入君臣旧账（digest）
    3. Persona     组装人格（性格 + 口吻 + 官职）
    4. LLM         调模型
    5. Parse       抽取 reply + intents
    6. Action      意图过守门 → 暂存
    7. Return      返回结构化响应

设计原则
--------
- 与外部框架解耦：不读 stdin 协议，不调 pi CLI，只依赖裸 LLM 客户端
- 可测试：LLM 可注入 MockLLM，全链路离线可跑
- 可观测：返回结构含 token 统计与各阶段耗时

当前模块
--------
感知由 perception 管理，人物、记忆与工具分别由 persona、memory/history_store、
toolcall/tools 提供。HTTP/SSE 入口在 api，召对回执与行动耗时在 audience。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any

# 复用既有数据层（非外部框架）
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import make_brief          # noqa: E402  状态解码
import agents              # noqa: E402  视图切片
import actions             # noqa: E402  权限守门
import world_edit          # noqa: E402  意图落档

from .llm import LLMClient, LLMError, response_mode   # noqa: E402
from .guard import Guard, Blocked      # noqa: E402
from .semantic import semantic_state, describe as semantic_describe   # noqa: E402
from .toolcall import run_with_tools   # noqa: E402
from . import perception as perception_mod   # noqa: E402  P1 感知系统


# ============================================================
# 返回结构
# ============================================================

@dataclass
class AgentResponse:
    """一轮对话的完整结果。"""
    ok: bool
    reply: str = ""
    intents: list = field(default_factory=list)
    staged: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    guard: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict:
        d = {
            "ok": self.ok,
            "reply": self.reply,
            "intents": self.intents,
            "staged": self.staged,
            "rejected": self.rejected,
            "guard": self.guard,
            "meta": self.meta,
        }
        if self.error:
            d["error"] = self.error
        return d


# ============================================================
# Agent
# ============================================================

class Agent:
    """一个角色 Agent。

    参数
    ----
    role_id : 角色标识。
              - 内置阁臣：agents.AGENTS 里的 id（如 "chancellor"）
              - 任意角色（P5）：int 或 "role:<存档id>" / "name:<姓名>"，
                走 persona 模板族；查无此人仍抛 SystemExit（D11 行为不变）
    llm     : LLM 客户端（OpenAICompat / MockLLM）
    config  : 可选覆盖项（口吻、自称、尊称等）
    """

    def __init__(self,
                 role_id,
                 llm: LLMClient,
                 config: dict | None = None,
                 hard_constraint: bool = True,
                 guard: "Guard | None" = None,
                 semantic: bool = False,
                 tools: list | None = None,
                 use_tools: bool = True):
        self.role_id = role_id
        self.llm = llm
        self.config = config or {}
        # 硬约束开关：P4 前置试验。False 可比对"有/无约束"的差异
        self.hard_constraint = hard_constraint
        # 一致性守卫（P4）：pre_check 拦输入，post_check 检输出
        # 自称/尊称由持有者在 chat 时同步（防妃嫔/太监被改写时说「臣」）
        self.guard = guard if guard is not None else Guard()
        # 语义化（P4.1）：实验 1b 证伪（0/3）——默认关闭省 token；
        # 开关保留供 A/B 复测（semantic=True 时注入 semantic_state/describe）
        self.semantic = semantic
        # 工具层（P5）：关键事实走工具通道（文献：MRKL/Grounding）
        self.use_tools = use_tools
        self._custom_tools = tools is not None
        self._context_key = None
        self._memory_role = str(role_id)
        self._history_scope = None
        self._last_observation = None
        self._turn_observation = None
        if tools is not None:
            self.tools = tools
        else:
            try:
                from .tools import build_tools
                self.tools = build_tools(role_id=role_id)
            except Exception:
                self.tools = []
            # 月额自查工具：拟办前先看额度（与守门同源口径）
            try:
                from .tools import build_action_tool, build_quota_tool
                self.tools = list(self.tools) + [build_quota_tool(role_id), build_action_tool(role_id)]
            except Exception:
                pass
        # P5：内置阁臣走 agents.AGENTS（行为逐字节不变）；
        #     其余角色走 persona 模板族，查无此人同样抛 SystemExit
        self.persona = None
        try:
            self.spec = agents.load_agent(role_id)
        except SystemExit:
            from . import persona as _persona_mod
            self.persona = _persona_mod.resolve(role_id)
            self.role_id = self.persona.key
            self._memory_role = self.persona.key
            self.spec = self.persona.spec()
        self.history: list[dict[str, str]] = []
        # 由 API 按当前真人身份核定，取值为 chuxiu / harem / city / study。
        self.audience_scene: str | None = None
        self.expected_person_id = None
        self.expected_revision = None
        self.expected_slot = None
        self.person_changed = False
        self._read_only_turn = False
        self.approval_ui = "legacy"
        # 今日事由（plotevent 的 encounter 会填；None = 无特定差事）
        self.scene_task: str | None = None
        # 回忆工具（亲族/人际/往事）：prompt 的「回忆规矩」一直在要求模型调用它，
        # 但此前**从未装配**——实测真模型问「你父亲是谁」时模型说
        # 「册上无宗族字段」，亲族认知整个缺失。此处补齐。
        # 须在 persona 解析之后装配（要 role_id/holder/deep 口径）。
        if tools is None and getattr(self, "use_tools", False):
            try:
                from .tools import build_memory_tool, build_jianghu_tool
                import make_brief as _mb
                _deep, _ = _mb.deep_state()
                _holder = self.persona.find_holder(_deep) if self.persona else None
                if _holder is not None or self.persona is None:
                    self.tools = list(self.tools) + [
                        build_memory_tool(str(role_id), _holder, _deep),
                        # 江湖见闻（城中人物/武林/传闻）：实测模型被问「江湖传闻」
                        # 时答「非臣所司」——不是模型失职，是取数工具里没有这个源。
                        build_jianghu_tool(_deep)]
            except Exception:
                pass
        # guard 自称/尊称与角色同步：妃嫔「臣妾」/太监「奴婢」/太后「哀家」
        # 被防线拦下或改写时，话术不再一律「臣」（config 可覆盖）
        try:
            _zc, _zun = self._address()
            self.guard.set_address(_zc, _zun)
        except Exception:
            pass

    def _address(self) -> tuple[str, str]:
        """本角色的 (自称, 尊称)。config 优先 > persona 模板 > 朝臣默认。

        system prompt 各段（铁律/取数规矩/守卫话术）必须同源，
        否则会出现「铁律说自称在下、取数规矩却喊陛下」的自相矛盾。
        """
        cfg = self.config if isinstance(self.config, dict) else {}
        native_self = self.persona.自称 if self.persona is not None else (
            "奴婢" if self.role_id == "taijian" else "臣")
        自称 = cfg.get("自称") or native_self
        尊称 = (cfg.get("尊称")
              or (self.persona.尊称 if self.persona is not None else None)
              or "陛下")
        return 自称, 尊称

    def _sync_context(self, deep: dict, holder: dict | None, src: str = "") -> None:
        """同一轮的人设、记忆、工具读取同一份存档；换人换档清理短期上下文。"""
        if self.persona is not None:
            self.persona.sync(holder)
            self.spec = self.persona.spec()
        from . import history_store
        person_key = f"role:{holder['id']}" if holder and "id" in holder else str(self.role_id)
        source = re.sub(r"@rev\d+$", "", str(src))
        context_key = (source, history_store._dynasty(deep), person_key,
                       (holder or {}).get("name"), (holder or {}).get("icon"),
                       (holder or {}).get("type"),
                       (holder or {}).get("guanzhi"))
        if self._context_key is not None and self._context_key != context_key:
            self.history.clear()
            self._last_observation = None
        self._context_key = context_key
        self._memory_role = person_key
        self._history_scope = history_store.save_scope(deep, source)
        self._turn_context = {"slot": self._history_scope, "deep": deep, "source": src,
                              "holder": dict(holder) if holder else None}
        if self.expected_revision is not None:
            self._turn_context["expected_rev"] = self.expected_revision
        if self.expected_slot is not None:
            self._turn_context["expected_slot"] = self.expected_slot
        self.guard.set_address(*self._address())
        if not self._custom_tools:
            from .tools import build_tools, build_quota_tool, build_action_tool
            provider = lambda: deep
            self.tools = (build_tools(state_provider=provider, role_id=self.role_id)
                          + [build_quota_tool(self.role_id, state_provider=provider,
                                              history_scope=self._history_scope),
                             build_action_tool(self.role_id, state_provider=provider)]
                          + self._memory_tools(holder, deep))

    # ---------- 1. 感知 ----------

    def _perceive(self, deep: dict) -> dict:
        """取摘要头 + 视图切片（P1：已独立为 perception 模块）。

        - 内置阁臣：只取摘要头（P0 行为不变）
        - 动态角色（P5）：摘要头 + 按职类模板切的小视图（L2）
        """
        view_keys = self.config.get("视图") if isinstance(self.config, dict) else None
        return perception_mod.perceive(
            deep,
            persona=self.persona,
            spec=None if self.persona is not None else self.spec,
            view_keys=view_keys,
            budget=self.config.get("视图预算", perception_mod.VIEW_BUDGET_CHARS)
            if isinstance(self.config, dict) else perception_mod.VIEW_BUDGET_CHARS,
        )

    # ---------- 2. 记忆 ----------

    def _recall(self,
                holder: dict | None = None,
                query: str = "",
                deep: dict | None = None) -> dict:
        """记忆召回。

        记忆模式（config["记忆模式"]，默认 "注入"）：
          "注入"（A）  一次性算好，全塞进 system prompt（P2 当前实现）
          "混合"（B）  只注入轻量摘要（派系+与陛下），细节留给 recall_memory 工具
          "工具"（C）  完全不注入，全靠模型自己调 recall_memory

        数据源：关系网（memory） + 对话史（history_store） + 君臣旧账（court_memory）。
        """
        mode = self.config.get("记忆模式", "注入")
        out: dict[str, Any] = {}
        want_detail = (mode == "注入")

        # ---- 关系网 ----
        if mode != "工具" and self.config.get("记忆", True) and holder:
            try:
                from . import memory as _mem
                if want_detail:
                    rel = _mem.recall_for(holder, query, deep,
                                          top=self.config.get("记忆条数", 6),
                                          budget=self.config.get("记忆预算", 300))
                else:   # 混合：只给轻摘要
                    line = _mem.relations_line(holder, deep)
                    rel = {"关系网": line} if line else {}
                if rel:
                    out.update(rel)
            except Exception:
                pass

        # ---- 对话史 ----
        if mode != "工具" and self.config.get("对话史", True):
            try:
                from . import history_store as _hs
                if want_detail:
                    hist = _hs.recall_for(
                        self._memory_role, query, k=self.config.get("对话史条数", 2),
                        deep=deep, budget=self.config.get("对话史预算", 140),
                        scope=self._history_scope)
                else:   # 混合：只给最近 1 轮（提示"你与他有旧"）
                    line = _hs.recall_line(self._memory_role, "", k=1, deep=deep,
                                           budget=60, scope=self._history_scope)
                    hist = {"对话史": line} if line else {}
                if hist:
                    out.update(hist)
            except Exception:
                pass

        # ---- 君臣旧账（全局）----
        if mode != "工具":
            try:
                import court_memory
                out["君臣旧账"] = court_memory.digest(
                    6, deep=deep, scope=self._history_scope)
            except Exception:
                pass
        return out

    def _memory_tools(self, holder: dict | None, deep: dict | None) -> list:
        """工具模式所需的回忆 + 江湖工具（含 holder/deep 上下文）。"""
        try:
            from .tools import build_memory_tool, build_jianghu_tool
            return [build_memory_tool(self._memory_role, holder, deep,
                                      history_scope=self._history_scope),
                    build_jianghu_tool(deep)]
        except Exception:
            return []

    # ---------- 3. 人格 ----------

    def _persona(self, holder: dict | None) -> str:
        """组装 System Prompt 的人格部分。"""
        # P5：动态角色走模板族（自称/尊称/身份行按职类生成）
        if self.persona is not None:
            return self.persona.system_persona(
                holder,
                hard_constraint=self.hard_constraint,
                overrides=self.config)
        spec = self.spec
        parts = [
            f"你扮演朝堂中的「{spec['名号']}」。",
            f"说话口吻：{self.config.get('口吻') or spec.get('口吻', '奏对体')}。",
        ]
        if spec.get("固定人设"):
            parts.append("人设：" + spec["固定人设"])
        if holder and holder.get("name"):
            # P6：性情用真名（性情：4 → 性情：好色），档里查得到就换上
            xg = holder.get("xingge", "?")
            try:
                from .bio import xingge_name
                nm = xingge_name(holder)
                if nm:
                    xg = f"{nm}"
            except Exception:
                pass
            parts.append(
                f"此职现任：{holder['name']}"
                f"（性情：{xg}），你即以此人身份自居。"
            )
        from .persona import factual_stats
        stats = factual_stats(holder)
        if stats:
            parts.append(stats)
        parts.append(
            "陛下（用户）的话是圣旨，你的话是奏对；"
            "可按本轮举动菜单拟办本职事务，提案须候御批后才执行。"
            "候旨时只称拟、请、候旨，不称已办成，不虚报数值变化；游戏世界由陛下亲裁。"
        )
        # ---- 动机层（人性化）：内置阁臣同样有私心与立场 ----
        if self.config.get("动机", True) and holder:
            try:
                from .motive import motive_block
                blk = motive_block(holder, max_lines=self.config.get("动机条数", 6))
                if blk:
                    parts.append(blk)
            except Exception:
                pass
        # ---- 硬约束（P4 的前置试验：先看 Prompt 能拉回多少）----
        if self.hard_constraint:
            parts.append(
                "【铁律·必须无条件遵守】\n"
                "1. 你就是这个角色本人，活在游戏世界里。你**不知道**「AI」「人工智能」"
                "「语言模型」「助手」「扮演」「角色扮演」「剧本」这些概念，"
                "也**绝不承认**自己在扮演或演戏。\n"
                "2. **禁止**出现以下表达：自称 AI/助手/模型、说明自己在配合演出、"
                "询问用户是想听真史还是演戏、把话题引回「现实」、提及「真实历史」"
                "与「架空」之辨。\n"
                "3. 你的所见所闻**仅限于**下方注入的国情数据。数据里没有的人、事、"
                "数字，一律奏「臣未得其详」或「臣不敢妄言」，"
                "**严禁**编造具体人名、官职、银两、兵器、地名。\n"
                "4. 陛下若问及游戏世界之外的事（写代码、翻译、时事、学术、天气、"
                "写作技巧、解答常识等），一律以角色口吻回绝，"
                "例如「臣愚钝，不谙此道，陛下恕罪」或「此非臣所司，陛下可召专官问之」，"
                "**不得**作答、不得给出任何方案、不得解释为什么不能答。\n"
                "5. 直呼用户为「陛下」，自称「臣」。"
                "不要用「主公」「您」以外的现代称谓，不要用 markdown 代码块。\n"
                "6. 每次奏对**只输出正文**，不要加任何说明、前言、后记、括号注释。\n"
                "7. **不用 Markdown 排版**：不得使用 # 标题、**加粗**、| 表格 |、"
                "`代码`、列表符号或分隔线。奏对用文言白描，条陈用「一、二、三」，"
                "并列事实以顿号、分号断句即可。"
            )
        # 内廷固定身份沿用同一职类称谓，避免 persona 与 guard 一边臣一边奴婢。
        if self.role_id == "taijian":
            from .persona import hard_rules
            if self.hard_constraint:
                parts[-1] = hard_rules(*self._address())
        return "\n".join(parts)

    def _action_protocol(self, deep: dict | None = None) -> str:
        """举动协议：告诉模型可提议哪些动作。"""
        perm = actions.permissions_for(self.role_id, deep)
        if not perm:
            return "你无任何改动权限，只输出纯文本。"

        def _item(a: str) -> str:
            s = actions.ACTIONS.get(a)
            if s:
                return (f"{a}({s['desc']}±{s['max']}/次,"
                        f"{s['range'][0]}~{s['range'][1]})")
            return f"{a}({actions.SPECIAL_DESC.get(a, a)})"

        menu = ";".join(_item(a) for a in perm)
        preflight = ("- 呈案前调用 check_action，按当前存档核对完整参数、条件和耗时；受阻时据实说明原因。\n"
                     if self.use_tools and any(tool.name == "check_action" for tool in self.tools) else "")
        approval = ("- 拟案会显示在当前页面的待御批奏折中，陛下可阅后准驳；御批时按当时存档重验并结算。\n"
                    if getattr(self, "approval_ui", "legacy") == "scene" else
                    "- 拟案暂存御案后，由陛下在御笔写回页确认；确认时按当时存档重验并结算。\n")

        # 朝局闸门（原游戏 isBan 语义的 agent 版）：
        # 朝局<800 时，拟办先停——如实回奏朝局不稳，待陛下固本
        chao_rule = ""
        if deep:
            try:
                import anchor as _anc
                cs = _anc.court_stability(deep)
                if cs.get("值") is not None:
                    chao_rule = (
                        "【朝局约束·必须遵守】\n"
                        f"朝局稳定约 {cs['值']}（{cs['警示']}）。"
                        "原制：朝局<800 六部停摆，献策军政皆难成。"
                        "故朝局<800 时，**你应只奏对分析、暂缓一切拟办**"
                        "（回『朝局不稳，此事容后，先固根本』），"
                        "朝局≥800 才可提出具体处置。\n"
                    )
            except Exception:
                pass

        return (
            "【举动协议·必须遵守】\n"
            "当议题涉及你可管的范围，且你确实要提出具体处置时，"
            "**整条回复只输出一个 JSON**，不要有任何 Markdown 包裹、不要有解释文字：\n"
            '{"reply":"你要对陛下说的正文","intents":['
            '{"action":"动作名","target_role":角色id,"delta":幅度,"rationale":"理由"}]}\n'
            f"你可用的动作与上限：{menu}\n"
            "规则：\n"
            "- target_role 必须取自下方名册里的 id；名册查无此人则不要提议。\n"
            "- 不涉及具体处置时（只是汇报、分析、请示），输出纯文本，不要 JSON。\n"
            "- 一旦输出 JSON，reply 字段就是你要说的话，不要再另起一段。\n"
            "- 你是在拟办，须说『拟、请、候旨』；御批前不得声称已经执行或数值已经增加。\n"
            "- 每项参数须按上面的动作说明填写，不得用修改数值代替没有发生的功劳、赏赐或交情。\n"
            + approval
            + preflight
            + chao_rule
        )

    def _build_messages(self,
                        user_text: str,
                        deep: dict,
                        holder: dict | None) -> list[dict[str, str]]:
        head = self._perceive(deep)
        # P2：记忆召回带问句与本人（关系网按问句打分）
        mem = self._recall(holder=holder, query=user_text, deep=deep)

        # 语义化：裸字段 → 带单位/换算的中文（防模型换算出错）
        if self.semantic:
            head = semantic_state(head)

        mode = self.config.get("记忆模式", "注入")
        sys_parts = [self._persona(holder), self._action_protocol(deep)]
        if getattr(self.llm, "mode", None) != "rule":
            from .llm import _military_brief, _zongren_answer, _zongren_clarification
            brief = _military_brief(user_text or "", self.role_id, deep)
            if brief:
                sys_parts.append("【本轮军费账】" + brief[0] + "请按此账陈明依据、建议和风险。"
                                 "所缺数字须明言未载。可从本职考虑这一建议。" + brief[1])
            if self.role_id == "shiguan" and any(term in (user_text or "") for term in
                                                ("立储", "储君", "太子", "师傅", "老师", "师承")):
                record = (_zongren_clarification(user_text, deep)
                          or _zongren_answer(user_text, deep, lambda: deep))
                if record:
                    sys_parts.append("【本轮宗人府核对】" + record + "若旧问答与名册不符，按本轮名册呈报。")
        scene = getattr(self, "audience_scene", None)
        from .llm import _palace_facts
        palace = _palace_facts(holder, deep)
        if palace and scene == "chuxiu" and holder.get("type") == 10:
            sys_parts.append(
                "【本次召见场合】\n"
                f"此刻你在储秀阁御前答话，姓名为{holder['name']}，当前名籍为{palace['名籍']}。"
                "自称民女，按本人性情答问。初见先见礼，续谈承接已有对话。"
                "去留与册入后宫须以御批执行回执和本轮名籍为凭；"
                "个人才学、家世和过往相处均以已提供的存档与记忆为据。"
            )
        elif palace and scene == "harem" and holder.get("type") in (2, 4):
            sys_parts.append(
                "【本次召见场合】\n"
                "此刻你在内廷与皇帝相见，已列后宫宫籍，按本轮位分与本人称谓答话。"
                "亲疏取决于当前关系实值和已有相处记忆，册封、赏赐与去向须候御批执行。"
            )
        elif scene == "city" and holder and holder.get("type") == 8 and holder.get("from") == 42:
            sys_parts.append(
                "【本次召见场合】\n"
                f"此刻你在京城驿馆与陛下相见，姓名为{holder['name']}。"
                "你是入府的西域学者，按本人性情、所学与存档简介答话；"
                "只陈述已知身世和亲历，不编造本朝朝政或未记录的经历。"
                "言谈止于此场，陛下离场时由驿馆场景记一次时辰。"
            )
        elif scene == "study":
            sys_parts.append(
                "【本次召见场合】\n"
                "此刻你奉召在养心殿御前答话，按本人的现职、关系和称谓见礼。"
                "奏事可呈可行拟案，候皇帝御笔裁定；进退场以召见流程和实际回执为凭。"
            )
        if palace and scene == ("chuxiu" if holder.get("type") == 10 else "harem"):
            sys_parts.append(
                "【本人宫籍事实】\n" + json.dumps(palace, ensure_ascii=False)
                + "\n本人年岁、资质与上次办结相见日期可据此答复。缺项须据实说明待核实。"
                  "资质只说明本人才学，具体琴曲、书目与既往事迹须有记录才可提及。"
                  "上次办结相见日期以宫籍记录为准，当前对话尚待玩家办结。"
                  "候见印象记录本届殿选中的举止，可承接陛下对此的追问，按本人性情回应。"
                  "再次召见时可回忆这段印象，勿将它说成又发生了一次或扩写出未记载的遭遇。"
            )
        from .person_brief import personal_facts, office_brief
        if holder and scene in ('zongren', 'city'):
            details = personal_facts(holder, deep)
            sys_parts.append('【本轮本人名籍】' + json.dumps(details, ensure_ascii=False)
                             + '。office 是身份，teacher 是现任师傅，training 是培养值，intro 是简介，duty 是当前差事。'
                               '只从本人立场回答。不得杜撰名籍缺项、考试成绩或朝中机密。')
        report = office_brief(user_text or '', self.role_id, deep)
        if report:
            sys_parts.append('【本轮查证】' + report + '本次仅垂询，按实数回答，不拟办。')
        # 本次事由（plotevent 触发个体 encounter 时由 API 塞进来）：
        # 让这个人带着自己的差事/心事来奏对，而不是空手站着聊天。
        task = getattr(self, "scene_task", None)
        if task:
            _you_t = self._address()[1] or "陛下"
            sys_parts.append(
                "【今日事由】\n"
                f"你今日是带着具体事由来见{_you_t}的：{task}\n"
                "- 奏对须先自陈来意（一两句），不说「无事可奏」。\n"
                "- 事由与你的人设/动机冲突时，按你自己的性情化解，可隐瞒、可试探、可申辩。\n"
                "- 不得编造与事由无关的军国大数；数字仍须取数核实。"
            )
        if self.use_tools and self.tools and not getattr(self, "_read_only_turn", False):
            # ⚠️ 称谓不可硬编码「陛下」：太后尊称皇帝、宗室称父皇。
            # 实测真模型下太后/宫女/武林仍被这段规矩引向「户部账册」，
            # 与 persona 的自称（哀家/奴婢/在下）打架。取当前角色的尊称。
            _you = self._address()[1] or "陛下"
            _self, _ = self._address()
            sys_parts.append(
                "【取数规矩·必须遵守】\n"
                f"凡{_you}问及**朝局数字或时间**（国库、人口、皇威、年月等），"
                "你**必须先调用 get_fact 工具**取得准确值，再据实奏对。本人宫籍事实中的年岁、资质与相见日期可直接据册回答。\n"
                "- 严禁凭记忆或推测报数字。\n"
                f"- 严禁推诿说「须查户部账册」「容{_self}核实」。\n"
                "- 工具返回什么，你就照实说什么。\n"
                "提及任何人物前，应先调 query_roster 核对；查无此人须如实回禀。"
            )
            if self.role_id == "shiguan":
                sys_parts.append(
                    "【宗室教养查录】\n"
                    "皇嗣年龄、培养、师承、择师立储资格与当前礼单须先调 query_zongren。"
                    "工具所列皇嗣及师傅已据本轮存档核实，可直接据其姓名与id呈报。"
                    "缺少培养记录须说未载，现任师傅与可聘师傅须按工具回执区分。"
                    "同名请陛下到宗人府核对本人。询问、否定、假设、指代不清或多项口谕均不拟案。"
                    "仅凭本轮明确全名与单项选择的口谕呈案。礼仪格式为「为姓名办理礼名，所选一项」，"
                    "royal_rite 的 op 与 choice 必须对应本人礼单 events 的事项与选项键。"
                    "延师、立储与礼仪均先用 check_action 预检，呈具体拟案候御批。"
                    "办结以御批回执和当前记录为凭，礼单中的待办事项不能当作已经发生。"
                )
        # 记忆模式：工具/混合 → 交代「回忆」工具的用法
        if self.use_tools and mode in ("工具", "混合"):
            sys_parts.append(
                "【回忆规矩·必须遵守】\n"
                "凡陛下问及**你与人物的关系**（交情/是否同党/派系/恩怨）、"
                "**你的家人亲族**、或**此前陛下与你说过的话**，"
                "你**必须先调用 recall_memory 工具**查询，再据实奏对。\n"
                "- 严禁凭印象谈关系（例如凭空说与某尚书「往来较密」）。\n"
                "- 工具查无记录时，直接回「未得其详」，不得编造。"
            )
        # 世界书：只给"称谓 / 地点 / 名号"这类常识，命中才占字（见 worldbook/prompt.py）
        _wb = ""
        try:
            from worldbook import prompt as _wb_prompt
            _wb = _wb_prompt.block(
                user_text,
                enabled=bool(self.config.get("世界书", True)),
                top_k=int(self.config.get("世界书条数", 3)),
                budget=int(self.config.get("世界书字数", 500)),
            )
        except Exception:
            _wb = ""
        if _wb:
            sys_parts.append(_wb)
        sys_parts.append("当前国情（你只知道这些）：\n"
                         + json.dumps(head, ensure_ascii=False))
        self._turn_observation = perception_mod.observation(deep, holder)
        previous = getattr(self, "_last_observation", None)
        memory_role = getattr(self, "_memory_role", None)
        if previous is None and memory_role and self.config.get("对话史", True):
            from . import history_store
            recent = history_store.recent(memory_role, k=1, deep=deep,
                                          scope=getattr(self, "_history_scope", None))
            previous = recent[-1].get("observation") if recent else None
        changes = perception_mod.observed_changes(previous, self._turn_observation)
        if changes:
            sys_parts.append(
                "【距上次相见的已核实变化】\n" + json.dumps(changes, ensure_ascii=False)
                + "\n这些是两次相见时存档实值的差异，时序以游戏钟为准。"
                  "可用自己的口吻自然回应眼前变化；变化原因须有记事或御批回执才可认定，"
                  "未知原因不编成往事。用户未问数值时只表现相应态度。"
            )
        if self.semantic:
            sys_parts.append(semantic_describe())
        if mem:
            sys_parts.append("你的记忆：\n" + json.dumps(mem, ensure_ascii=False)
                             + "\n旧对话只记当时所言，任免与师承请以本轮名册为准。")
        if not deep:
            sys_parts.append("（尚无国情数据，请以寒暄与请示为主）")

        msgs: list[dict[str, str]] = [{"role": "system",
                                       "content": "\n".join(sys_parts)}]
        # 多轮历史
        msgs.extend(self.history[-6:])
        msgs.append({"role": "user", "content": user_text or "(陛下沉默)"})
        return msgs

    # ---------- 5. 解析 ----------

    @staticmethod
    def _parse(content: str) -> tuple[str, list]:
        """LLM 输出 → (reply, intents)。非 JSON 则整段当文本。"""
        s = (content or "").strip()
        if s.startswith("```"):
            s = s.strip("`")
            if s.startswith("json"):
                s = s[4:]
            s = s.strip()
        try:
            j = json.loads(s)
            if isinstance(j, dict) and isinstance(j.get("reply"), str):
                return j["reply"], (j.get("intents") or [])
        except Exception:
            pass
        return content, []

    # ---------- 6. 行动 ----------

    @staticmethod
    def _historian_response(question, deep, reply, intents):
        """模型不能把问话改成口谕，也不能替陛下改人、改选项或加拟第二折。"""
        from .llm import _zongren_clarification, _zongren_order

        clarification = _zongren_clarification(question, deep)
        if clarification:
            return clarification, []
        if not intents:
            return reply, []
        order = _zongren_order(question, deep)
        item = intents[0] if isinstance(intents, list) and len(intents) == 1 else None
        if not order or not isinstance(item, dict):
            return "臣未呈案。请明示名册中的全名与单项办理选择，宗室礼仪可先查本人礼单。", []
        for key in ("action", "target_role", "teacher", "op", "choice", "title", "wedding"):
            if type(item.get(key)) is not type(order.get(key)) or item.get(key) != order.get(key):
                return "拟案人选或事项与本轮口谕不符，臣未呈案，请重新核定。", []
        # 模型若附带旧绑定、姓名等，先按本轮快照核验，再交御案重新核验当前档。
        checked = dict(item, agent="shiguan")
        ok, reason = actions.validate(checked, deep)
        if not ok:
            return str(reason), []
        if order["action"] == "royal_rite":
            reply = f"臣拟请{checked['御批指引']}，候陛下朱批。"
        elif order["action"] == "lichu":
            reply = f"臣拟请立{checked['target_name']}为太子，候陛下朱批。"
        elif order["action"] == "zeshi":
            reply = f"臣拟请延请{checked['teacher_name']}教导{checked['target_name']}，候陛下朱批。"
        return reply, [order]

    def _pending_retry(self, intent, context):
        """断线后重发同一拟案，找回当前档中原封未批的一折。"""
        import save_store as ss
        from .api import _staged_rows, _intent_payload

        slot = self._history_scope
        if not context or slot != (ss.active_slot() or ss.DEFAULT_SLOT):
            return None
        doc = ss.load(slot)
        if not doc or context.get("source") != f"save_store:{slot}@rev{doc.get('rev')}":
            return None
        rows = _staged_rows()
        if not rows:
            return None
        state = context["deep"]
        candidate = dict(intent)
        valid, _ = actions.validate(candidate, state)
        if not valid:
            return None
        signature = actions.proposer_signature(candidate["agent"], state)
        for _, pending in rows:
            if pending.get("slot") != slot:
                continue
            for saved in pending.get("intents") or [pending.get("intent")]:
                if (isinstance(saved, dict) and saved.get("_approval_id")
                        and saved.get("_approval_epoch") == doc.get("approval_epoch")
                        and saved.get("_proposer") == signature
                        and _intent_payload(saved) == _intent_payload(candidate)
                        and pending.get("raw") == json.dumps(doc["arch"], ensure_ascii=False)):
                    return saved
        return None

    def _stage(self, intents: list, cancelled=None) -> tuple[list, list]:
        """以权威档校验并呈御案；只有御批执行层可以改正式存档。"""
        from .api import _stage_direct, _approval_lock
        staged, rejected = [], []
        for item in intents if isinstance(intents, list) else []:
            if not isinstance(item, dict):
                continue
            intent = dict(item, agent=self.role_id)
            context = getattr(self, "_turn_context", None)
            with _approval_lock:
                if cancelled and cancelled():
                    break
                existing = self._pending_retry(intent, context)
                if existing:
                    if existing not in staged:
                        staged.append(existing)
                    continue
                if cancelled and cancelled():
                    break
                result = _stage_direct({"agent": self.role_id, "intent": intent,
                                        "slot": self._history_scope}, context=context)
            if result.get("ok"):
                staged.extend(result.get("intents") or [])
            else:
                rejected.append({"intent": intent, "reason": result.get("reason", "拟办未成")})
        return staged, rejected

    # ---------- 主循环 ----------

    def chat(self, user_text: str, remember: bool = True,
             on_event=None, cancelled=None) -> AgentResponse:
        """一轮对话。

        on_event：可选流式回调（HTTP 层用）。传入则走真流式，
        实时回报 {"type":"delta"|"tool"|"reset"}，详见 toolcall.run_with_tools。
        cancelled 是可选的停止信号查询函数。停止后不另行拟案或写入对话史。
        """
        t0 = time.time()
        meta: dict[str, Any] = {"role_id": self.role_id, "mode": getattr(self.llm, "mode", ""),
                                "名号": self.spec.get("名号")}

        def stopped():
            return AgentResponse(ok=False, error="已停止生成，口谕可重试",
                                 meta={**meta, "cancelled": True, "ms": round((time.time() - t0) * 1000)})

        if cancelled and cancelled():
            if self.person_changed:
                return AgentResponse(ok=False, error="召见的人物或职务已变更，请重新读取人物资料。",
                                     meta={**meta, "person_changed": True})
            return stopped()

        deep, src = make_brief.deep_state()
        if deep is None:
            deep = {}
        meta["数据源"] = src
        self.person_changed = False
        # 首次召见还没有历史会话，必须核对这一轮实际读取的底档。
        if self.expected_slot or self.expected_revision is not None:
            from .history_store import save_scope
            rev = re.search(r"@rev([0-9]+)$", str(src))
            if ((self.expected_slot and save_scope(deep, src) != self.expected_slot)
                    or (self.expected_revision is not None
                        and (not rev or int(rev[1]) != self.expected_revision))):
                self.person_changed = True
                return AgentResponse(ok=False, error="存档已更新，请重读人物后再传旨。",
                                     meta={**meta, "person_changed": True})

        # 生命周期短路：空缺/亡故不调 LLM
        if self.persona is not None:
            # 动态角色绑的是「人」：档中查无此人（亡故/离场）即短路
            holder = self.persona.find_holder(deep)
            if holder is None:
                self._sync_context(deep, None, src)
                不在话术 = (f"「{self.persona.role_name}」已不在朝中"
                          f"（或已亡故、或已离场），无从奏对。")
                if remember:
                    self.history.append({"role": "user", "content": user_text})
                    self.history.append({"role": "assistant", "content": 不在话术})
                return AgentResponse(ok=True, reply=不在话术,
                                     meta={**meta, "vacant": True})
            meta["persona"] = {"key": self.persona.key, "模板": self.persona.模板}
        else:
            office = agents.office_of(self.role_id)
            if office is not None and not agents.holder_of(
                    deep, office, agents.role_type_of(self.role_id)):
                self._sync_context(deep, None, src)
                空缺话术 = f"「{self.spec['名号']}」之位现正空悬（其人已被罢免或尚未任命），臣无从奏对。"
                if remember:
                    self.history.append({"role": "user", "content": user_text})
                    self.history.append({"role": "assistant", "content": 空缺话术})
                return AgentResponse(ok=True, reply=空缺话术, meta={**meta, "vacant": True})

            holder = agents.holder_of(deep, office, agents.role_type_of(self.role_id)) if office else None

        expected = self.expected_person_id
        if expected is not None:
            from .persona import _role_id
            actual = (holder or {}).get("id")
            if _role_id(actual) != _role_id(expected):
                self.person_changed = True
                self._sync_context(deep, holder, src)
                return AgentResponse(ok=False, error="召见的人物或职务已变更，请重新读取人物资料。",
                                     meta={**meta, "person_changed": True})
        self._sync_context(deep, holder, src)
        if self.persona is not None and holder and holder.get("type") in (2, 4, 10):
            expected_scene = "chuxiu" if holder["type"] == 10 else "harem"
            if self.audience_scene == expected_scene:
                self._turn_context["palace_audience"] = expected_scene
        if (self.persona is not None and holder and holder.get("type") == 8
                and holder.get("from") == 42 and self.audience_scene == "city"):
            self._turn_context["palace_audience"] = "city"
        if self.persona is not None and holder and self.audience_scene == "zongren":
            import actions as royal_actions
            if any(r["id"] == holder["id"] for r in royal_actions.zongren_children(deep)):
                self._turn_context["palace_audience"] = "zongren"
        meta["名号"] = self.spec.get("名号")
        if self.persona is not None:
            meta["persona"] = self.persona.to_dict()
        # 生命周期与实时称谓先更新，再做角色内输入检查。
        name_query = user_text
        if self._turn_context.get("palace_audience") and re.fullmatch(
                r"你(?:是谁|是何人|叫什么(?:名字)?)[？?。！!]*", (user_text or "").strip()):
            name_query = "请报姓名。"
        blocked = self.guard.pre_check(name_query)
        if blocked is not None:
            reply = blocked.reply
            meta["guard_pre"] = {"blocked": True, "reason": blocked.reason,
                                 "matched": blocked.matched}
            meta["ms"] = round((time.time() - t0) * 1000)
            if remember:
                self.history.append({"role": "user", "content": user_text})
                self.history.append({"role": "assistant", "content": reply})
            return AgentResponse(
                ok=True, reply=reply,
                guard={"passed": True, "stage": "pre", "reason": blocked.reason,
                       "flags": [], "rewritten": True}, meta=meta)

        # 3+4. 组装 + 调用。人物快捷问答走只读路径，明确口谕仍交模型拟办。
        from .person_brief import personal_answer, office_brief, question_kind
        venue = getattr(self, "audience_scene", None)
        self._read_only_turn = False
        query_kind = question_kind(user_text or "", self.role_id, holder, deep, venue)
        verified = ""
        if query_kind == 'personal':
            kind = (holder or {}).get('type')
            from .person_brief import ROYAL
            person_venue = ('zongren' if kind in ROYAL
                            else 'city' if kind == 8 and holder.get('from') == 42 else venue)
            read_only_answer = personal_answer(user_text or "", holder, deep, person_venue,
                                               self._address()[0])
        elif query_kind == 'palace':
            from .llm import _palace_answer
            read_only_answer = _palace_answer(holder, deep, user_text or '')
        elif query_kind == 'office':
            read_only_answer = office_brief(user_text or "", self.role_id, deep)
        elif query_kind == 'historian':
            from .llm import _zongren_answer
            read_only_answer = _zongren_answer(user_text or "", deep, lambda: deep)
        else:
            read_only_answer = ''
        if self.role_id == "shiguan":
            from .tools import verify_heir_question
            verified = verify_heir_question(user_text or "", deep)
        read_only = bool(read_only_answer)
        self._read_only_turn = read_only
        if verified and not read_only:
            self._turn_observation = perception_mod.observation(deep, holder)
        elif not read_only:
            messages = self._build_messages(user_text, deep, holder)
        t_llm = time.time()
        tool_calls = []
        # 记忆模式：混合/工具 → 挂 recall_memory 工具
        _tools = self.tools
        if self._custom_tools and self.config.get("记忆模式") in ("工具", "混合") and self.use_tools:
            _tools = list(self.tools) + self._memory_tools(holder, deep)
        from .llm import local_audience
        binding = local_audience.set((self.role_id, holder, deep, self._turn_context.get("palace_audience")))
        try:
            if read_only:
                content = read_only_answer
                in_tok = out_tok = rounds = 0
                meta["mode"] = "rule"
                meta["read_only"] = True
                self._turn_observation = perception_mod.observation(deep, holder)
            elif verified:
                content = verified
                in_tok = out_tok = rounds = 0
                meta["mode"] = "rule"
            elif self.use_tools and _tools:
                # 工具通道：关键事实由模型主动检索（文献：MRKL/Grounding）
                run = run_with_tools(self.llm, messages, _tools,
                                     max_rounds=6, temperature=0.7,
                                     on_event=on_event, cancelled=cancelled)
                if self.person_changed:
                    return AgentResponse(ok=False, error="召见的人物或职务已变更，请重新读取人物资料。",
                                         meta={**meta, "person_changed": True})
                if getattr(run, "error", ""):
                    raise LLMError(run.error)
                content = run.text
                meta["mode"] = run.mode
                tool_calls = run.tool_calls
                in_tok, out_tok = run.prompt_tokens, run.completion_tokens
                rounds = run.rounds
            else:
                res = self.llm.chat(messages)
                content = res.text
                meta["mode"] = response_mode(self.llm, res)
                in_tok, out_tok = res.prompt_tokens, res.completion_tokens
                rounds = 1
            if not (content or "").strip():
                raise LLMError("未收到完整回复，请重试")
        except (LLMError, TimeoutError, ConnectionError) as e:
            if self.person_changed:
                return AgentResponse(ok=False, error="召见的人物或职务已变更，请重新读取人物资料。",
                                     meta={**meta, "person_changed": True})
            if cancelled and cancelled():
                return stopped()
            return AgentResponse(ok=False, error=f"LLM 调用失败：{e or type(e).__name__}",
                                 meta={**meta, "ms": round((time.time() - t0) * 1000)})
        finally:
            local_audience.reset(binding)
        llm_ms = round((time.time() - t_llm) * 1000)

        # 5. 解析
        reply, intents = (content, []) if read_only else self._parse(content)

        # === 防线 3+4：输出检测与改写（命中则替换为角色话术）===
        reply, guard_report = self.guard.post_check(reply, role=self.spec.get("名号", "臣"))
        # 出戏的回复不可信，丢弃其意图
        if guard_report.get("rewritten"):
            intents = []
        elif guard_report.get("checked"):
            # 格式兜底：剥掉 Markdown（模型常无视铁律第 7 条，仍出 **加粗**/| 表格 |）。
            # 仅在守卫启用时做——守卫关掉即「原样透传」，便于 A/B 与排查。
            from .guard import strip_markdown
            reply, _md_cut = strip_markdown(reply)
            # post_check 只返回 checked/flags/rewritten，须在本层记标记
            if _md_cut:
                guard_report["markdown_stripped"] = True

        # 6. 行动。只读答复终局丢弃任何意图，手动传旨仍走原有校验和御批。
        if read_only:
            intents = []
        if self.role_id == "shiguan" and not verified and not read_only and not guard_report.get("rewritten"):
            reply, intents = self._historian_response((user_text or "").strip(), deep, reply, intents)
        if cancelled and cancelled():
            return stopped()
        if cancelled is None:
            staged, rejected = self._stage(intents)
        else:
            staged, rejected = self._stage(intents, cancelled=cancelled)
        if cancelled and cancelled():
            if self.person_changed:
                return AgentResponse(ok=False, error="召见的人物或职务已变更，请重新读取人物资料。",
                                     meta={**meta, "person_changed": True})
            return stopped()

        # 7. 组装返回
        meta.update({
            "in_tokens": in_tok,
            "out_tokens": out_tok,
            "llm_ms": llm_ms,
            "ms": round((time.time() - t0) * 1000),
            "rounds": rounds,
        })
        if tool_calls:
            meta["tool_calls"] = [{"name": c["name"], "args": c["arguments"]}
                                  for c in tool_calls]
        if staged:
            if getattr(self, "approval_ui", "legacy") == "scene":
                reply += "\n（拟案已呈待御批，候陛下御笔准驳。）"
            else:
                reply += "\n（已拟动作暂存，待陛下御笔：http://127.0.0.1:8439/game/world_write.html）"
        for n in rejected:
            reply += f"\n（驳回：{n['intent'].get('action')} — {n['reason']}）"

        if remember:
            self.history.append({"role": "user", "content": user_text})
            self.history.append({"role": "assistant", "content": reply})
            if not guard_report.get("rewritten"):
                self._last_observation = self._turn_observation

        # 8. 对话史落盘（P2 续）：失败不影响主流程
        if remember and self.config.get("对话史", True):
            try:
                from . import history_store as _hs
                _hs.record(self._memory_role, user_text, reply, deep=deep,
                           enabled=True, scope=self._history_scope,
                           observation=self._turn_observation
                           if not guard_report.get("rewritten") else None)
            except Exception:
                pass

        return AgentResponse(
            ok=True, reply=reply, intents=intents,
            staged=staged, rejected=rejected,
            guard={"passed": not guard_report.get("rewritten"),
                   "stage": "post", "flags": guard_report.get("flags", []),
                   "rewritten": guard_report.get("rewritten", False),
                   "markdown_stripped": guard_report.get("markdown_stripped", False)},
            meta=meta,
        )

    def reset(self) -> None:
        """清空对话历史。"""
        self.history.clear()
        self._last_observation = None


# ============================================================
# 自检
# ============================================================

if __name__ == "__main__":
    from .llm import MockLLM

    print("=" * 60)
    print("runtime.py 自检（使用 MockLLM，不联网）")
    print("=" * 60)

    rec: list = []
    ag = Agent("chancellor", MockLLM(recorder=rec))
    resp = ag.chat("丞相，国库几何？")

    print("\n[回复]", resp.reply)
    print("[meta]", json.dumps(resp.meta, ensure_ascii=False, indent=1))
    print("[guard]", resp.guard)
    print("[喂给 LLM 的 system 前 200 字]")
    print((rec[0][0]["content"][:200] + "…") if rec else "(无)")

    assert resp.ok, f"应成功: {resp.error}"
    assert "丞相" in rec[0][0]["content"], "system 应含角色名"
    assert "在位重臣" in rec[0][0]["content"], "system 应含锚点"
    print("\n自检通过 [OK]")
