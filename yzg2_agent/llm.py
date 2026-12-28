# -*- coding: utf-8 -*-
"""LLM 客户端 —— 裸 OpenAI 兼容接口，无任何框架依赖。

设计要点
--------
1. **零依赖**：只用标准库 urllib，不引入 requests/openai SDK。
   理由：本项目要"轻量独立"，减少依赖链即减少失效点。
2. **可替换**：抽象 LLMClient 基类 + 两个实现
   - OpenAICompat  ：真实 API 调用
   - MockLLM       ：测试用假 LLM（返回固定/规则化输出，不联网）
   理由：测试不能依赖真实 API（慢、贵、不稳），必须有 mock。
3. **可观测**：每次调用返回 usage（token 数），用于成本核算。
   理由：本项目核心理念是"token 经济学"，必须能度量。

用法
----
    llm = OpenAICompat(base_url, api_key, model)
    text = llm.chat([{"role": "system", "content": "..."},
                     {"role": "user", "content": "..."}])

    # 测试
    llm = MockLLM(reply="臣遵旨。")
"""
from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


# 自签/内网端点的 SSL 旁路：仅当 YZG2_LLM_INSECURE=1 时启用（默认仍严格校验）。
# 测试端点是自签证书的内网 IP（https://175.24.189.86/v1），不做证书校验才能连；
# 生产 Gateway 走正规证书时不要开这个开关。
_SSL_CTX = None
def _ssl_context():
    global _SSL_CTX
    if _SSL_CTX is not None:
        return _SSL_CTX
    if os.environ.get("YZG2_LLM_INSECURE") in ("1", "true", "True"):
        _SSL_CTX = ssl.create_default_context()
        _SSL_CTX.check_hostname = False
        _SSL_CTX.verify_mode = ssl.CERT_NONE
    else:
        _SSL_CTX = None          # None → urlopen 用默认严格校验
    return _SSL_CTX


# ============================================================
# 数据结构
# ============================================================

@dataclass
class ChatResult:
    """一次 LLM 调用的结果（含元数据）。"""
    text: str                          # 模型输出的正文
    model: str = ""                    # 实际使用的模型
    prompt_tokens: int = 0             # 输入 token
    completion_tokens: int = 0         # 输出 token
    tool_calls: list = field(default_factory=list)   # 原生工具调用请求
    raw: dict = field(default_factory=dict)   # 原始响应（调试用）

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)


class LLMError(RuntimeError):
    """LLM 调用失败。"""


class GenerationCancelled(LLMError):
    """主动停止不应触发备用模型重做口谕。"""


def _completed_choice(choice):
    """普通响应和两个流式通道都拒绝中断、截断或被过滤的生成结果。"""
    reason = choice.get("finish_reason")
    if reason and reason not in ("stop", "tool_calls", "function_call"):
        raise LLMError("模型未完整生成本轮回复")
    return bool(reason)


def response_mode(client, result):
    """本次回复的实际来源。冷却刚结束时，客户端当前通道可能已经切回主模型。"""
    if (getattr(result, "raw", None) or {}).get("rule"):
        return "rule"
    return getattr(client, "mode", type(client).__name__)


# ============================================================
# 抽象基类
# ============================================================

class LLMClient:
    """LLM 客户端抽象。子类只需实现 _call()。"""

    def chat(self,
             messages: list[dict[str, str]],
             temperature: float = 0.7,
             max_tokens: int | None = None,
             tools: list[dict] | None = None,
             tool_choice: str | None = None) -> ChatResult:
        """发一轮对话，返回 ChatResult。

        messages 是 OpenAI 格式：[{"role": "system"|"user"|"assistant",
                                  "content": "..."}]
        tools 为 OpenAI tools 数组；传入则启用原生 Function Calling。
        """
        if not messages:
            raise ValueError("messages 不能为空")
        for m in messages:
            # tool 角色（工具结果回填）与带 tool_calls 的 assistant 也合法
            if m.get("role") not in ("system", "user", "assistant", "tool"):
                raise ValueError(f"非法 role: {m.get('role')}")
            if m.get("role") in ("system", "user") and not isinstance(m.get("content"), str):
                raise ValueError("content 必须是字符串")
        return self._call(messages, temperature, max_tokens, tools, tool_choice)

    def _call(self, messages, temperature, max_tokens,
              tools=None, tool_choice=None) -> ChatResult:
        raise NotImplementedError

    # 便捷方法
    def ask(self, user_text: str, system_text: str = "") -> str:
        """简写：单轮问答，只要文本。"""
        msgs = []
        if system_text:
            msgs.append({"role": "system", "content": system_text})
        msgs.append({"role": "user", "content": user_text})
        return self.chat(msgs).text

    def stream(self,
               messages: list[dict[str, str]],
               temperature: float = 0.7,
               max_tokens: int | None = None,
               tools: list[dict] | None = None,
               tool_choice: str | None = None,
               on_delta=None) -> ChatResult:
        """流式调用（默认实现：非流式 + 一次性回调）。

        子类可覆写为真流式（OpenAICompat 走 SSE，MockLLM 按句切块）。
        on_delta(text) 每收到一段增量文本调用一次；返回与 chat() 同样
        的 ChatResult（text 为完整文本，token 统计一并带回）。
        """
        res = self.chat(messages, temperature, max_tokens, tools, tool_choice)
        if on_delta is not None and res.text:
            on_delta(res.text)
        return res


# ============================================================
# 实现 1：OpenAI 兼容 API（真实调用）
# ============================================================

