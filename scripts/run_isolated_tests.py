"""Run selected tests in a synthetic copy of the repository, never in the live tree.

Usage: python -I -B scripts/run_isolated_tests.py tests/test_a.py tests/test_b.py [-- extra pytest args]

The copy contains tracked and untracked-but-not-ignored sources only (no .env, data,
logs or optimization/results). Network, subprocesses, reads of the original tree and
writes/DB access outside the lab directory are blocked by an audit hook.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
args = sys.argv[1:]
extra = []
if "--" in args:
    split = args.index("--")
    args, extra = args[:split], args[split + 1:]
if not args:
    raise SystemExit("Informe ao menos um arquivo de teste.")

LAB = Path(tempfile.mkdtemp(prefix="cryptotrade-isolated-tests-")).resolve()
SOURCE = LAB / "source"
SOURCE.mkdir()
listed = subprocess.check_output([GIT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=PROJECT).decode().split("\0")
SKIP_PARTS = {".git", ".venv", "node_modules", "data", "logs", "secrets", "results", "__pycache__"}
for name in sorted(set(listed)):
    path = Path(name)
    if not name or path.suffix not in {".py", ".ps1", ".bat", ".md", ".json", ".ini", ".toml", ".txt"} or SKIP_PARTS & set(path.parts):
        continue
    src = PROJECT / name
    if src.is_file() and src.stat().st_size < 5_000_000:
        dst = SOURCE / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

protected = [".env", "optimization/results/live_positions.json", "optimization/results/live_engine_diagnostics.json",
             "logs/application.log", "optimization/results/platform_last_audit.json"]
before = {p: hashlib.sha256((PROJECT / p).read_bytes()).hexdigest() for p in protected if (PROJECT / p).is_file()}
keep = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "APPDATA", "LOCALAPPDATA", "PYTHONPATH"}}
os.environ.clear()
os.environ.update(keep)
for d in ("tmp", "home", "logs", "mpl"):
    (LAB / d).mkdir()
os.environ.update(
    TEMP=str(LAB / "tmp"), TMP=str(LAB / "tmp"), USERPROFILE=str(LAB / "home"), HOME=str(LAB / "home"),
    PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHON_DOTENV_DISABLED="1", PYTHONDONTWRITEBYTECODE="1",
    MODE="paper", BINANCE_TESTNET="true", ENABLE_REAL_ORDERS="false", APP_ENV="production",
    DATABASE_URL="sqlite:///" + str(LAB / "synthetic.sqlite3"), LOG_DIR=str(LAB / "logs"), MPLCONFIGDIR=str(LAB / "mpl"),
    API_ENABLE_PROCESS_CONTROL="0", ORDER_INTENT_DB_PATH=str(LAB / "tmp" / "order_intents.sqlite3"),
)
tempfile.tempdir = str(LAB / "tmp")
os.chdir(SOURCE)
sys.path.insert(0, str(SOURCE))
# Install the audited independent package only inside this disposable lab.
sys.path.insert(0,str(PROJECT/'scripts'))
from research_test_packages import install as install_own_package
install_own_package(LAB/'own-packages')
sys.path.remove(str(PROJECT/'scripts'))

violations: list[str] = []
GUARD_ACTIVE = True


def under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def guard(event, hook_args):
    if not GUARD_ACTIVE:
        return
    if event in {"subprocess.Popen", "os.system", "os.startfile", "os.posix_spawn", "os.spawn"}:
        violations.append(event)
        raise PermissionError("Subprocesses forbidden in isolated tests")
    if event in {"socket.getaddrinfo", "socket.sendto"} or (event == "socket.connect" and hook_args[1][0] not in {"127.0.0.1", "::1"}):
        violations.append(event)
        raise PermissionError("Network forbidden in isolated tests")
    if event == "sqlite3.connect" and str(hook_args[0]) != ":memory:" and not str(hook_args[0]).startswith("file::memory:"):
        raw = str(hook_args[0])
        target = Path(raw[len("file:"):].split("?")[0].lstrip("/")) if raw.startswith("file:") else Path(raw)
        if not under(target.resolve(), LAB):
            violations.append(event)
            raise PermissionError("Non-lab database forbidden")
    if event == "open" and not isinstance(hook_args[0], int):
        p = Path(hook_args[0]).resolve()
        mode, flags = hook_args[1], hook_args[2]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
        if str(p).lower() in {"nul", "\\\\.\\nul"}:
            return
        if under(p, PROJECT) or (p.name.startswith(".env") and not under(p, LAB)) or (writing and not under(p, LAB)):
            violations.append("file_boundary:" + str(p))
            raise PermissionError("Production access or non-lab write forbidden")
    if event in {"os.remove", "os.rmdir", "os.mkdir", "os.rename"}:
        candidates = hook_args[:2] if event == "os.rename" else hook_args[:1]
        for value in candidates:
            if isinstance(value, (str, bytes, os.PathLike)) and not under(Path(value).resolve(), LAB):
                violations.append(event)
                raise PermissionError("Non-lab filesystem mutation forbidden")


sys.addaudithook(guard)
import pytest  # noqa: E402

code = pytest.main([*args, "-q", "--tb=short", "--rootdir=" + str(SOURCE), "--confcutdir=" + str(SOURCE),
                    "--basetemp=" + str(LAB / "pytest"), "-o", "addopts=", "-p", "no:cacheprovider", *extra])
GUARD_ACTIVE = False
after = {p: hashlib.sha256((PROJECT / p).read_bytes()).hexdigest() for p in protected if (PROJECT / p).is_file()}
(LAB / "result.json").write_text(json.dumps({"exit_code": int(code), "blocked_events": violations,
                                              "protected_unchanged": before == after}, indent=2))
print("ISOLATED_LAB=" + str(LAB))
print("BLOCKED_EVENTS=" + str(violations))
print("PROTECTED_UNCHANGED=" + str(before == after))
print("TEST_EXIT_CODE=" + str(int(code)))
raise SystemExit(int(code))
