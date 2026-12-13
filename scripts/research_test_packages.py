"""Install only our pinned reviewed wheel into a disposable test target, offline."""
import hashlib,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
WHEEL='ccg_market_quality-0.1.0-py3-none-any.whl'
SHA256='33df1e1a9e8c0fd394ba66bda7e5f5646bc55d436d50024d59491c074ad031d2'

def install(target):
    wheel=ROOT/'infra/research/wheels'/WHEEL
    if hashlib.sha256(wheel.read_bytes()).hexdigest()!=SHA256:raise RuntimeError('Own package checksum mismatch')
    target=Path(target);target.mkdir(parents=True,exist_ok=True)
    result=subprocess.run([sys.executable,'-I','-m','pip','install','--isolated','--no-index','--no-deps','--no-compile','--target',str(target),str(wheel)],capture_output=True,text=True)
    if result.returncode:raise RuntimeError('Offline vetted package installation into test directory failed')
    sys.path.insert(0,str(target))