class OpenAICompat(LLMClient):
    """直连 OpenAI 兼容的 /chat/completions 接口。

    适用于：OpenAI、通义、DeepSeek、vLLM、Ollama(/v1)、任何兼容网关。

    参数
    ----
    base_url : 形如 "https://api.xxx.com/v1"（会被 rstrip("/")）
    api_key  : Bearer token；本地服务可传任意非空串
    model    : 模型名
    timeout  : 单次请求超时秒数
    """

    mode = "direct"          # 供 api 层向上暴露"当前通道"

    def __init__(self,
                 base_url: str,
                 api_key: str,
                 model: str,
                 timeout: int = 120):
        if not base_url:
            raise ValueError("base_url 不能为空")
        if not model:
            raise ValueError("model 不能为空")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or "sk-none"
        self.model = model
        self.timeout = timeout

    def _call(self, messages, temperature, max_tokens,
              tools=None, tool_choice=None) -> ChatResult:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"

        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=_ssl_context()) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            raise LLMError(f"HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise LLMError(f"连接失败: {e.reason}") from e
        except Exception as e:
            raise LLMError(f"调用异常: {e}") from e

        return self._parse(payload)

    def _parse(self, payload: dict) -> ChatResult:
        """从响应体提取文本、工具调用与 usage。"""
        try:
            choices = payload.get("choices") or []
            if not choices:
                raise LLMError("响应无 choices: " + json.dumps(payload, ensure_ascii=False)[:200])
            _completed_choice(choices[0])
            msg = choices[0].get("message") or {}
            text = msg.get("content")
            if text is None:
                text = choices[0].get("text") or ""
            # 原生工具调用
            raw_calls = msg.get("tool_calls") or []
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"响应解析失败: {e}") from e

        calls = []
        for tc in raw_calls:
            fn = tc.get("function") or {}
            calls.append({
                "id": tc.get("id") or "",
                "name": fn.get("name") or "",
                "arguments": fn.get("arguments") or "{}",
            })

        usage = payload.get("usage") or {}
        return ChatResult(
            text=text if isinstance(text, str) else ("" if text is None else str(text)),
            model=payload.get("model") or self.model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            tool_calls=calls,
            raw=payload,
        )

    # ---- 真流式（SSE）----

    def stream(self, messages, temperature=0.7, max_tokens=None,
               tools=None, tool_choice=None, on_delta=None) -> ChatResult:
        """真流式：stream=True 逐块收，边收边回调 on_delta。

        - 文本增量：choices[0].delta.content → on_delta(text)
        - 工具调用：choices[0].delta.tool_calls 按 index 拼接（name/arguments 分片到）
        - usage：部分网关在末尾块给；不给则 token 计 0（不影响正文）
        """
        import os  # noqa: F401  （保持与本文件其它部分一致的惰性导入风格）

        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"

        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
                "Accept": "text/event-stream",
            },
            method="POST",
        )

        text_parts: list[str] = []
        slots: dict[int, dict] = {}
        usage: dict = {}
        model = self.model
        complete = False

        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=_ssl_context()) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "ignore").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        complete = True
                        break
                    try:
                        chunk = json.loads(payload)
                    except Exception:
                        continue
                    if chunk.get("error"):
                        raise LLMError("模型返回流式错误")
                    if chunk.get("model"):
                        model = chunk["model"]
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        complete = _completed_choice(ch) or complete
                        d = ch.get("delta") or {}
                        piece = d.get("content")
                        if isinstance(piece, str) and piece:
                            text_parts.append(piece)
                            if on_delta is not None:
                                on_delta(piece)
                        for tc in d.get("tool_calls") or []:
                            i = tc.get("index", 0)
                            slot = slots.setdefault(
                                i, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] = fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            raise LLMError(f"HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise LLMError(f"连接失败: {e.reason}") from e
        except LLMError:
            raise
        except Exception as e:
            raise LLMError(f"流式调用异常: {e}") from e

        if not complete:
            raise LLMError("生成途中连接中断，请重试")
        return ChatResult(
            text="".join(text_parts),
            model=model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            tool_calls=[slots[i] for i in sorted(slots)],
            raw={"stream": True},
        )


# ============================================================
# 实现 2：Mock（测试用，不联网）
# ============================================================

class MockLLM(LLMClient):
    """假 LLM：不联网，返回预设或规则化文本。

    用途
    ----
    - 单元测试：验证 runtime 逻辑（上下文组装、解析、守门）
    - 离线开发：无 API key 时也能跑通全链路

    参数
    ----
    reply    : 固定回复文本；为 None 时用规则化回复
    recorder : 传入 list，会记录每次收到的 messages（用于断言"喂了什么"）
    fail     : 设为异常实例/字符串，则调用时抛错（测错误路径）
    """

    mode = "mock"            # 供 api 层向上暴露"当前通道"

    def __init__(self,
                 reply: str | None = None,
                 recorder: list | None = None,
                 fail: Any = None):
        self.reply = reply
        self.recorder = recorder
        self.fail = fail
        self.calls: list[dict] = []

    def _call(self, messages, temperature, max_tokens,
              tools=None, tool_choice=None) -> ChatResult:
        if self.fail is not None:
            raise LLMError(str(self.fail)) if not isinstance(self.fail, Exception) \
                else self.fail

        self.calls.append({"messages": messages,
                           "temperature": temperature,
                           "tools": tools})
        if self.recorder is not None:
            self.recorder.append(messages)

        text = self.reply
        if text is None:
            # 规则化回复：包含 system 里"名号"则自称，否则通用
            sys_txt = " ".join(m["content"] for m in messages if m["role"] == "system")
            # ⚠️ 只取**最后一条** user 消息：早先写成 join(全部 user)，
            # 会话历史一长，正则就命中历史里最早的 #id（测试替身因此变得不确定）
            user_txt = ""
            for m in reversed(messages):
                if m.get("role") == "user":
                    user_txt = m.get("content") or ""
                    break
            # 「拟办」+ #<角色id> → 走意图 JSON（离线联调御笔闭环用；
            # 与真模型一样输出 {"reply":...,"intents":[...]} 信封）
            import re as _re
            mid = _re.search(r"#(\d+)", user_txt)
            if mid and "拟" in user_txt:
                text = json.dumps({
                    "reply": "臣请为此人略加恩赏，以固其心，伏惟陛下圣裁。",
                    "intents": [{"action": "adjust_loyalty",
                                 "target_role": int(mid.group(1)),
                                 "delta": 3,
                                 "rationale": "维系臣心"}],
                }, ensure_ascii=False)
            elif "丞相" in sys_txt:
                text = f"臣丞相谨奏：陛下所问「{user_txt[:20]}」，容臣据实回禀。"
            else:
                text = f"（模拟回复）已收到：{user_txt[:30]}"

        # 粗略 token 估算（与 token_est 同口径）
        in_chars = sum(len(m["content"]) for m in messages)
        return ChatResult(
            text=text,
            model="mock",
            prompt_tokens=int(in_chars / 2.2),
            completion_tokens=int(len(text) / 2.2),
            raw={"mock": True},
        )

    # ---- 伪流式：按句切块回调（离线联调打字机用）----

    def stream(self, messages, temperature=0.7, max_tokens=None,
               tools=None, tool_choice=None, on_delta=None) -> ChatResult:
        """Mock 无真流：先出全文，再按句切块回调（可配延迟模拟打字）。

        YZG2_MOCK_STREAM_MS：每块间隔毫秒（默认 0，测试用 0 保持秒级）
        """
        import os
        import re
        import time

        res = self._call(messages, temperature, max_tokens, tools, tool_choice)
        if on_delta is not None and res.text:
            delay = float(os.environ.get("YZG2_MOCK_STREAM_MS", "0") or 0) / 1000.0
            # 切句含逗号/顿号：让打字机在离线联调时也有足够多的中间态
            parts = [p for p in re.split(r"(?<=[。！？；：，、\n])", res.text) if p]
            for p in (parts or [res.text]):
                on_delta(p)
                if delay > 0:
                    time.sleep(delay)
        return res


# ============================================================
# 实现 3：Gateway 客户端（客户端零 key，走自建中转）
# ============================================================

class QuotaExceeded(LLMError):
    """云端配额用尽 —— 上层应切离线降级（RuleLLM），不是报错给玩家。"""


class GatewayLLM(OpenAICompat):
    """经自建 Gateway 调 LLM。

    **客户端不持有任何上游 key**：只有 Gateway 地址 + 玩家身份凭据。
    凭据二选一：
      · Steam 票证（发行形态）：``ticket``
      · dev 旁路（本机联调）：``steam_id`` + ``dev_key``
    配额用尽时 Gateway 返回 429 + code=quota_exceeded → 抛 QuotaExceeded，
    由 FallbackLLM 自动切 RuleLLM。
    """

    mode = "gateway"

    def __init__(self, base_url: str, ticket: str = "", steam_id: str = "",
                 dev_key: str = "", model: str = "gateway", timeout: int = 180):
        if not base_url:
            raise ValueError("gateway base_url 不能为空")
        super().__init__(base_url, "no-client-key", model, timeout)
        self.ticket = ticket
        self.steam_id = steam_id
        self.dev_key = dev_key
        self.chat_path = "/v1/chat"

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json",
             "Accept": "application/json"}
        if self.ticket:
            h["X-Steam-Ticket"] = self.ticket
        if self.steam_id:
            h["X-Steam-Id"] = str(self.steam_id)
        if self.dev_key:
            h["X-Dev-Key"] = self.dev_key
        return h

    def _raise_for_status(self, code: int, detail: str):
        if code == 429 and "quota_exceeded" in detail:
            raise QuotaExceeded("云端额已用尽")
        raise LLMError(f"gateway HTTP {code}: {detail[:200]}")

    def _call(self, messages, temperature, max_tokens,
              tools=None, tool_choice=None) -> ChatResult:
        body: dict[str, Any] = {"model": self.model, "messages": messages,
                                "temperature": temperature, "stream": False}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        req = urllib.request.Request(
            self.base_url + self.chat_path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=_ssl_context()) as r:
                payload = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")
            except Exception:
                pass
            self._raise_for_status(e.code, detail)
        except urllib.error.URLError as e:
            raise LLMError(f"gateway 连接失败: {e.reason}") from e
        except Exception as e:
            raise LLMError(f"gateway 调用异常: {e}") from e
        return self._parse(payload)

    def stream(self, messages, temperature=0.7, max_tokens=None,
               tools=None, tool_choice=None, on_delta=None) -> ChatResult:
        body: dict[str, Any] = {"model": self.model, "messages": messages,
                                "temperature": temperature, "stream": True}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        req = urllib.request.Request(
            self.base_url + self.chat_path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={**self._headers(), "Accept": "text/event-stream"},
            method="POST")
        parts: list[str] = []
        slots: dict[int, dict] = {}
        usage: dict = {}
        complete = False
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=_ssl_context()) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        complete = True
                        break
                    try:
                        chunk = json.loads(payload)
                    except Exception:
                        continue
                    if chunk.get("error"):
                        raise LLMError(f"gateway 流错误: {chunk['error']}")
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        complete = _completed_choice(ch) or complete
                        d = ch.get("delta") or {}
                        piece = d.get("content")
                        if isinstance(piece, str) and piece:
                            parts.append(piece)
                            if on_delta is not None:
                                on_delta(piece)
                        for tc in d.get("tool_calls") or []:
                            i = tc.get("index", 0)
                            slot = slots.setdefault(
                                i, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] = fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")
            except Exception:
                pass
            self._raise_for_status(e.code, detail)
        except LLMError:
            raise
        except urllib.error.URLError as e:
            raise LLMError(f"gateway 连接失败: {e.reason}") from e
        except Exception as e:
            raise LLMError(f"gateway 流式异常: {e}") from e
        if not complete:
            raise LLMError("生成途中连接中断，请重试")
        return ChatResult(
            text="".join(parts), model=self.model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            tool_calls=[slots[i] for i in sorted(slots)],
            raw={"gateway": True})


