# -*- coding: utf-8 -*-
"""gateway.py —— LLM 中转服务（M2.5 最低可用版，Steam 发行必需）

为什么必须有它
--------------
客户端**绝不能内嵌 API key**（Electron 包里的字符串都能被解出来 → 被白嫖到爆）。
所以：玩家 → 本服务（鉴权 + 配额 + 转发）→ LLM。key 只存在于服务端。

最低可用版的四件事（按成本红线排）
--------------------------------
1. **鉴权**：Steam Auth Session Ticket → 调 ISteamUserAuth/AuthenticateUserTicket 校验
   （绝不信任客户端上报的 SteamID）；未配 AppID/WebAPI key 时退 dev 旁路
2. **配额**：按 SteamID 的日配额（轮数 + token 双闸），超限返回 429 + `quota_exceeded`
   —— 客户端据此自动切 RuleLLM 离线降级
3. **转发**：把请求代理到上游 LLM（非流式 + SSE 流式直通），支持 tools
4. **计量**：逐日逐 SteamID 记 token/轮数，`/admin/stats` 可看成本

最低配额的默认值（可升级处）
--------------------------
    YZG2_GW_DAILY_ROUNDS=30    每日对话轮数
    YZG2_GW_DAILY_TOKENS=60000 每日 token 上限
后期升级方向（缝已留好）：
    · 鉴权：加票据缓存（一次校验可复用一段时间）、按 IP 限流、VAC/发行商封禁策略细化
    · 配额：账本换 Redis/DB（Ledger 接口不变）、分档会员（免费/付费日额度）
    · 计量：接成本看板与告警；按模型分价
    · 部署：前面挂反代做 TLS 与连接池

运行
----
    set YZG2_GW_UPSTREAM=https://api.example.com/v1
    set YZG2_GW_UPSTREAM_KEY=sk-xxx
    set STEAM_APPID=1234560            # 不设则 dev 旁路（仅本机测试用）
    set STEAM_WEB_API_KEY=xxx          # 不设则 dev 旁路
    py -X utf8 gateway.py --port 8650
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ------------------------------------------------------------
# 配置
# ------------------------------------------------------------

UPSTREAM = os.environ.get("YZG2_GW_UPSTREAM", "").rstrip("/")
UPSTREAM_KEY = os.environ.get("YZG2_GW_UPSTREAM_KEY", "")
STEAM_APPID = os.environ.get("STEAM_APPID", "")
STEAM_WEB_KEY = os.environ.get("STEAM_WEB_API_KEY", "")
DEV_KEY = os.environ.get("YZG2_GW_DEV_KEY", "")          # dev 旁路共享密钥（空则不启用）

DAILY_ROUNDS = int(os.environ.get("YZG2_GW_DAILY_ROUNDS", "30"))
DAILY_TOKENS = int(os.environ.get("YZG2_GW_DAILY_TOKENS", "60000"))

LEDGER_DIR = os.environ.get("YZG2_GW_LEDGER") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "gw_ledger")
ADMIN_TOKEN = os.environ.get("YZG2_GW_ADMIN_TOKEN", "")

STEAM_VERIFY_URL = ("https://api.steampowered.com/ISteamUserAuth/"
                    "AuthenticateUserTicket/v1/")


def dev_mode() -> bool:
    """没配 AppID/WebAPI key → 只能 dev 旁路（且必须显式给 DEV_KEY）。"""
    return not (STEAM_APPID and STEAM_WEB_KEY)


# ------------------------------------------------------------
# 鉴权
# ------------------------------------------------------------

_ticket_cache: dict = {}
_ticket_lock = threading.Lock()
TICKET_TTL = float(os.environ.get("YZG2_GW_TICKET_TTL", "300"))   # 升级点：票据缓存


def verify_steam_ticket(ticket: str) -> tuple:
    """→ (ok, steamid_or_reason)。真实校验走 Steam Web API。"""
    if not ticket:
        return False, "missing_ticket"
    now = time.time()
    with _ticket_lock:
        hit = _ticket_cache.get(ticket)
        if hit and now - hit[1] < TICKET_TTL:
            return True, hit[0]
    qs = urllib.parse.urlencode({"key": STEAM_WEB_KEY, "appid": STEAM_APPID,
                                 "ticket": ticket})
    try:
        with urllib.request.urlopen(STEAM_VERIFY_URL + "?" + qs, timeout=10) as r:
            j = json.loads(r.read().decode("utf-8", "ignore"))
    except Exception as e:
        return False, f"steam_api_error:{type(e).__name__}"
    params = ((j.get("response") or {}).get("params") or {})
    if params.get("result") != "OK":
        return False, f"ticket_rejected:{params.get('result')}"
    if params.get("vacbanned") or params.get("publisherbanned"):
        return False, "banned"
    sid = str(params.get("steamid") or "")
    if not sid:
        return False, "no_steamid"
    with _ticket_lock:
        _ticket_cache[ticket] = (sid, now)
    return True, sid


def authenticate(headers) -> tuple:
    """→ (ok, steamid_or_reason)。dev 旁路只在没配 Steam 凭据时可用。"""
    if dev_mode():
        dev = headers.get("X-Dev-Key") or ""
        sid = headers.get("X-Steam-Id") or ""
        if DEV_KEY and dev == DEV_KEY and sid.isdigit():
            return True, sid
        return False, "dev_bypass_not_authorized"
    return verify_steam_ticket(headers.get("X-Steam-Ticket") or "")


# ------------------------------------------------------------
# 配额账本（最低版：逐日 JSON 文件；升级点：换 Redis/DB，接口不变）
# ------------------------------------------------------------

class Ledger:
    def __init__(self, path: str = LEDGER_DIR):
        self.path = path
        os.makedirs(path, exist_ok=True)
        self._lock = threading.Lock()

    @staticmethod
    def today() -> str:
        return time.strftime("%Y-%m-%d")

    def _file(self, day: str) -> str:
        return os.path.join(self.path, f"{day}.json")

    def _load(self, day: str) -> dict:
        try:
            with open(self._file(day), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def used(self, steamid: str, day: str | None = None) -> dict:
        day = day or self.today()
        with self._lock:
            row = self._load(day).get(str(steamid)) or {}
        return {"rounds": int(row.get("rounds") or 0),
                "tokens": int(row.get("tokens") or 0)}

    def add(self, steamid: str, rounds: int = 0, tokens: int = 0,
            day: str | None = None) -> dict:
        day = day or self.today()
        with self._lock:
            data = self._load(day)
            row = data.setdefault(str(steamid), {"rounds": 0, "tokens": 0})
            row["rounds"] = int(row.get("rounds") or 0) + int(rounds or 0)
            row["tokens"] = int(row.get("tokens") or 0) + int(tokens or 0)
            tmp = self._file(day) + f".tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self._file(day))
        return {"rounds": row["rounds"], "tokens": row["tokens"]}

    def over_quota(self, steamid: str) -> dict:
        u = self.used(steamid)
        reasons = []
        if DAILY_ROUNDS >= 0 and u["rounds"] >= DAILY_ROUNDS:
            reasons.append("rounds")
        if DAILY_TOKENS >= 0 and u["tokens"] >= DAILY_TOKENS:
            reasons.append("tokens")
        return {"over": bool(reasons), "reasons": reasons, "used": u,
                "limit": {"rounds": DAILY_ROUNDS, "tokens": DAILY_TOKENS}}

    def stats(self, day: str | None = None) -> dict:
        day = day or self.today()
        with self._lock:
            data = self._load(day)
        tot_r = sum(int(v.get("rounds") or 0) for v in data.values())
        tot_t = sum(int(v.get("tokens") or 0) for v in data.values())
        return {"day": day, "players": len(data), "rounds": tot_r,
                "tokens": tot_t, "limit": {"rounds": DAILY_ROUNDS,
                                           "tokens": DAILY_TOKENS}}


LEDGER = Ledger()


# ------------------------------------------------------------
# 转发
# ------------------------------------------------------------

def _upstream_headers() -> dict:
    h = {"Content-Type": "application/json"}
    if UPSTREAM_KEY:
        h["Authorization"] = "Bearer " + UPSTREAM_KEY
    return h


def _estimate_tokens(text: str) -> int:
    """上游没给 usage 时的保守估算（中文约 1.7 字/token 的经验口径）。"""
    return max(1, int(len(text or "") / 1.7))


def _count_prompt_tokens(messages: list) -> int:
    n = 0
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, str):
            n += _estimate_tokens(c)
    return n


def forward_nonstream(body: dict) -> tuple:
    """→ (status, payload_dict)"""
    req = urllib.request.Request(UPSTREAM + "/chat/completions",
                                 data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers=_upstream_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        return e.code, {"error": {"message": f"upstream HTTP {e.code}", "detail": detail}}
    except Exception as e:
        return 502, {"error": {"message": f"upstream {type(e).__name__}: {e}"}}


def extract_usage(payload: dict, messages: list) -> dict:
    u = payload.get("usage") or {}
    pt = int(u.get("prompt_tokens") or 0) or _count_prompt_tokens(messages)
    ct = int(u.get("completion_tokens") or 0)
    if not ct:
        try:
            ct = _estimate_tokens(payload["choices"][0]["message"]["content"] or "")
        except Exception:
            ct = 0
    return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}


# ------------------------------------------------------------
# HTTP 层
# ------------------------------------------------------------

class GwHandler(BaseHTTPRequestHandler):
    server_version = "chaotang-gateway/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[gw] %s\n" % (fmt % args,))

    def _json(self, obj, code=200, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code: int, ecode: str, message: str):
        self._json({"error": {"code": ecode, "message": message}}, code)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    # ---- GET ----

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(url.query)
        if url.path == "/health":
            self._json({"ok": True, "dev_mode": dev_mode(),
                        "upstream": bool(UPSTREAM),
                        "limit": {"rounds": DAILY_ROUNDS, "tokens": DAILY_TOKENS}})
        elif url.path == "/v1/quota":
            ok, who = authenticate(self.headers)
            if not ok:
                self._err(401, "unauthorized", who)
                return
            st = LEDGER.over_quota(who)
            self._json({"steamid": who, **st, "day": LEDGER.today()})
        elif url.path == "/admin/stats":
            if ADMIN_TOKEN and qs.get("token", [""])[0] != ADMIN_TOKEN:
                self._err(403, "forbidden", "admin token required")
                return
            self._json(LEDGER.stats(qs.get("day", [None])[0]))
        else:
            self._err(404, "not_found", url.path)

    # ---- POST ----

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        if url.path not in ("/v1/chat", "/v1/chat/completions"):
            self._err(404, "not_found", url.path)
            return

        ok, who = authenticate(self.headers)
        if not ok:
            self._err(401, "unauthorized", who)
            return

        q = LEDGER.over_quota(who)
        if q["over"]:
            # 客户端据此自动切 RuleLLM 离线降级
            self._json({"error": {"code": "quota_exceeded",
                                  "message": "今日云端额已用尽，已切换本地奏对",
                                  "reasons": q["reasons"], "used": q["used"],
                                  "limit": q["limit"]}, "quota": q}, 429)
            return

        body = self._body()
        body["model"] = body.get("model") or os.environ.get("YZG2_GW_MODEL", "")
        messages = body.get("messages") or []

        if not UPSTREAM:
            self._err(503, "upstream_not_configured", "YZG2_GW_UPSTREAM 未配置")
            return

        if body.get("stream"):
            self._stream(who, body, messages)
            return

        status, payload = forward_nonstream(body)
        if status == 200:
            u = extract_usage(payload, messages)
            LEDGER.add(who, rounds=1, tokens=u["total_tokens"])
            payload.setdefault("usage", {})  # 回填真实计量
            payload["usage"] = {"prompt_tokens": u["prompt_tokens"],
                                "completion_tokens": u["completion_tokens"],
                                "total_tokens": u["total_tokens"]}
        self._json(payload, status)

    def _stream(self, who: str, body: dict, messages: list):
        """SSE 直通：边收上游边转发，同时累计输出字数用于计量。"""
        req = urllib.request.Request(
            UPSTREAM + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={**_upstream_headers(), "Accept": "text/event-stream"},
            method="POST")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        out_chars = 0
        usage = {}
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                for raw in r:
                    line = raw.decode("utf-8", "ignore")
                    if line.startswith("data:") and "[DONE]" not in line:
                        try:
                            j = json.loads(line[5:].strip())
                            if j.get("usage"):
                                usage = j["usage"]
                            for ch in j.get("choices") or []:
                                piece = (ch.get("delta") or {}).get("content")
                                if isinstance(piece, str):
                                    out_chars += len(piece)
                        except Exception:
                            pass
                    self.wfile.write(raw)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self.wfile.write(f"data: {json.dumps({'error': str(e)})}\n\n".encode())
            except Exception:
                pass
        finally:
            pt = int(usage.get("prompt_tokens") or 0) or _count_prompt_tokens(messages)
            ct = int(usage.get("completion_tokens") or 0) or int(out_chars / 1.7)
            LEDGER.add(who, rounds=1, tokens=pt + ct)
            self.close_connection = True


def serve(port: int = 8650, host: str = "0.0.0.0"):
    if dev_mode():
        print("[gw] ⚠ 未配 STEAM_APPID/STEAM_WEB_API_KEY → dev 旁路模式"
              "（仅本机测试；发行前必须配齐）")
    if not UPSTREAM:
        print("[gw] ⚠ YZG2_GW_UPSTREAM 未配置 → 转发不可用")
    print(f"[gw] 配额：每日 {DAILY_ROUNDS} 轮 / {DAILY_TOKENS} token"
          f"（YZG2_GW_DAILY_* 可改）  账本：{LEDGER.path}")
    srv = ThreadingHTTPServer((host, port), GwHandler)
    print(f"[gw] listening http://{host}:{srv.server_address[1]}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="朝堂 LLM 中转服务（M2.5）")
    ap.add_argument("--port", type=int, default=8650)
    ap.add_argument("--host", default="0.0.0.0")
    a = ap.parse_args()
    serve(a.port, a.host)
