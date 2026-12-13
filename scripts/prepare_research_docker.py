"""Derive minimum research-only Compose secrets; never overwrites credentials."""
import json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from research_platform.config import PRIVATE

def prepare():
    original=json.loads((PRIVATE/'config.json').read_text(encoding='utf-8'))
    for name,keys in [('docker-app.json',['username','jwt_secret','app_password']),('docker-worker.json',['app_password']),('docker-market.json',['app_password'])]:
        path=PRIVATE/name;selected={k:original[k] for k in keys}
        if path.exists():
            if json.loads(path.read_text(encoding='utf-8'))!=selected:raise RuntimeError('Existing Docker secret differs; automatic replacement refused')
        else:
            with path.open('x',encoding='utf-8') as f:json.dump(selected,f)
            if os.name!='nt':path.chmod(0o600)
    print('Research-only Compose secrets ready; financial configuration not accessed.')
if __name__=='__main__':prepare()