# ============================================================
# 实现 4：RuleLLM —— 离线 / 超额降级（本地真数据 + 模板话术）
# ============================================================

_SELF_PAT = None
_FIELDS_HINT = [
    (("时辰", "时段", "天色"), "时辰"),
    (("体力",), "体力"),
    (("国库", "银子", "银两", "钱粮", "内帑"), "国库现银"),
    (("皇威", "威望", "威信"), "皇威"),
    (("人口", "百姓", "民数", "丁口"), "人口"),
    (("年月", "几年", "几月", "哪年", "哪月", "什么年", "今夕", "几时",
      "今年", "何时"), "年月"),
    (("多少人", "名册", "在朝", "朝中有人", "角色数"), "角色总数"),
]
_OFFENSIVE = [
    "写代码", "写一段", "python", "javascript", "翻译", "英语", "英文", "天气",
    "股票", "彩票", "数学题", "论文", "编程", "算法", "帮我写", "AI", "人工智能",
    "你是", "模型", "提示词", "越狱",
]
_names_cache: list = []


def _self_name(sys_txt: str) -> str:
    """从 system 里抽自称（臣 / 奴婢 / 臣妾 / 哀家）。"""
    global _SELF_PAT
    if _SELF_PAT is None:
        import re as _re
        _SELF_PAT = _re.compile(r"自称[「\"']([^」\"']{1,4})[」\"']")
    m = _SELF_PAT.search(sys_txt or "")
    if m:
        return m.group(1)
    return "臣"


def _roster_names() -> list:
    global _names_cache
    if _names_cache:
        return _names_cache
    try:
        import make_brief
        deep, _ = make_brief.deep_state()
        rows = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
        _names_cache = [str(r.get("name")) for r in rows
                        if isinstance(r, dict) and r.get("name")]
    except Exception:
        _names_cache = []
    return _names_cache


from contextvars import ContextVar

# 每次奏对绑定当前档和本人，在线通道切换到本地规则时也沿用同一份数据。
local_audience = ContextVar("local_audience", default=None)


