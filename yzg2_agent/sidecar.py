# -*- coding: utf-8 -*-
"""sidecar.py —— 桌面壳（Electron）用的本地核心进程入口（Steam 发行形态）

职责
----
1. 绑 **127.0.0.1 随机端口**（不占固定端口，避免与其他程序冲突）
2. 生成**一次性 token**，握手行写 stdout 供 Electron 主进程读取
3. 之后每个 /api/* 请求校验 `X-YZG2-Token` 头（防本机其他程序串门）
4. 父进程（壳）关闭 → stdin EOF → 本进程自动退出，不留孤儿进程

握手协议（stdout 首行，一行 JSON）
--------------------------------
    {"event":"ready","port":54321,"token":"...","pid":1234,"mock":false}

打包
----
    pyinstaller --onefile --name chaotang-sidecar sidecar.spec
    （见 build_sidecar.ps1）
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
from http.server import ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

os.environ.setdefault("PYTHONIOENCODING", "utf-8")


def main() -> int:
    write_root = os.environ.get("YZG2_WRITE_ROOT")
    if write_root:
        for name in ("schema_capture", "snapshots", "pending_queue"):
            os.makedirs(os.path.join(write_root, name), exist_ok=True)

    # 发行版只含只读初始模板；首次启动复制到玩家自己的存档目录。
    import save_store
    os.makedirs(save_store.save_dir(), exist_ok=True)
    if not save_store.list_slots():
        import shutil
        template = os.path.join(os.environ.get("YZG2_ROOT") or _HERE,
                                "starter", "game_100.json")
        if os.path.isfile(template):
            shutil.copy2(template, save_store.doc_path())
            save_store.set_active(save_store.DEFAULT_SLOT)

    from yzg2_agent.api import ApiHandler

    token = os.environ.get("YZG2_API_TOKEN") or secrets.token_urlsafe(24)
    os.environ["YZG2_API_TOKEN"] = token

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    port = srv.server_address[1]

    hello = {
        "event": "ready",
        "port": port,
        "token": token,
        "pid": os.getpid(),
        "mock": os.environ.get("YZG2_API_MOCK") in ("1", "true", "True"),
        "root": os.environ.get("YZG2_ROOT") or "",
    }
    sys.stdout.write(json.dumps(hello, ensure_ascii=False) + "\n")
    sys.stdout.flush()

    # 父进程（壳）死亡即退出——轮询父进程存活，而不是盯 stdin EOF：
    # 无 stdin 管道启动时 readline 会立即返回 ''，会误判成"父进程已关"而自杀。
    def _parent_alive() -> bool:
        ppid = os.getppid()
        if os.name == "nt":
            try:
                import ctypes
                # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                h = ctypes.windll.kernel32.OpenProcess(0x1000, False, ppid)
                if h:
                    ctypes.windll.kernel32.CloseHandle(h)
                    return True
                return False
            except Exception:
                return True     # 查询失败按"活着"处理，避免误杀
        try:
            os.kill(ppid, 0)
            return True
        except OSError:
            return False

    def _watch_parent() -> None:
        import time
        while True:
            time.sleep(2)
            if not _parent_alive():
                os._exit(0)

    threading.Thread(target=_watch_parent, daemon=True).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
