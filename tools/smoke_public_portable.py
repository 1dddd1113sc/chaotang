# -*- coding: utf-8 -*-
"""Extract a portable ZIP to a temporary directory and smoke-test it in isolation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def clean_env(base: Path) -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(("YZG2_", "OPENAI_", "MOONSHOT_", "ELECTRON_")):
            env.pop(key)
    env.update(
        APPDATA=str(base / "roaming"),
        LOCALAPPDATA=str(base / "local"),
        TEMP=str(base / "temp"),
        TMP=str(base / "temp"),
    )
    return env


def probe_sidecar(unpacked: Path, home: Path) -> dict:
    exe = unpacked / "Chaotang" / "resources" / "sidecar" / "chaotang-sidecar.exe"
    env = clean_env(home)
    write = home / "backend-runtime"
    env.update(
        YZG2_ROOT=str(unpacked / "Chaotang" / "resources" / "game"),
        YZG2_WRITE_ROOT=str(write),
        YZG2_SAVE_DIR=str(home / "backend-saves"),
        YZG2_MEM_DIR=str(write / "memory"),
        YZG2_LLM_CONFIG=str(home / "backend-model-settings.json"),
        YZG2_JOURNAL=str(write / "world_journal.jsonl"),
        YZG2_GW_LEDGER=str(write / "gateway-ledger"),
        YZG2_API_DELTA_MS="0",
        PYTHONIOENCODING="utf-8",
    )
    proc = subprocess.Popen(
        [str(exe)], cwd=str((exe.parent / ".." / "game").resolve()), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    result = {"status": "failed"}
    try:
        hello = json.loads(proc.stdout.readline())
        base = f"http://127.0.0.1:{hello['port']}"
        def get(path):
            request = urllib.request.Request(
                base + path, headers={"X-YZG2-Token": hello["token"]}
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.load(response)
        _, health = get("/api/health")
        _, court = get("/api/court")
        _, slots = get("/api/save/slots")
        _, summary = get("/api/state/summary")
        result.update(
            status="passed",
            ready=hello.get("event") == "ready",
            mock=bool(hello.get("mock")),
            health_ok=health.get("ok") is True,
            court_count=len(court.get("court") or []),
            active_slot=slots.get("active"),
            summary_ok=summary.get("ok") is True,
            starter_copied=(home / "backend-saves" / "game_100.json").is_file(),
            model_settings_absent=not (home / "backend-model-settings.json").exists(),
        )
        if not (result["ready"] and result["health_ok"] and result["court_count"] == 5
                and result["active_slot"] == "game_100" and result["summary_ok"]
                and result["starter_copied"] and result["model_settings_absent"]):
            result["status"] = "failed"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True, timeout=30,
        )
        try:
            proc.communicate(timeout=20)
        except Exception:
            proc.kill()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default="")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    package = json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
    archive = Path(args.archive) if args.archive else (
        ROOT / "release" / f"Chaotang-{package['version']}-Windows-x64.zip"
    )
    if not archive.is_file():
        raise SystemExit(f"Archive not found: {archive}")
    checksum = archive.with_suffix(".sha256")
    if checksum.is_file():
        expected = checksum.read_text(encoding="ascii").split()[0]
        with archive.open("rb") as data:
            actual = hashlib.file_digest(data, "sha256").hexdigest()
        if actual != expected:
            raise SystemExit("SHA-256 mismatch")
    with tempfile.TemporaryDirectory(prefix="chaotang-portable-smoke-") as tmp:
        home = Path(tmp)
        unpacked = home / "unpacked"
        with zipfile.ZipFile(archive) as z:
            bad = z.testzip()
            if bad:
                raise SystemExit(f"ZIP CRC failed: {bad}")
            z.extractall(unpacked)
        arrivals = list(unpacked.glob("Chaotang/chaotang.exe"))
        if len(arrivals) != 1:
            raise SystemExit("ZIP must contain exactly one Chaotang/chaotang.exe")
        exe = arrivals[0]
        (home / "roaming").mkdir()
        (home / "local").mkdir()
        (home / "temp").mkdir()
        env = clean_env(home)
        env["YZG2_SMOKE_SHOT"] = str(home / "smoke.png")
        started = time.time()
        proc = subprocess.Popen(
            [str(exe), "--smoke"],
            cwd=str(exe.parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        timed_out = False
        try:
            output, _ = proc.communicate(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
            )
            output, _ = proc.communicate(timeout=30)
        shifted = output.replace(" ", "")
        result = {
            "status": "failed",
            "exit_code": proc.returncode,
            "timed_out": timed_out,
            "seconds": round(time.time() - started, 2),
            "isolated_appdata": True,
            "smoke_ok": proc.returncode == 0 and '"ok":true' in shifted,
            "court_count_five": '"count":5' in shifted,
            "seats_five": '"seats":5' in shifted,
            "scene_via_sidecar": '"sceneViaSidecar":true' in shifted,
            "screenshot": (home / "smoke.png").is_file(),
            "fresh_save_created": (home / "roaming" / "Chaotang" / "saves" / "game_100.json").is_file(),
            "model_settings_absent": not (home / "roaming" / "Chaotang" / "model-settings.json").exists(),
            "output_tail": output[-8000:],
        }
        result["status"] = "passed" if (
            result["smoke_ok"]
            and result["court_count_five"]
            and result["seats_five"]
            and result["scene_via_sidecar"]
            and result["fresh_save_created"]
            and result["model_settings_absent"]
        ) else "failed"
        result["backend"] = probe_sidecar(unpacked, home)
        if result["backend"].get("status") != "passed":
            result["status"] = "failed"
        shot = home / "smoke.png"
        if shot.is_file():
            shutil.copy2(shot, ROOT / "release" / "portable-smoke.png")
        result["archive_entries"] = sorted(name for name in z.namelist() if not name.endswith("/"))
        forbidden_parts = {"saves", "memory", "tables", "game_raw", "mirror",
                           "replica_data", "captures", "deliverables", "logs",
                           "model-settings.json", "llm_config.json",
                           "pending_write.json", "world_journal.jsonl", ".env",
                           ".pending.lock", "gateway-ledger"}
        result["forbidden_entries"] = [
            name for name in result["archive_entries"]
            if any(part.lower() in forbidden_parts for part in Path(name).parts)
        ]
        if result["forbidden_entries"]:
            result["status"] = "failed"
        result["entry_count"] = len(result["archive_entries"])
        result.pop("archive_entries", None)
        report = ROOT / "release" / "portable-smoke.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