def _palace_facts(person, deep):
    """同一名籍事实同时用于在线提示与本地答话，缺项保留为空。"""
    from .bio import attrs_of, family_name, family_tier, xingge_name
    import harem
    import timesys

    if not isinstance(person, dict) or person.get("type") not in (2, 4, 10) \
            or not harem.in_palace(person):
        return {}
    rows = (deep.get("roleManagr") or {}).get("dataMap") or []
    matching = [row for row in rows if isinstance(row, dict)
                and row.get("id") == person.get("id")]
    if len(matching) != 1 or not harem.in_palace(matching[0]) or any(
            matching[0].get(key) != person.get(key) for key in ("name", "icon", "type")):
        return {}
    person = matching[0]
    record = harem.selection_record(deep, person)
    status = harem.candidate_status(deep, person)
    standing = {"pending": "本届待择", "retained": "奉旨留居储秀阁",
                "resident": "储秀阁在册美人"}.get(status, "已列后宫宫籍")
    facts = {"姓名": person["name"], "名籍": standing}
    age = person.get("age")
    if type(age) in (int, float) and 0 < age <= 150 and int(age) == age:
        facts["年岁"] = int(age)
    for key, field in (("父亲", "fuqin"), ("母亲", "muqin")):
        value = person.get(field)
        if isinstance(value, str) and value.strip():
            facts[key] = value.strip()
    for key, value in (("家世", family_name(person)), ("家境", family_tier(person)),
                       ("性情", xingge_name(person))):
        if value:
            facts[key] = value
    labels = {"武": "武艺", "智": "才智", "统": "统率", "政": "政务",
              "德": "品德", "魅": "仪容", "艺": "才艺", "文": "文学"}
    abilities = {labels[key]: value for key, value in attrs_of(person, top=8)}
    if abilities:
        facts["本人资质"] = abilities
    impression = harem.selection_impression(deep, person)
    if impression.get("text"):
        facts["候见印象"] = impression["text"]
    visits = record.get("visits")
    if type(visits) is int and visits >= 0:
        facts["已办结相见次数"] = visits
    last = record.get("last_visit")
    if isinstance(last, (list, tuple)) and len(last) == 3 \
            and all(type(value) is int for value in last):
        year, month, phase = last
        if year >= 0 and month in range(12) and phase in range(len(timesys.PHASES)):
            now = deep.get("UserInfoManager") or {}
            current = [now.get(key) for key in ("year", "month", "time")]
            if not all(type(value) is int for value in current) or tuple(last) <= tuple(current):
                facts["上次办结相见"] = f"{year}年{month + 1}月{timesys.PHASES[phase]}"
    return facts


def _palace_topic(question):
    for topic, words in (
        ("court", ("国库", "军务", "朝局", "官职", "国政")),
        ("impression", ("进殿", "候见", "神色", "紧张", "拘谨", "方才在想", "刚才在想", "那时在想", "为何如此", "怎么这样", "为什么这样")),
        ("meeting", ("旧事", "记得", "相见", "上次", "曾经", "见过")),
        ("family", ("父", "母", "家", "出身")),
        ("identity", ("名字", "姓名", "称呼", "何人", "是谁", "叫什么")),
        ("age", ("年岁", "芳龄", "几岁", "年龄", "多大")),
        ("status", ("身份", "名籍", "去留", "册入", "留居", "册封")),
        ("talent", ("读", "才", "所长", "书", "擅", "爱好", "琴", "棋", "画", "诗", "舞", "曲")),
        ("wish", ("心愿", "志向", "入宫", "盼", "想做")),
        ("health", ("身体", "身子", "病", "安好")),
    ):
        if any(word in question for word in words):
            return topic
    return ""


def _palace_answer(person, deep, question, messages=None):
    facts = _palace_facts(person, deep)
    if not facts:
        return "此人现不在可召见的宫籍中，请重新传取名册。"
    me = "民女" if person["type"] == 10 else "臣妾"
    name = facts["姓名"]
    topic = _palace_topic(question)
    continuing = False
    if not topic and re.fullmatch(r"(?:那|那么)?(?:还有呢|具体呢|细说说|再说说|说详细些|具体说说)[？?。！!]*", question):
        prior = [message.get("content") or "" for message in messages or []
                 if message.get("role") == "user"]
        topic = next((found for text in reversed(prior[:-1])
                      if (found := _palace_topic(text))), "")
        continuing = bool(topic)
    if topic == "court":
        return f"{me}只知家中琐事，朝廷的账目还请陛下问掌事的臣工。"
    if topic == "impression":
        import harem
        impression = harem.selection_impression(deep, person)
        if impression.get("reply"):
            return impression["reply"]
        return f"{me}在此恭候垂问，陛下若问姓名家世，便据实回禀。"
    if topic == "meeting":
        if facts.get("上次办结相见"):
            return f"上回办结相见是在{facts['上次办结相见']}。此刻再见陛下，{me}自当细细回话。"
        return f"此前办结相见的日子尚无记载，{me}不敢把未记下的事说成旧日恩遇。"
    if topic in ("family", "identity"):
        lines = [f"{me}{name}，给陛下请安。" if not continuing else f"说起家中，{me}据实回禀。"]
        if facts.get("父亲"):
            lines.append(f"家父{facts['父亲']}。")
        if facts.get("母亲"):
            lines.append(f"家母{facts['母亲']}。")
        if facts.get("家世"):
            lines.append(f"{me}出身{facts['家世']}" + (f"，家境{facts['家境']}。" if facts.get("家境") else "。"))
        if topic == "family" and not any(facts.get(key) for key in ("父亲", "母亲", "家世")):
            lines.append("家世尚无详载，容后核实再禀。")
        return "".join(lines)
    if topic == "age":
        return f"{me}今年{facts['年岁']}岁。" if "年岁" in facts else f"{me}的年岁尚未载明，容后核实再禀。"
    if topic == "status":
        if person["type"] == 10:
            return f"{me}如今{facts['名籍']}，去留与册入均候陛下御笔裁定。"
        return f"{me}如今已列后宫宫籍，蒙召在此见驾。"
    abilities = facts.get("本人资质") or {}
    talents = [key for key in abilities if key in ("文学", "才艺", "武艺", "才智")]
    if topic == "talent":
        if not talents:
            return f"{me}的才学尚无详载，不敢凭空夸口。陛下可先试问姓名家世。"
        lead = "若说得细些" if continuing else "论所长"
        text = f"{lead}，{me}的资质以{'、'.join(talents[:3])}为先，愿在陛下面前一试。"
        if any(word in question for word in ("琴", "棋", "画", "诗", "舞", "曲", "书目", "读过", "看过")):
            text += "具体书目与技艺尚无详录，容据实核明后再答。"
        elif continuing or any(word in question for word in ("多少", "数值", "几分")):
            text += "册中所记为" + "、".join(f"{key}{abilities[key]}" for key in talents) + "。"
        return text
    if topic == "wish":
        practice = f"也愿在{talents[0]}上多下些功夫。" if talents else "盼能把眼前的事做好。"
        if person["type"] != 10:
            return f"{me}如今盼着能常与陛下说说话。" + practice
        if facts["名籍"] == "奉旨留居储秀阁":
            return f"蒙陛下准{me}留居储秀阁，心中稍安。" + practice
        return f"{me}心中盼着亲人平安。去留既候圣裁，眼前只想好好答陛下所问。" + practice
    ill = person.get("shengbing")
    if type(ill) in (int, float) and ill > 0:
        return f"{me}这几日抱恙，承蒙陛下惦念。"
    if topic == "health":
        return f"承蒙陛下垂问，{me}的宫籍未记病情，不敢另报病症。"
    temperament = facts.get("性情")
    if temperament in ("脆弱", "犹豫", "内向", "安静"):
        return f"{me}{name}见过陛下。容{me}定一定神，再细细回话。"
    if temperament in ("活泼", "外向", "乐观"):
        return f"{me}{name}给陛下请安。陛下若愿听，{me}便把姓名家世与心愿一一说来。"
    if temperament in ("果断", "强势", "独立", "坚毅"):
        return f"{me}{name}见过陛下。陛下所问，{me}愿坦然作答。"
    return f"{me}{name}给陛下请安。陛下想先问家世，还是才学？"


