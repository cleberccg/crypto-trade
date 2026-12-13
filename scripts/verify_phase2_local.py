"""Read-only runtime acceptance plus isolated research-only boundary probes."""
import os,sys,json,hashlib,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));os.environ['RESEARCH_MODE']='1'
import httpx,psutil
from research_platform.common import dumps
EXPECTED={'.env':'FFDC49A4B16D05446D74B7A51525BCA724AD3165C7899AC855474F00F8A2270A','optimization/results/live_positions.json':'4AC327579F3D33461F014F2D5DF42E8177EE6E38E9835A7E4F60F316D01D3D1B','optimization/results/live_engine_diagnostics.json':'46A593FEEC76638EBF70218984F1C5D964D373BD42E3D852A1BBB2ABEE2D2C66','logs/application.log':'F7E7682C804B0A575FD5038B0B2591754B550EFECED38D066A6B43200A2F5727','optimization/results/platform_last_audit.json':'5E932B959896FF73070386F56653149E188F0FC270F5255151D56045925736BE'}
actual={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest().upper() for name in EXPECTED};assert actual==EXPECTED
config=json.loads((ROOT/'secrets/research-local/config.json').read_text(encoding='utf-8'));report={'at':datetime.now(timezone.utc).isoformat(),'protected_artifacts_unchanged':actual==EXPECTED,'protected_sha256':actual,'financial_credentials_used':False,'financial_operations_performed':False}
with httpx.Client(base_url='http://127.0.0.1:8010',timeout=30,trust_env=False) as client:
 health=client.get('/health').json();assert health['status']=='healthy' and health['mode']=='RESEARCH_ONLY' and not health['live_enabled'];report['health']=health
 assert client.get('/api/v2/dashboard').status_code==401
 login=client.post('/api/v2/auth/login',json={'username':config['username'],'password':config['login_password']});login.raise_for_status();token=login.json()['access_token'];client.headers['Authorization']='Bearer '+token
 data={name:client.get('/api/v2/'+name).json() for name in ['dashboard','datasets','infrastructure','macroeconomics','opportunities','experiments']}
 report.update(datasets=len(data['datasets']),daily_assets=data['dashboard']['asset_count'],database_privileges=data['infrastructure']['database_privileges'],memory_available_mb=data['infrastructure']['memory_available_mb'],disk_free_gb=data['infrastructure']['disk_free_gb'],approved_opportunities=data['opportunities']['approved'],evaluated_opportunities=len(data['opportunities'].get('evaluated',[])),research_jobs=len(data['experiments']),macro_observations=sum(v.get('value') is not None for v in data['macroeconomics']))
 for path in ['/api/v2/live/start','/api/v2/paper/start','/api/v2/orders']:
  assert client.post(path).status_code==403
 report['financial_routes_forbidden']=True
 assert client.get('/api/v2/dashboard',headers={'Origin':'https://untrusted.example'}).status_code==403
 report['unauthorized_origin_forbidden']=True
 assert client.get('/api/v2/mock/dashboard').status_code==404
 report['mock_route_absent']=True
 before=[(v['id'],v['status']) for v in data['experiments']]
 duplicate=subprocess.run([sys.executable,'-B','scripts/serve_research.py'],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
 assert duplicate.returncode!=0
 after=[(v['id'],v['status']) for v in client.get('/api/v2/experiments').json()]
 assert before==after and client.get('/health').json()['status']=='healthy'
 report['duplicate_api_rejected_without_job_mutation']=True
 client.post('/api/v2/auth/logout').raise_for_status()
 assert client.get('/api/v2/dashboard').status_code==401;report['logout_revocation_verified']=True
front=httpx.get('http://127.0.0.1:5173',trust_env=False,timeout=10);assert front.status_code==200;report['frontend_http_status']=front.status_code
listeners=[]
for connection in psutil.net_connections(kind='tcp'):
 if connection.status=='LISTEN' and connection.laddr.port in {5173,8010,55432}:listeners.append({'address':connection.laddr.ip,'port':connection.laddr.port})
assert listeners and all(v['address'] in {'127.0.0.1','::1'} for v in listeners);report['listeners']=listeners
compose_env={**os.environ,'RESEARCH_CODE_REVISION':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()}
compose=subprocess.run(['docker','compose','-f','compose.research.yaml','ps','--format','json'],cwd=ROOT,capture_output=True,text=True,check=True,env=compose_env)
report['containers']=[json.loads(line) for line in compose.stdout.splitlines() if line.strip()];assert len(report['containers'])==5 and all(v['Health']=='healthy' for v in report['containers'])
report['passed']=True
(ROOT/'.research-local/runtime_validation.json').write_text(dumps(report),encoding='utf-8')
print(dumps({k:report[k] for k in ['passed','datasets','daily_assets','approved_opportunities','evaluated_opportunities','macro_observations','duplicate_api_rejected_without_job_mutation','protected_artifacts_unchanged']}))
