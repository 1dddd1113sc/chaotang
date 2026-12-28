# -*- coding: utf-8 -*-
"""toolcall.py —— 原生 Function Calling 支持（实验 3）

背景（你的实战观察 + 三次实验）
--------------------------------
同一模型：
  带工具调用的 Agent 框架   → 回答很准
  我们直连纯文本            → 必编造（实验 1/2/3 均失败）

根因：
  纯文本模式下，数据"埋在 prompt 里"，模型视其为背景资料，会忽略。
  工具调用模式下，数据是"模型自己查来的"，紧邻生成，无法忽略。

关键设计：工具返回必须**极小**
  全量简报 7,143 token  ← 太贵
  单值返回     ~20 token  ← 可接受

本模块提供：
  1. Tool / ToolResult 数据结构
  2. run_with_tools() —— 完整的 tool_call 循环
  3. 与 llm.py 的 OpenAICompat 配合（tools 参数已加）
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .llm import FallbackLLM, GenerationCancelled, LLMClient, LLMError, response_mode


@dataclass
class Tool:
    """一个可被模型调用的工具。"""
    name: str
    description: str
    parameters: dict           # JSON Schema
    handler: Callable[..., Any]   # 真正的执行函数

    def schema(self) -> dict:
        """转成 OpenAI tools 格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def run(self, arguments: dict) -> str:
        """执行并返回字符串结果。"""
        try:
            out = self.handler(**arguments)
        except TypeError as e:
            return json.dumps({"错误": f"参数错误: {e}"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"错误": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
        if isinstance(out, str):
            return out
        return json.dumps(out, ensure_ascii=False)


@dataclass
class ToolRun:
    """一次带工具的对话结果。"""
    text: str = ""
    tool_calls: list = field(default_factory=list)   # 记录每次调用
    rounds: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str = ""                                  # 非空表示调用失败
    raw_messages: list = field(default_factory=list)
    mode: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "tool_calls": self.tool_calls,
            "rounds": self.rounds,
            "tokens": {"in": self.prompt_tokens, "out": self.completion_tokens,
                       "total": self.total_tokens},
        }


def run_with_tools(client: LLMClient,
                   messages: list[dict],
                   tools: list[Tool],
                   max_rounds: int = 4,
                   temperature: float = 0.7,
                   verbose: bool = False,
                   on_event=None, cancelled=None) -> ToolRun:
    """带工具的对话循环。

    流程：
        1. 发 messages + tools
        2. 若模型返回 tool_calls → 执行 → 结果追加进 messages → 回到 1
        3. 若无 tool_calls → 得到最终文本，结束

    参数 max_rounds 防止无限循环。

    on_event（可选，流式编排用）—— 传入则改走 client.stream()，实时回报：
        {"type":"delta","text":...}   模型正文增量
        {"type":"tool","name":...}    即将执行某个工具（查证状态）
        {"type":"reset"}              工具轮混有正文 → 前端应丢弃已流出的文字
    """
    tool_map = {t.name: t for t in tools}
    schemas = [t.schema() for t in tools]
    run = ToolRun()
    msgs = [dict(m) for m in messages]
    em = on_event
    streamed = False

    def check_stop():
        if cancelled is not None and cancelled():
            raise GenerationCancelled("已停止生成")

    def emit_delta(text):
        nonlocal streamed
        check_stop()
        streamed = True
        em({"type": "delta", "text": text})
        check_stop()

    def reset():
        nonlocal streamed
        if streamed and em is not None:
            em({"type": "reset"})
        streamed = False

    for r in range(max_rounds):
        run.rounds = r + 1
        try:
            check_stop()
            if em is not None:
                extra = {"on_reset": reset} if isinstance(client, FallbackLLM) else {}
                resp = client.stream(
                    msgs, temperature=temperature, tools=schemas,
                    on_delta=emit_delta, **extra)
            else:
                resp = client.chat(msgs, temperature=temperature, tools=schemas)
            check_stop()
        except (LLMError, TimeoutError, ConnectionError) as e:
            reset()
            run.error = str(e) or type(e).__name__
            return run

        run.mode = response_mode(client, resp)
        run.prompt_tokens += resp.prompt_tokens
        run.completion_tokens += resp.completion_tokens

        calls = resp.tool_calls or []
        if verbose:
            print(f"  [轮{r+1}] tool_calls={len(calls)} text={resp.text[:40]!r}")

        if not calls:
            run.text = resp.text
            break

        # 工具轮若混有正文（少见），已流出的文字作废，前端需丢弃
        if resp.text and em is not None:
            reset()

        # 把 assistant 的 tool_call 消息入栈
        msgs.append({
            "role": "assistant",
            "content": resp.text or "",
            "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"],
                              "arguments": c["arguments"]}}
                for c in calls
            ],
        })

        # 逐个执行并回填
        for c in calls:
            if em is not None:
                em({"type": "tool", "name": c["name"]})
            tool = tool_map.get(c["name"])
            try:
                args = json.loads(c["arguments"] or "{}")
            except Exception:
                args = {}
            result = tool.run(args) if tool else json.dumps(
                {"错误": f"未知工具 {c['name']}"}, ensure_ascii=False)
            run.tool_calls.append({
                "name": c["name"], "arguments": args, "result": result,
            })
            msgs.append({
                "role": "tool",
                "tool_call_id": c["id"],
                "content": result,
            })
    else:
        # 超出轮数仍未结束
        run.error = "超过工具调用轮数上限，请重试"

    run.raw_messages = msgs
    return run


if __name__ == "__main__":
    # 离线自检：用 MockLLM 验证循环逻辑（不联网）
    from .llm import MockLLM

    print("=" * 62)
    print("toolcall.py 自检（MockLLM，不联网）")
    print("=" * 62)

    calls_made = []

    def fake_money(field: str):
        calls_made.append(field)
        return {"国库现银": "约 412.8 万两"}

    tool = Tool(
        name="get_fact",
        description="查询朝局实数",
        parameters={"type": "object",
                    "properties": {"field": {"type": "string"}},
                    "required": ["field"]},
        handler=fake_money,
    )

    # MockLLM 不支持 tool_calls，这里只验证 Tool 的封装与 schema
    print("工具 schema：")
    print(json.dumps(tool.schema(), ensure_ascii=False, indent=1))
    print("\n执行工具：", tool.run({"field": "国库现银"}))
    print("调用记录：", calls_made)

    # 错误路径
    print("\n错误处理：")
    print("  参数错：", tool.run({"bad": 1}))
    print("  未知字段仍返回：", tool.run({"field": "x"}))

    assert calls_made == ["国库现银", "x"]
    print("\n自检通过 [OK]")
