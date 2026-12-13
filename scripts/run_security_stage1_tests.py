"""Run ONLY stage-1 checks in a synthetic copy. Never import the production tree.
Usage: <isolated-venv-python> -I -B scripts/run_security_stage1_tests.py
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

PROJECT = Path(__file__).resolve().parents[1]
LAB = Path(tempfile.mkdtemp(prefix='cryptotrade-stage1-checks-')).resolve()
SOURCE = LAB / 'source'
SOURCE.mkdir()
# Enumerate tracked source only; never copy .env, databases or operational results.
files = subprocess.check_output(['git','ls-files','-z'],cwd=PROJECT).decode().split('\0')
# Include newly written, not-yet-committed stage-1 tests and runner.
files += [str(p.relative_to(PROJECT)).replace('\\','/') for p in (PROJECT/'tests/security_stage1').glob('*.py')]
files += ['scripts/provision_api_security.py']
for name in sorted(set(files)):
    if not name or not name.endswith(('.py','.ps1','.bat','.md')) or any(part in {'.git','.venv','node_modules','data','logs','secrets','results'} for part in Path(name).parts):
        continue
    src = PROJECT/name
    if src.is_file():
        dst = SOURCE/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(src,dst)
CHECKS = LAB/'checks'
CHECKS.mkdir()
for path in (SOURCE/'tests/security_stage1').glob('*.py'):
    shutil.copyfile(path,CHECKS/path.name)
for name in ('test_admin_auth.py','test_platform_control.py','test_live_dashboard.py','test_webapi.py','test_execution_api.py','test_night_runner_health.py'):
    shutil.copyfile(SOURCE/'tests'/name,CHECKS/name)
protected = ['.env','optimization/results/live_positions.json','optimization/results/live_engine_diagnostics.json','logs/application.log','optimization/results/platform_last_audit.json']
before = {p:hashlib.sha256((PROJECT/p).read_bytes()).hexdigest() for p in protected if (PROJECT/p).is_file()}
(LAB/'protected-before.json').write_text(json.dumps(before,indent=2))
keep = {k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','COMSPEC'}}
os.environ.clear()
for key in list(os.environ):
    if key.startswith('BINANCE_') or key in {'DATABASE_URL','API_PASSWORD','ORDER_INTENT_DB_PATH'}:os.environ.pop(key,None)
os.environ.update(keep)
for d in ('tmp','home','logs','mpl'):
    (LAB/d).mkdir()
os.environ.update(TEMP=str(LAB/'tmp'),TMP=str(LAB/'tmp'),USERPROFILE=str(LAB/'home'),HOME=str(LAB/'home'),
    CRYPTO_SECURITY_LAB_ROOT=str(LAB),
    PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHON_DOTENV_DISABLED='1',PYTHONDONTWRITEBYTECODE='1',
    MODE='paper',BINANCE_TESTNET='true',ENABLE_REAL_ORDERS='false',APP_ENV='production',
    DATABASE_URL='sqlite:///'+str(LAB/'synthetic.sqlite3'),LOG_DIR=str(LAB/'logs'),MPLCONFIGDIR=str(LAB/'mpl'),
    API_ALLOWED_HOSTS='localhost,127.0.0.1,testserver',API_ENABLE_PROCESS_CONTROL='0')
tempfile.tempdir = str(LAB/'tmp')
os.chdir(SOURCE)
sys.path.insert(0,str(SOURCE))
# Install the audited independent package only inside this disposable lab.
sys.path.insert(0,str(PROJECT/'scripts'))
from research_test_packages import install as install_own_package
install_own_package(LAB/'own-packages')
sys.path.remove(str(PROJECT/'scripts'))
# Allow only the interpreter's internal socketpair, never arbitrary loopback services.
local = threading.local()
original_pair = socket.socketpair
def pair(*args,**kwargs):
    local.pair = True
    try: return original_pair(*args,**kwargs)
    finally: local.pair = False
socket.socketpair = pair
violations = []
def under(path,root):
    return path == root or root in path.parents

def guard(event,args):
    if event in {'subprocess.Popen','os.system','os.startfile','os.posix_spawn','os.spawn'}:
        violations.append(event)
        raise PermissionError('Subprocesses forbidden in security tests')
    if event in {'socket.connect','socket.getaddrinfo','socket.sendto'}:
        if event=='socket.connect' and getattr(local,'pair',False) and args[1][0] in {'127.0.0.1','::1'}:
            return
        violations.append(event)
        raise PermissionError('Network forbidden in security tests')
    if event=='sqlite3.connect' and str(args[0]) != ':memory:':
        if not under(Path(args[0]).resolve(),LAB):
            violations.append(event)
            raise PermissionError('Non-lab database forbidden')
    if event=='open' and not isinstance(args[0],int):
        p = Path(args[0]).resolve()
        mode, flags = args[1], args[2]
        writing = (isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
        if str(p).lower() in {'nul','\\\\.\\nul'}: return
        if under(p,PROJECT) or (p.name.startswith('.env') and not under(p,LAB)) or (writing and not under(p,LAB)):
            violations.append('file_boundary')
            raise PermissionError('Production access or non-lab write forbidden')
    if event in {'os.remove','os.rmdir','os.mkdir','os.rename'}:
        candidates = args[:2] if event=='os.rename' else args[:1]
        for value in candidates:
            if isinstance(value,(str,bytes,os.PathLike)) and not under(Path(value).resolve(),LAB):
                violations.append(event)
                raise PermissionError('Non-lab filesystem mutation forbidden')
sys.addaudithook(guard)
import pytest
code = pytest.main([str(CHECKS),'-q','--tb=short','--confcutdir='+str(CHECKS),'--basetemp='+str(LAB/'pytest'),'-o','addopts=','-p','no:cacheprovider'])
(LAB/'result.json').write_text(json.dumps({'exit_code':code,'blocked_events':violations,'source_copy':str(SOURCE),'protected_before':before},indent=2))
print('SECURITY_LAB='+str(LAB))
print('TEST_EXIT_CODE='+str(code))
raise SystemExit(code)
