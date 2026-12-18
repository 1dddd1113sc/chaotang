# -*- coding: utf-8 -*-
"""本机模型设置：持久化、OpenAI 兼容模型发现与运行时应用。

密钥只写入本机配置文件；读取接口只返回掩码。日志和异常不回显密钥。
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

_LOCK = threading.RLock()
_ALLOWED_MODES = {"auto", "direct", "gateway", "rule", "mock"}
_ENV_KEYS = {
    "mode": "YZG2_LLM_MODE",
    "base_url": "YZG2_LLM_BASE_URL",
    "api_key": "YZG2_LLM_API_KEY",
    "model": "YZG2_LLM_MODEL",
}


def config_path() -> str:
    root = os.environ.get("YZG2_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.environ.get("YZG2_LLM_CONFIG") or os.path.join(root, "var", "llm_config.json")


def _clean_base(value) -> str:
    base = str(value or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base


def load_saved() -> dict:
    path = config_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    mode = str(raw.get("mode") or "auto").lower()
    if mode not in _ALLOWED_MODES:
        mode = "auto"
    return {"mode": mode, "base_url": _clean_base(raw.get("base_url")),
            "api_key": str(raw.get("api_key") or ""), "model": str(raw.get("model") or "").strip()}


def effective() -> dict:
    saved = load_saved()
    if saved:
        return saved
    mode = str(os.environ.get("YZG2_LLM_MODE") or "auto").lower()
    return {"mode": mode if mode in _ALLOWED_MODES else "auto",
            "base_url": _clean_base(os.environ.get("YZG2_LLM_BASE_URL")),
            "api_key": os.environ.get("YZG2_LLM_API_KEY", ""),
            "model": os.environ.get("YZG2_LLM_MODEL", "").strip()}


def apply(config: dict) -> None:
    for name, env_name in _ENV_KEYS.items():
        os.environ[env_name] = str(config.get(name) or "")


def load_and_apply() -> dict:
    saved = load_saved()
    if saved:
        apply(saved)
    return effective()


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••••••"
    return key[:4] + "••••••••" + key[-4:]


def public() -> dict:
    cfg = effective()
    return {"mode": cfg["mode"], "base_url": cfg["base_url"], "model": cfg["model"],
            "api_key_mask": _mask(cfg["api_key"]), "has_api_key": bool(cfg["api_key"]),
            "saved": bool(load_saved()), "config_path": config_path()}


def save(body: dict) -> dict:
    if not isinstance(body, dict):
        raise ValueError("设置格式不正确")
    old = effective()
    mode = str(body.get("mode") or old["mode"] or "auto").lower()
    if mode not in _ALLOWED_MODES:
        raise ValueError("不支持的模型通道")
    base_url = _clean_base(body.get("base_url", old["base_url"]))
    model = str(body.get("model", old["model"]) or "").strip()
    if body.get("clear_key"):
        api_key = ""
    elif "api_key" in body and str(body.get("api_key") or "").strip():
        api_key = str(body["api_key"]).strip()
    else:
        api_key = old["api_key"]
    if mode == "direct" and (not base_url or not model):
        raise ValueError("请填写 API 地址并选择或输入模型")
    if mode == "auto" and bool(base_url) != bool(model):
        raise ValueError("自动直连需要同时填写 API 地址和模型")
    parsed = urllib.parse.urlparse(base_url)
    if base_url and parsed.scheme not in ("http", "https"):
        raise ValueError("API 地址须以 http:// 或 https:// 开头")
    cfg = {"mode": mode, "base_url": base_url, "api_key": api_key, "model": model}
    path = config_path()
    with _LOCK:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        apply(cfg)
    return public()


def _models_url(base_url: str) -> str:
    base = _clean_base(base_url)
    if not base:
        raise ValueError("请先填写 API 地址")
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("API 地址须以 http:// 或 https:// 开头")
    return base + "/models"


def fetch_models(body: dict | None = None, timeout: int = 25) -> dict:
    """读取兼容端点；body 未给密钥时沿用当前保存/环境中的密钥。"""
    body = body if isinstance(body, dict) else {}
    current = effective()
    base_url = _clean_base(body.get("base_url", current["base_url"]))
    key = str(body.get("api_key") or "").strip() or current["api_key"]
    url = _models_url(base_url)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        # 与 llm.py 共用同一套可选 SSL 配置，默认严格校验。
        from yzg2_agent.llm import _ssl_context
        with urllib.request.urlopen(request, timeout=timeout, context=_ssl_context()) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw = exc.read().decode("utf-8", "ignore")
            parsed = json.loads(raw)
            detail = (parsed.get("error") or {}).get("message") or parsed.get("message") or raw
        except Exception:
            pass
        raise RuntimeError(f"获取模型失败（HTTP {exc.code}）" + (f"：{str(detail)[:240]}" if detail else "")) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"连接 API 失败：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError("获取模型超时，请检查地址和网络") from exc
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("模型接口返回的不是有效 JSON，请检查 API 地址") from exc
    except Exception as exc:
        raise RuntimeError(f"获取模型失败：{exc}") from exc

    raw_models = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(raw_models, list):
        raise RuntimeError("模型接口缺少 data 列表，请确认使用 OpenAI 兼容 API")
    seen, models = set(), []
    for item in raw_models:
        value = item.get("id") if isinstance(item, dict) else item
        model_id = str(value or "").strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            models.append({"id": model_id, "owned_by": str(item.get("owned_by") or "") if isinstance(item, dict) else ""})
    models.sort(key=lambda item: item["id"].lower())
    if not models:
        raise RuntimeError("API 已连接，但模型列表为空")
    selected = str(body.get("model") or current["model"] or "").strip()
    if selected not in seen:
        selected = models[0]["id"]
    return {"ok": True, "base_url": base_url, "models": models, "count": len(models), "selected": selected}