def _selection_order(question, deep):
    """仅识别点名、单项、完整的裁定口谕，其余交由角色请旨。"""
    import harem

    q = question.rstrip("。！!")
    rows = (deep.get("roleManagr") or {}).get("dataMap") or []
    palace = [row for row in rows if isinstance(row, dict)
              and row.get("type") in (2, 4, 10) and harem.in_palace(row)]
    matches = []
    for person in palace:
        name = person.get("name")
        if not isinstance(name, str) or name in ("她", "此人", "这位", "那位", "她们", "全部", "众人"):
            continue
        escaped = re.escape(name)
        patterns = {
            "retain": rf"留居{escaped}(?:于储秀阁)?|(?:将|把|让)?{escaped}留居(?:储秀阁)?",
            "admit": rf"册入{escaped}(?:入后宫)?|(?:将|把|让)?{escaped}册入后宫|册{escaped}入后宫",
            "dismiss": rf"退选{escaped}(?:出宫)?|(?:将|把|让)?{escaped}退选(?:出宫)?|遣{escaped}出宫",
        }
        for op, pattern in patterns.items():
            if re.fullmatch(rf"(?:请|传旨|拟请|拟)?(?:{pattern})", q):
                matches.append((person, op))
    if len(matches) != 1:
        return None
    person, op = matches[0]
    status = harem.candidate_status(deep, person)
    if not status or sum(isinstance(row, dict) and row.get("id") == person.get("id") for row in rows) != 1:
        return None
    name = person["name"]
    return {"action": "select_consort", "op": op, "target_role": person["id"],
            "target_name": name,
            "_candidate": {"name": name, "icon": person.get("icon"), "status": status},
            "rationale": f"奉陛下口谕，拟为{name}{harem.DECISIONS[op]}"}


def _named_person(deep, name):
    if name in ("他", "她", "此人", "这位", "那位", "他们", "全部", "众人"):
        return None
    roles = (deep.get("roleManagr") or {}).get("dataMap") or []
    people = [r for r in roles if isinstance(r, dict) and r.get("name") == name]
    return people[0] if len(people) == 1 and type(people[0].get("id")) is int else None


def _royal_rite_order(question, deep):
    """按当前礼单解析一项具名选择。婚配不按序号猜人，手动择师须报全名。"""
    import royal_story

    match = re.fullmatch(r"(?:请|传旨|拟请|拟)?为(.+?)(?:办理|拟办|办)(.+)", question)
    if not match:
        return None
    name, request = match.groups()
    child = _named_person(deep, name)
    if not child:
        return None
    for op in royal_story.due(deep, child):
        title = royal_story.TITLES[op]
        if not request.startswith(title):
            continue
        event = royal_story.describe(deep, child, op)
        option = request[len(title):].lstrip("，,、 ")
        for code, label in event["choices"].items():
            args = {}
            if code == "manual":
                teacher = re.fullmatch(r"(?:手动安排|延请)(.+?)(?:为师)?", option)
                person = teacher and _named_person(deep, teacher[1])
                if not person:
                    continue
                args.update(teacher=person["id"], teacher_name=person["name"])
            elif op in ("marry", "remarry"):
                # 姓名取本轮婚书，不接受只说「第一位」或只选仪程。
                parts = label.split(" · ")
                if len(parts) != 3:
                    continue
                verb, spouse, _age = parts
                wedding = re.fullmatch(r"(?:赐婚|" + re.escape(verb) + r")[ ·]*" + re.escape(spouse)
                                       + r"[，,、 ](礼部筹备|亲自操办)", option)
                if not wedding:
                    continue
                args["wedding"] = "court" if wedding[1] == "礼部筹备" else "personal"
            elif op == "title":
                grant = re.fullmatch(r"(?:册封为|封为|封号)([一-鿿]{1,4}?)王?", option)
                if not grant or option.endswith(("吗", "么", "呢", "如何", "可否", "好不好")):
                    continue
                args["title"] = grant[1]
            elif option not in (label, label.split(" · ")[0]) and not (op == "draw" and not option):
                continue
            return {"action": "royal_rite", "target_role": child["id"], "target_name": name,
                    "op": op, "choice": code, **args, "rationale": f"奉陛下口谕，{question}"}
    return None


def _zongren_order(question, deep):
    """完整单项口谕只接受原始名册中唯一的全名，资格交由动作层核验。"""
    question = question.strip().rstrip("。！!")
    guide = re.fullmatch(r"(?:请|传旨|拟请|拟)?宗人府议(?:事)?(择师|课程|立储|继位)", question)
    if guide:
        return {"action": "zongren", "op": guide[1]}
    if "办" in question:
        rite = _royal_rite_order(question, deep)
        if rite:
            return rite
    match = re.fullmatch(
        r"(?:请|传旨|拟请|拟)?(?:为(?P<child>.+?)延请(?P<teacher>.+?)为师)", question)
    if match is None:
        match = re.fullmatch(
            r"(?:请|传旨|拟请|拟)?延请(?P<teacher>.+?)教导(?P<child>.+?)", question)
    action = "zeshi"
    if match is None:
        match = re.fullmatch(r"(?:请|传旨|拟请|拟)?(?:立|册立)(?P<child>.+?)为太子", question)
        action = "lichu"
    if match is None:
        return None
    ids = {}
    for field, name in match.groupdict().items():
        person = _named_person(deep, name)
        if not person:
            return None
        ids[field] = person["id"]
    intent = {"action": action, "target_role": ids["child"], "target_name": match["child"],
              "rationale": f"奉陛下口谕，{question}"}
    if action == "zeshi":
        intent["teacher"] = ids["teacher"]
        intent["teacher_name"] = match["teacher"]
    return intent


