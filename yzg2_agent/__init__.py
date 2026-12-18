# -*- coding: utf-8 -*-
"""yzg2_agent —— 多角色 LLM Agent 运行时（独立于外部框架）

P0 阶段产物：
  llm.py       裸 LLM 客户端（OpenAI 兼容 + Mock）
  runtime.py   单角色对话主循环

后续阶段：
  perception.py  视图切片（P1）
  memory.py      记忆注入（P2）
  guard.py       六道防线（P4）
  persona.py     模板族生成（P5）
  api.py         HTTP 服务（P6）
"""
from .llm import (LLMClient, LLMError, QuotaExceeded, OpenAICompat, MockLLM,
                  GatewayLLM, RuleLLM, FallbackLLM, make_llm, ChatResult,
                  from_env)
from .runtime import Agent, AgentResponse
from .guard import Guard, Blocked
from .semantic import semantic_state, semantic_field, to_chinese_amount
from .toolcall import Tool, ToolRun, run_with_tools
from .tools import get_fact, query_roster, list_offices, build_tools
from .persona import (Persona, resolve as resolve_persona, office_name,
                      hard_rules, template_of, list_templates, TEMPLATES)
from .perception import (head_view, slice_view, perceive, template_view_keys,
                         TEMPLATE_VIEWS, VIEW_BUDGET_CHARS)
from .bio import (Bio, bio_of, bio_card, xingge_of, xingge_name, xingge_type,
                  xingge_traits, talk_of, family_of, family_name, family_tier,
                  family_story, jianjie, parents, attrs_of, attrs_line)
from .memory import (Relations, relations_of, relations_line, recall,
                     recall_items, recall_for, FACTION_NAMES, DEFAULT_BUDGET)
from .motive import (Motive, motive_of, motive_block,
                     YEXIN_LINES, ZHONG_LINES, DAODE_LINES)
from . import history_store

__all__ = [
    "LLMClient", "LLMError", "QuotaExceeded", "OpenAICompat", "MockLLM",
    "GatewayLLM", "RuleLLM", "FallbackLLM", "make_llm", "ChatResult", "from_env",
    "Agent", "AgentResponse",
    "Guard", "Blocked",
    "semantic_state", "semantic_field", "to_chinese_amount",
    "Tool", "ToolRun", "run_with_tools",
    "get_fact", "query_roster", "list_offices", "build_tools",
    "Persona", "resolve_persona", "office_name", "hard_rules",
    "template_of", "list_templates", "TEMPLATES",
    "head_view", "slice_view", "perceive", "template_view_keys",
    "TEMPLATE_VIEWS", "VIEW_BUDGET_CHARS",
    "Bio", "bio_of", "bio_card", "xingge_of", "xingge_name", "xingge_type",
    "xingge_traits", "talk_of", "family_of", "family_name", "family_tier",
    "family_story", "jianjie", "parents", "attrs_of", "attrs_line",
    "Relations", "relations_of", "relations_line", "recall",
    "recall_items", "recall_for", "FACTION_NAMES", "DEFAULT_BUDGET",
    "Motive", "motive_of", "motive_block",
    "YEXIN_LINES", "ZHONG_LINES", "DAODE_LINES",
    "history_store",
]
__version__ = "1.0.0-p8"
