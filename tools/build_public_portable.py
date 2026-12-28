# -*- coding: utf-8 -*-
"""Build a clean, reproducible Windows x64 portable ZIP for the public repo.

The package intentionally contains only public source code, a frozen sidecar
and an Electron runtime. It never includes compatible data packs, saves,
memories, logs, credentials or player configuration.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"
STAGE = RELEASE / "portable" / "stage"
GAME = STAGE / "game"
APP = RELEASE / "portable" / "win-unpacked"
BUILD = ROOT / "build"
PACKAGE_JSON = ROOT / "desktop" / "package.json"
EXPLICIT_SOURCE = (
    "actions.py",
    "agents.py",
    "alerts.py",
    "anchor.py",
    "battle.py",
    "card_effects.py",
    "card_effects_aggregation.py",
    "card_effects_attributes.py",
    "card_effects_dynamic.py",
    "card_effects_inventory.py",
    "card_effects_mutations.py",
    "card_effects_roles.py",
    "card_effects_values.py",
    "card_effects_world.py",
    "cardfx_production.py",
    "cards.py",
    "cityevent.py",
    "court_memory.py",
    "dialogue_funcs.py",
    "diplomacy_cards.py",
    "economy.py",
    "encounter_story.py",
    "endgame.py",
    "gateway.py",
    "halls.py",
    "harem.py",
    "history.py",
    "make_brief.py",
    "mapgen.py",
    "mapview.py",
    "medical.py",
    "memorials.py",
    "monthly.py",
    "newgame.py",
    "npcTalk.py",
    "npcgen.py",
    "npcgen_dyn.py",
    "plotevent.py",
    "rolegen.py",
    "royal_identity.py",
    "royal_story.py",
    "rumor.py",
    "runtime_events.py",
    "runtime_services.py",
    "save_store.py",
    "state_decoder.py",
    "story_inventory.py",
    "street_story.py",
    "timesys.py",
    "token_est.py",
    "war.py",
    "world_edit.py",
    "wulin.py",
    "xingdou.py",
)
SOURCE_DIRS = ("agent", "core", "yzg2_agent")
FORBIDDEN_NAMES = {
    "saves", "memory", "tables", "game_raw", "mirror", "replica_data",
    "captures", "deliverables", "model-settings.json", "llm_config.json",
    "pending_write.json", "world_journal.jsonl", ".env", ".pending.lock",
    "gateway-ledger", "build", "release", "snapshots", "pending_queue",
}


def run(cmd, cwd=ROOT, env=None):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(x) for x in cmd], cwd=str(cwd), env=env, check=True)


def node_and_pnpm():
    node = shutil.which("node")
    pnpm = shutil.which("pnpm")
    if not node:
        raise SystemExit("Node.js is required on PATH")
    if not pnpm:
        pnpm = shutil.which("pnpm.cmd") or shutil.which("pnpm.ps1")
    if not pnpm:
        raise SystemExit("pnpm is required on PATH")
    return node, pnpm


def clean_dir(path: Path):
    if path.resolve() != ROOT / 'release' / 'portable':
        raise SystemExit('Refusing to clean outside the portable build directory')
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def copy_tree(source: Path, destination: Path):
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )


def copy_public_sources(destination: Path):
    for name in EXPLICIT_SOURCE:
        source = ROOT / name
        if not source.is_file():
            raise SystemExit(f"Missing public source: {name}")
        shutil.copy2(source, destination / name)
    for name in SOURCE_DIRS:
        source = ROOT / name
        if not source.is_dir():
            raise SystemExit(f"Missing public source directory: {name}")
        for file in source.rglob('*.py'):
            target = destination / file.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
    for name in ("README.md", "README.en.md", "LICENSE", "NOTICE.md",
                 "SECURITY.md", "CONTRIBUTING.md"):
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, destination / name)
    for name in ("DATA_PACK.md", "DEVELOPMENT.md", "ARCHITECTURE.md"):
        source = ROOT / "docs" / name
        if source.is_file():
            target = destination / "docs" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def build_frontend(node: str, pnpm: str):
    web = ROOT / "web"
    if not (web / "node_modules").is_dir():
        run([pnpm, "install", "--frozen-lockfile", "--prefer-offline"], cwd=web)
    public_files = {path.relative_to(web).as_posix() for path in (web / 'public').rglob('*') if path.is_file()}
    if public_files - {'public/favicon.svg', 'public/assets/README.md'}:
        raise SystemExit('Build from a clean public checkout without an external asset pack')
    dist = GAME / "web" / "dist"
    dist.parent.mkdir(parents=True, exist_ok=True)
    vite = web / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        raise SystemExit("web/node_modules is missing Vite; run pnpm install first")
    run([node, vite, "build", "--outDir", dist, "--emptyOutDir"], cwd=web)
    index = dist / "index.html"
    if not index.is_file():
        raise SystemExit("Frontend build did not produce web/dist/index.html")


def find_spec_helper():
    helper = BUILD / "public_portable_spec.py"
    helper.parent.mkdir(parents=True, exist_ok=True)
    return helper


def write_sidecar_spec():
    helper = find_spec_helper()
    helper.write_text(
        """# -*- coding: utf-8 -*-
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.write_text(f'''# -*- mode: python ; coding: utf-8 -*-
a = Analysis([r"{root / 'yzg2_agent' / 'sidecar.py'}"], pathex=[r"{root}"], binaries=[], datas=[],
 hiddenimports=[], hookspath=[], hooksconfig={{}}, runtime_hooks=[],
 excludes=['PIL', 'numpy', 'pytest'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='chaotang-sidecar',
 debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
 console=True, disable_windowed_traceback=False, argv_emulation=False,
 target_arch=None, codesign_identity=None, entitlements_file=None)
''', encoding='utf-8')
""",
        encoding="utf-8",
    )
    spec = BUILD / "chaotang-sidecar.spec"
    run([sys.executable, "-X", "utf8", helper, ROOT, spec])
    return spec


def build_sidecar():
    BUILD.mkdir(parents=True, exist_ok=True)
    if not _module_available("PyInstaller"):
        run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "pyinstaller"])
    spec = write_sidecar_spec()
    dist = BUILD / "dist"
    work = BUILD / "work"
    run([
        sys.executable, "-X", "utf8", "-m", "PyInstaller",
        "--noconfirm", "--clean", "--distpath", dist,
        "--workpath", work, spec,
    ])
    exe = dist / "chaotang-sidecar.exe"
    if not exe.is_file():
        raise SystemExit("Sidecar build did not produce chaotang-sidecar.exe")
    return exe


def _module_available(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def make_starter():
    """Create a fresh public starter using synthetic state from the public tests.

    No game data pack, extracted configuration, copyrighted asset or player save
    is involved. The starter only lets the public shell open with a five-seat
    demo court when no compatible data pack is installed.
    """
    starter = GAME / "starter"
    starter.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(("YZG2_", "OPENAI_", "MOONSHOT_")):
            env.pop(key)
    code = r'''
import json, os, pathlib, sys, tempfile
root = pathlib.Path(os.environ["BUILD_ROOT"])
if str(root) not in sys.path:
    sys.path.insert(0, str(root))
import save_store, state_decoder
with tempfile.TemporaryDirectory(prefix="chaotang-starter-") as temp:
    os.environ.update({
        "YZG2_ROOT": str(root),
        "YZG2_SAVE_DIR": str(pathlib.Path(temp) / "saves"),
        "YZG2_WRITE_ROOT": str(pathlib.Path(temp) / "runtime"),
        "YZG2_MEM_DIR": str(pathlib.Path(temp) / "memory"),
        "YZG2_JOURNAL": str(pathlib.Path(temp) / "world_journal.jsonl"),
        "YZG2_GW_LEDGER": str(pathlib.Path(temp) / "gateway-ledger"),
        "YZG2_LLM_CONFIG": str(pathlib.Path(temp) / "model-settings.json"),
        "YZG2_AUTO_IMPORT": "0",
        "YZG2_API_MOCK": "1",
        "YZG2_NO_HISTORY": "1",
        "YZG2_OFFICE_BIND": "{}",
    })
    roles = []
    for rid, name, kind, office in (
        (7, "丞相", 1, 13), (8, "兵部尚书", 1, 5), (9, "御史中丞", 1, 29),
        (10, "司礼监掌印", 9, 11),
    ):
        roles.append({
            "id": rid, "name": name, "type": kind, "guanzhi": office,
            "state": 0, "shouming": 60, "zhongcheng": 70, "yexin": 20,
            "paixi": 0, "zhiwu": name,
        })
    state = {
        "UserInfoManager": {
            "guohao": "大启", "xing": "朱", "name": "新君", "year": 1,
            "month": 0, "season": 0, "time": 0, "huihe": 0, "age": 20,
            "money": 1200000, "huangwei": 1000, "tili": 100, "tiliMax": 110,
            "jiankang": 100, "kuaile": 100, "tineng": 100, "nandu": 0,
            "juben": "free",
        },
        "roleManagr": {"dataMap": roles},
        "cityMap": [], "countryMap": [], "EventLockMap": {},
        "storageData": {"saveData": {}, "uidData": {}},
    }
    state_decoder.compress_state(state)
    title = {
        "data_ver": 1, "game_ver": 1, "moshi": "自由模式", "guohao": "大启",
        "time": "永熙1年春", "year": 1, "month": 0, "huihe": 0, "s_time": 0,
    }
    doc = save_store.save(
        "game_100",
        dict(uid="local", title_100=json.dumps(title, ensure_ascii=False),
             data_100=state_decoder.encode_state(state)),
        label="大启",
        op="new_game",
    )
    pathlib.Path(os.environ["STARTER_OUT"]).write_text(
        json.dumps(doc, ensure_ascii=False), encoding="utf-8")
'''
    env["BUILD_ROOT"] = str(ROOT)
    env["STARTER_OUT"] = str(starter / "game_100.json")
    run([sys.executable, "-X", "utf8", "-c", code], env=env)


def main():
    if os.name != "nt":
        raise SystemExit("Windows x64 build must run on Windows")
    package = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
    version = package["version"]
    node, pnpm = node_and_pnpm()
    clean_dir(RELEASE / "portable")
    STAGE.mkdir(parents=True, exist_ok=True)
    GAME.mkdir(parents=True, exist_ok=True)
    copy_public_sources(GAME)
    build_frontend(node, pnpm)
    make_starter()
    sidecar = build_sidecar()
    (STAGE / "sidecar").mkdir(parents=True, exist_ok=True)
    shutil.copy2(sidecar, STAGE / "sidecar" / "chaotang-sidecar.exe")
    for name in ("main.js", "preload.js"):
        shutil.copy2(ROOT / "desktop" / name, STAGE / name)
    (STAGE / "package.json").write_text(json.dumps({
        "name": "chaotang-desktop",
        "private": True,
        "version": version,
        "main": "main.js",
        "description": "朝堂 · Chaotang 本地桌面壳（Electron）",
        "productName": "朝堂",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    # Electron runtime is copied from the lockfile-pinned local dependency.
    electron_dist = ROOT / "desktop" / "node_modules" / "electron" / "dist"
    if not (electron_dist / "electron.exe").is_file():
        run([pnpm, "install", "--frozen-lockfile", "--prefer-offline"], cwd=ROOT / "desktop")
        if not (electron_dist / "electron.exe").is_file():
            raise SystemExit("desktop Electron runtime is missing after pnpm install")
    copy_tree(electron_dist, APP)
    (APP / "electron.exe").replace(APP / "chaotang.exe")
    default_app = APP / "resources" / "default_app.asar"
    if default_app.exists():
        default_app.unlink()
    (APP / "resources" / "app").mkdir(parents=True, exist_ok=True)
    (APP / "resources" / "app" / "package.json").write_text(
        (STAGE / "package.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    for name in ("main.js", "preload.js"):
        shutil.copy2(STAGE / name, APP / "resources" / "app" / name)
    copy_tree(GAME, APP / "resources" / "game")
    copy_tree(STAGE / "sidecar", APP / "resources" / "sidecar")
    shutil.copy2(electron_dist / "LICENSE", APP / "LICENSE.electron")
    shutil.copy2(electron_dist / "LICENSES.chromium.html", APP / "LICENSES.chromium.html")
    validate_package(APP)
    archive = RELEASE / f"Chaotang-{version}-Windows-x64.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True) as z:
        for path in sorted(APP.rglob("*")):
            if path.is_file():
                z.write(path, Path("Chaotang") / path.relative_to(APP))
    with archive.open("rb") as data:
        digest = hashlib.file_digest(data, "sha256").hexdigest()
    (RELEASE / f"Chaotang-{version}-Windows-x64.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="ascii", newline="\n"
    )
    print(json.dumps({
        "archive": str(archive),
        "bytes": archive.stat().st_size,
        "sha256": digest,
    }, ensure_ascii=False, indent=2))


def validate_package(app: Path):
    required = [
        app / "chaotang.exe",
        app / "resources" / "app" / "main.js",
        app / "resources" / "game" / "web" / "dist" / "index.html",
        app / "resources" / "game" / "starter" / "game_100.json",
        app / "resources" / "sidecar" / "chaotang-sidecar.exe",
    ]
    missing = [str(p.relative_to(app)) for p in required if not p.is_file()]
    if missing:
        raise SystemExit("Incomplete package: " + ", ".join(missing))
    for path in app.rglob("*"):
        rel = path.relative_to(app)
        if any(part.lower() in FORBIDDEN_NAMES for part in rel.parts):
            raise SystemExit(f"Forbidden runtime/private path in package: {rel}")
        if path.is_file() and path.suffix.lower() in {".pyc", ".pyo", ".log"}:
            raise SystemExit(f"Unexpected generated/private file in package: {rel}")


if __name__ == "__main__":
    main()