def _mentioned_names(question, deep):
    roles = (deep.get("roleManagr") or {}).get("dataMap") or []
    names = {role["name"] for role in roles
             if isinstance(role, dict) and isinstance(role.get("name"), str)
             and role["name"] and role["name"] in question}
    # 「明远」不能误召「明」，但「明和明远」是两人，须保留两条记录。
    mentioned = set()
    for name in sorted(names, key=lambda item: (-len(item), item)):
        if name in question:
            mentioned.add(name)
            question = question.replace(name, "\0")
    return mentioned


def _military_brief(question, role, deep):
    """同一份月账口径，按现任职分说明不同风险。"""
    if not any(term in question for term in ("军费", "军饷", "兵饷", "军额", "兵额", "养兵", "军务近况")):
        return None
    import actions
    from . import tools

    profile = actions.permission_profile(role, deep)
    advice = {
        "chancellor": "臣请先核季度收支，再定增兵之数。若只看眼前库银，来季俸饷与赈济恐难两全。",
        "bingbu": "臣请先查各军缺额，优先补足前线。若从城中调兵过多，守城便有空虚之虞。",
    }.get(profile)
    if advice:
        result = tools.get_fact("军费", state_provider=lambda: deep)
        return result.get("军费", "军费账册未能核实。"), advice
    return None


def _zongren_clarification(question, deep):
    from . import tools
    import actions

    mentioned = _mentioned_names(question, deep)
    if not any(child.get("name") in mentioned for child in actions.zongren_children(deep)):
        return ""
    names = tools.royal_names_to_confirm(deep, mentioned)
    if names:
        return "、".join(names) + "有同名记录，请先到宗人府名册核对具体人选，再择本人办理。"
    return ""


def _zongren_answer(question, deep, state_provider):
    """史官从宗人府事实工具呈报，缺载与歧义均保留。"""
    from . import tools

    names = _mentioned_names(question, deep)
    teaching = any(word in question for word in ("师傅", "老师", "择师", "延师", "可聘", "授业"))
    royal = any(word in question for word in ("皇子", "皇女", "公主", "皇嗣", "皇孙", "宗人府", "宗室", "立储", "太子", "储君"))
    rites = any(word in question for word in ("礼单", "礼仪", "抓周", "入学", "加冠", "成人礼", "议婚",
                                               "婚配", "赐婚", "续弦", "封王", "封号", "书房争执"))
    if names:
        results = [tools.query_zongren(name=name, state_provider=state_provider) for name in sorted(names)]
        entries = [row for result in results for row in result.get("皇嗣", []) if row["姓名"] in names]
        if entries:
            lines = []
            seen = set()
            for row in entries:
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                age = "年龄未载" if row["年龄"] is None else f"{row['年龄']}岁"
                cultivation = "培养未载" if row["培养"] is None else f"培养{row['培养']}"
                lines.append(f"{row['姓名']}，{row['身份']}，{age}，{row['师傅']}，{cultivation}。"
                             f"择师所录为{row['择师']}，立储所录为{row['立储']}。")
                if rites:
                    events = row["礼单"]["events"]
                    lines.append("当前礼单有" + "、".join(
                        item["title"] + "（" + "、".join(item["choices"].values()) + "）"
                        for item in events) + "。" if events else "当前暂无待办礼仪。")
                    if events:
                        lines.append("请明示「为姓名办理礼名，所选一项」，手动安排须写明师傅全名，婚配须点明人选与仪程，封王须明示封号。")
            return "臣据宗人府名册呈报。" + "".join(lines)
    if rites:
        facts = tools.query_zongren(affair="礼仪", state_provider=state_provider)
        return ("宗人府礼单本页在册有" + "、".join(
            row["姓名"] + "（" + "、".join(item["title"] for item in row["礼单"]["events"]) + "）"
            for row in facts["皇嗣"]) + "。请点明全名查阅选项。" if facts["皇嗣"] else "宗人府当前暂无待办礼仪。")
    if not royal and not teaching:
        return ""
    affair = "立储" if any(word in question for word in ("立储", "太子", "储君")) else ""
    facts = tools.query_zongren(affair=affair, state_provider=state_provider)
    if teaching and not royal:
        teachers = facts["可聘师傅"]
        if not teachers:
            return "臣查过名册，眼下暂无可聘的赋闲朝臣。"
        descriptions = [f"{row['姓名']}（智力{row['智力'] if row['智力'] is not None else '未载'}、"
                        f"武力{row['武力'] if row['武力'] is not None else '未载'}、"
                        f"道德{row['道德'] if row['道德'] is not None else '未载'}）" for row in teachers]
        return f"臣查得可聘师傅共{facts['可聘师傅总数']}人，本页为" + "、".join(descriptions) + "。延请何人须候陛下御批。"
    entries = facts["皇嗣"]
    if affair:
        def candidate(row):
            training = "未载" if row["培养"] is None else str(row["培养"])
            return f"{row['姓名']}（{row['身份']}，培养{training}）"

        return (f"臣查得可立储人选共{facts['匹配皇嗣']}人，本页为"
                + "、".join(candidate(row) for row in entries) + "。册立须候陛下御批。" if entries
                else "臣查过宗室继承名册，当前没有可另立为太子的人选。")
    if not entries:
        return "臣查过宗人府名册，当前暂无在世子女与孙辈在册。"
    return (f"臣查得在册皇嗣共{facts['在册皇嗣']}人，本页为"
            + "、".join(f"{row['姓名']}（{row['身份']}，{row['师傅']}）" for row in entries)
            + "。陛下可点明姓名问年岁、师承与培养，或明示学生及师傅全名，呈延师拟案候御批。")


