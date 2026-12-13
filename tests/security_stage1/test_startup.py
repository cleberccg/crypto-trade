from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import threading
import pytest
from fastapi.testclient import TestClient
import webapi.platform_control as platform
from webapi.app import create_app
from webapi.security import create_access_token

@pytest.fixture
def controlled(tmp_path,monkeypatch):
    root=tmp_path/'project'
    (root/'scripts').mkdir(parents=True)
    (root/'research').mkdir()
    (root/'.env').write_text('STRATEGY=Sma200RegimeGated\nSYMBOL=BNB/USDT\nTIMEFRAME=4h\nMODE=live\nBINANCE_TESTNET=false\n')
    (root/'main.py').write_text('# synthetic, never executable')
    (root/'scripts/run_platform_component.ps1').write_text('# synthetic, never executable')
    (root/'research/external_strategy_replication_strategies.py').write_text('# synthetic')
    ctrl=platform.PlatformController(root)
    monkeypatch.setenv('API_ENABLE_PROCESS_CONTROL','1')
    states={'worker':[],'daemon':[{'pid':1}]}
    monkeypatch.setattr(platform,'process_snapshot',lambda *a:states)
    monkeypatch.setattr(platform,'read_log_activity',lambda *a:{'daemon_at':datetime.now(timezone.utc).isoformat()})
    calls=[]
    monkeypatch.setattr(ctrl,'_audit',lambda:{'decision':'LIBERADO'})
    monkeypatch.setattr(ctrl,'_launch',lambda component,digest:calls.append((component,digest)) or 123)
    return ctrl,states,calls

def test_process_control_disabled_by_default(controlled,monkeypatch):
    ctrl,_,calls=controlled
    monkeypatch.delenv('API_ENABLE_PROCESS_CONTROL')
    with pytest.raises(platform.PlatformStartError,match='desabilitado'): ctrl.start('worker',True,'irrelevant')
    assert calls==[]

def test_digest_mismatch_blocks_before_audit(controlled,monkeypatch):
    ctrl,_,calls=controlled
    monkeypatch.setattr(ctrl,'_audit',lambda:pytest.fail('audit must not access private services'))
    with pytest.raises(platform.PlatformStartError,match='diverge'): ctrl.start('worker',True,'wrong')
    assert calls==[]

def test_mutation_during_audit_blocks_start(controlled,monkeypatch):
    ctrl,_,calls=controlled
    digest=ctrl._configuration_digest()
    def audit():
        (ctrl.root/'.env').write_text('CHANGED=1')
        return {'decision':'LIBERADO'}
    monkeypatch.setattr(ctrl,'_audit',audit)
    with pytest.raises(platform.PlatformStartError,match='mudou'): ctrl.start('worker',True,digest)
    assert calls==[]

def test_concurrent_start_requests_launch_at_most_once(controlled,monkeypatch):
    ctrl,_,calls=controlled
    digest=ctrl._configuration_digest()
    entered,release=threading.Event(),threading.Event()
    def audit():
        entered.set()
        assert release.wait(5)
        return {'decision':'LIBERADO'}
    monkeypatch.setattr(ctrl,'_audit',audit)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(ctrl.start,'worker',True,digest)
        assert entered.wait(5)
        second=pool.submit(ctrl.start,'worker',True,digest)
        release.set()
        assert first.result(timeout=5)['shell_pid']==123
        assert second.result(timeout=5)['status']=='starting'
    assert len(calls)==1

def test_read_only_cannot_start_and_operator_digest_required(controlled,monkeypatch):
    ctrl,_,calls=controlled
    monkeypatch.setattr('webapi.live_routes.controller',ctrl)
    client=TestClient(create_app(True))
    body={'component':'worker','confirm_real_orders':True,'configuration_digest':'wrong'}
    for name,role,expected in [('viewer','read-only',403),('operator','operator',409)]:
        response=client.post('/api/v1/platform/start',json=body,headers={'Authorization':'Bearer '+create_access_token(name,role)})
        assert response.status_code==expected
    assert calls==[]

def test_launcher_rechecks_digest_before_any_subprocess(tmp_path,monkeypatch):
    ctrl=platform.PlatformController(tmp_path)
    (tmp_path/'.env').write_text('SYNTHETIC=1')
    monkeypatch.setattr(ctrl,'_configuration_digest',lambda:'changed')
    monkeypatch.setattr(platform.subprocess,'Popen',lambda *a,**k:pytest.fail('subprocess must not run'))
    with pytest.raises(platform.PlatformStartError): ctrl._launch('worker','old')

def test_revocation_while_audit_runs_blocks_launch(controlled,monkeypatch):
    ctrl,_,calls=controlled
    token=create_access_token('operator','operator')
    from webapi.security import security
    def audit():
        security().revoke(token)
        return {'decision':'LIBERADO'}
    monkeypatch.setattr(ctrl,'_audit',audit)
    monkeypatch.setattr('webapi.live_routes.controller',ctrl)
    response=TestClient(create_app(True)).post('/api/v1/platform/start',
        json={'component':'worker','confirm_real_orders':True,'configuration_digest':ctrl._configuration_digest()},
        headers={'Authorization':'Bearer '+token})
    assert response.status_code==401
    assert calls==[]