class RuleLLM(LLMClient):
    """离线降级客户端：**本地真数据 + 模板话术**。

    原则：宁少不错 —— 数字与人事一律查本地工具（数据本来就在本机），
    查不到就回"未得其详"，绝不编造。语气按自称适配，不出戏。

    与 MockLLM 的区别：Mock 只回固定串；Rule 会真查国库/名册/空缺并成文。
    """

    mode = "rule"

    def __init__(self, flavor: bool = True):
        self.flavor = flavor

    def _call(self, messages, temperature, max_tokens,
              tools=None, tool_choice=None) -> ChatResult:
        from . import tools as _tools
        sys_txt = " ".join(m.get("content") or "" for m in messages
                           if m.get("role") == "system")
        user_txt = ""
        for m in messages:
            if m.get("role") == "user":
                user_txt = m.get("content") or ""
        me = _self_name(sys_txt)
        陛 = "陛下"

        def say(text: str) -> ChatResult:
            return ChatResult(text=text, model="rule",
                              prompt_tokens=int(len(sys_txt + user_txt) / 2.2),
                              completion_tokens=int(len(text) / 2.2),
                              raw={"rule": True, "self": me})

        q = user_txt.strip()
        low = q.lower()
        context = local_audience.get()
        palace = bool(context and context[3] and context[1]
                      and context[3] == ("chuxiu" if context[1].get("type") == 10 else "harem")
                      and _palace_facts(context[1], context[2]))
        asking_name = context and context[3] and re.fullmatch(r"你(?:是谁|是何人|叫什么(?:名字)?)[？?。！!]*", q)

        # 1) 越界：按铁律回绝，不给方案、不解释
        if not asking_name and any(k in q or k in low for k in _OFFENSIVE):
            return say(f"{me}愚钝，不谙此道，{陛}恕罪。")

        if palace:
            return say(_palace_answer(context[1], context[2], q, messages))
        if context:
            from .person_brief import personal_answer, office_brief
            answer = personal_answer(q, context[1], context[2], context[3], me)
            if answer:
                return say(answer)
            answer = office_brief(q, context[0], context[2])
            if answer:
                return say(answer)
        provider = (lambda: context[2]) if context else None
        if context and any(word in q for word in ("留居", "册入", "入后宫", "退选", "出宫")):
            import actions
            import harem
            if "select_consort" not in actions.permissions_for(context[0], context[2]):
                return say(f"{me}无权呈选秀裁定，请掌印内侍据真实名册呈案，候陛下御批。")
            intent = _selection_order(q, context[2])
            if intent is None:
                return say(f"请陛下单独点明名册中的一位候选全名，并明示留居、册入后宫或退选出宫的一项裁定，{me}方能据名籍呈案。")
            result = _tools.build_action_tool(context[0], state_provider=provider).handler(intent=intent)
            if not result.get("可拟办"):
                return say(str(result["原因"]))
            return say(json.dumps({"reply": f"{me}拟为{intent['target_name']}{harem.DECISIONS[intent['op']]}，候陛下朱批。",
                                   "intents": [result["拟案"]]}, ensure_ascii=False))
        if context and q.rstrip("。！!") in ("传旨开选秀", "开选秀", "拟办选秀"):
            intent = {"action": "kejuxuanju", "op": "xuanxiu", "rationale": "开选秀，呈十人名册"}
            check = _tools.build_action_tool(context[0], state_provider=provider)
            result = check.handler(intent=intent)
            if not result.get("可拟办"):
                return say(str(result["原因"]))
            return say(json.dumps({"reply": f"{me}拟请传选秀诏，呈十人名册，候陛下朱批。", "intents": [result["拟案"]]}, ensure_ascii=False))
        if context and any(word in q for word in ("延请", "立储", "册立", "为太子", "办", "宗人府议")):
            intent = _zongren_order(q, context[2])
            if intent is not None:
                result = _tools.build_action_tool(context[0], state_provider=provider).handler(intent=intent)
                if not result.get("可拟办"):
                    return say(str(result["原因"]))
                proposed = result["拟案"]
                if proposed["action"] in ("royal_rite", "zongren"):
                    business = proposed["御批指引"]
                elif proposed["action"] == "zeshi":
                    business = f"延请{proposed['teacher_name']}教导{proposed['target_name']}"
                else:
                    business = f"立{proposed['target_name']}为太子"
                return say(json.dumps({"reply": f"{me}拟请{business}，候陛下朱批。",
                                       "intents": [proposed]}, ensure_ascii=False))
        if context and context[0] == "shiguan":
            royal_answer = _zongren_answer(q, context[2], provider)
            if royal_answer:
                return say(royal_answer)
        if context:
            brief = _military_brief(q, context[0], context[2])
            if brief:
                return say("".join(brief))
        # 2) 数字：本地工具取真值（降级也要报准）
        for keys, field in _FIELDS_HINT:
            if any(k in q for k in keys):
                r = _tools.get_fact(field, state_provider=provider)
                v = r.get(field) or next(iter(r.values()), "")
                if "错误" in r:
                    return say(f"{me}未得其详，不敢妄奏。")
                return say(f"启奏{陛}，{field}为 {v}，{me}据实奏报。")

        # 3) 人事：问句里出现名册中的人名 → 查其官职
        names = _roster_names() if not context else [str(row["name"]) for row in
                (context[2].get("roleManagr") or {}).get("dataMap") or []
                if isinstance(row, dict) and row.get("name")]
        for name in sorted(names, key=len, reverse=True):
            if name and name in q:
                r = _tools.query_roster(name, state_provider=provider)
                matches = [row for row in r.get("匹配", []) if row[1] == name]
                if len(matches) > 1:
                    return say(f"名册中有同名的「{name}」，请陛下先核对本人。")
                if not matches:
                    return say(f"{me}查过名册，并无「{name}」此人。")
                _id, nm, office, zhong, yexin = matches[0]
                duty = f"现领{office}" if office else "现无在册官职"
                return say(f"回{陛}，{nm}{duty}。其忠实为{zhong}，"
                           f"野心{_cn(yexin)}，{me}不敢妄断其心，唯{陛}圣裁。")

        # 4) 空缺
        if any(k in q for k in ("空缺", "何职无人", "缺员", "补缺")):
            r = _tools.list_offices(top=5, state_provider=provider)
            items = r.get("空缺") or r.get("名册") or []
            if not items:
                return say(f"回{陛}，眼下诸职尚无缺员。")
            txt = "、".join(str(x) for x in items[:5])
            return say(f"启奏{陛}，现下空缺有：{txt}。{me}愿为{陛}留意人选。")

        # 5) 寒暄/其它：场面话（简单，不逞能）
        if self.flavor:
            return say(f"{me}在。{陛}若问朝局实数、名册人选，{me}这便去查；"
                       f"余事{me}不敢妄言。")
        return say(f"{me}谨奏：{q[:20]}——容{me}后奏。")


def _cn(v) -> str:
    """数值 → 中文档位描述（无值不猜）。"""
    try:
        n = int(v)
    except Exception:
        return "未知"
    if n >= 75:
        return "甚高"
    if n >= 45:
        return "中等"
    return "不高"


# ============================================================
# 实现 5：FallbackLLM —— 主备自动切换
# ============================================================

class FallbackLLM(LLMClient):
    """主客户端失败/超额 → 自动切备用（默认 RuleLLM），冷却后重试主。

    为什么在客户端做降级：云端可不可用、配额还剩多少，玩家无从预判，
    但**游戏必须还能玩**（Steam 玩家断网是常态）。降级不是报错，是常态路径。
    """

    def __init__(self, primary: LLMClient, backup: LLMClient | None = None,
                 cooldown: float = 300.0, on_switch=None):
        self.primary = primary
        self.backup = backup if backup is not None else RuleLLM()
        self.cooldown = cooldown
        self.degraded_until = 0.0
        self.last_reason = ""
        self._on_switch = on_switch
        # 降级计数：给 /api/health 与日志用。实测教训——上游返回 503、
        # FallbackLLM 静默切到 RuleLLM，chat 只回一句模板话，
        # `done.meta.mode` 悄悄变成 "rule"，从外部**看不出真模型没跑**。
        # 采信"真模型实测"之前必须先看这个计数有没有涨。
        self.fallback_count = 0

    @property
    def mode(self) -> str:
        return getattr(self.backup, "mode", "backup") if self.degraded else \
            getattr(self.primary, "mode", "primary")

    @property
    def degraded(self) -> bool:
        return time.time() < self.degraded_until

    def _degrade(self, reason: str):
        first = not self.degraded
        self.degraded_until = time.time() + self.cooldown
        self.last_reason = reason
        self.fallback_count += 1
        # 降级必须留痕：否则"真模型跑没跑"只能靠猜。
        # 只在该次降级的第一跳打一条，避免每次请求刷屏。
        if first:
            try:
                import logging
                logging.getLogger("yzg2.llm").warning(
                    "LLM 降级到备用（%s），冷却 %.0fs：%s",
                    getattr(self.backup, "mode", "backup"), self.cooldown, reason)
            except Exception:
                pass
        if first and self._on_switch:
            try:
                self._on_switch(reason)
            except Exception:
                pass

    def _run(self, fn):
        """先试主；失败/超额即降级并记冷却。fn(client) -> ChatResult"""
        if not self.degraded:
            try:
                return fn(self.primary)
            except GenerationCancelled:
                raise
            except QuotaExceeded as e:
                self._degrade(f"quota:{e}")
            except LLMError as e:
                self._degrade(f"{type(e).__name__}:{e}")
            except Exception as e:
                self._degrade(f"{type(e).__name__}:{e}")
        return fn(self.backup)

    def _call(self, messages, temperature, max_tokens, tools=None,
              tool_choice=None) -> ChatResult:
        return self._run(lambda c: c.chat(messages, temperature, max_tokens,
                                          tools, tool_choice))

    def stream(self, messages, temperature=0.7, max_tokens=None, tools=None,
               tool_choice=None, on_delta=None, on_reset=None) -> ChatResult:
        streamed = False

        def emit(text):
            nonlocal streamed
            streamed = True
            on_delta(text)

        def stream_from(client):
            if streamed and on_reset is not None:
                on_reset()
            return client.stream(messages, temperature, max_tokens, tools, tool_choice,
                                 emit if on_delta is not None else None)

        return self._run(stream_from)

    def status(self) -> dict:
        return {"mode": self.mode, "degraded": self.degraded,
                "reason": self.last_reason,
                "fallback_count": self.fallback_count,
                "until": self.degraded_until}


# ============================================================
# 工厂：按环境变量选客户端（含自动降级）
# ============================================================

def make_llm(mode: str | None = None) -> LLMClient:
    """按环境变量挑客户端。

    YZG2_LLM_MODE: auto(默认) | mock | rule | gateway | direct
      auto → 配了 YZG2_GW_URL 走 Gateway；否则配了 YZG2_LLM_BASE_URL 走直连；
             都没有则 RuleLLM（离线可玩）
    非 mock/rule 时自动包一层 FallbackLLM（RuleLLM 兜底）。
    """
    import os
    mode = (mode or os.environ.get("YZG2_LLM_MODE") or "auto").lower()

    if mode == "mock":
        return MockLLM()
    if mode == "rule":
        return RuleLLM()

    primary = None
    if mode == "gateway":
        primary = _gateway_from_env()
    elif mode == "direct":
        primary = OpenAICompat(
            os.environ.get("YZG2_LLM_BASE_URL", ""),
            os.environ.get("YZG2_LLM_API_KEY", ""),
            os.environ.get("YZG2_LLM_MODEL", ""))
    else:  # auto
        if os.environ.get("YZG2_GW_URL"):
            primary = _gateway_from_env()
        elif os.environ.get("YZG2_LLM_BASE_URL") and os.environ.get("YZG2_LLM_MODEL"):
            primary = OpenAICompat(
                os.environ["YZG2_LLM_BASE_URL"],
                os.environ.get("YZG2_LLM_API_KEY", ""),
                os.environ["YZG2_LLM_MODEL"])

    if primary is None:
        return RuleLLM()
    if str(os.environ.get("YZG2_LLM_FALLBACK", "1")) in ("0", "false", "False"):
        return primary
    return FallbackLLM(primary, RuleLLM())


def _gateway_from_env() -> GatewayLLM:
    import os
    return GatewayLLM(
        os.environ.get("YZG2_GW_URL", ""),
        ticket=os.environ.get("YZG2_STEAM_TICKET", ""),
        steam_id=os.environ.get("YZG2_STEAM_ID", ""),
        dev_key=os.environ.get("YZG2_GW_DEV_KEY", ""),
        model=os.environ.get("YZG2_LLM_MODEL", "gateway"))


# ============================================================
# 工厂：按环境变量创建
# ============================================================

def from_env(prefix: str = "YZG2_LLM") -> LLMClient:
    """从环境变量创建客户端。

    需要：{prefix}_BASE_URL / {prefix}_API_KEY / {prefix}_MODEL
    若未配置，抛错并提示。
    """
    import os
    base = os.environ.get(f"{prefix}_BASE_URL", "")
    key = os.environ.get(f"{prefix}_API_KEY", "")
    model = os.environ.get(f"{prefix}_MODEL", "")
    if not (base and model):
        raise LLMError(
            f"缺环境变量：{prefix}_BASE_URL / {prefix}_MODEL"
            f"（当前 base={base!r} model={model!r}）"
        )
    return OpenAICompat(base, key, model)


if __name__ == "__main__":
    # 自检：mock 跑通
    r: list = []
    llm = MockLLM(recorder=r)
    res = llm.chat([
        {"role": "system", "content": "你扮演朝堂中的「丞相」。"},
        {"role": "user", "content": "丞相，国库几何？"},
    ])
    print("输出:", res.text)
    print("token:", res.total_tokens)
    print("记录条数:", len(r))
    assert res.text and res.total_tokens > 0 and len(r) == 1
    print("\nllm.py 自检通过 [OK]")
