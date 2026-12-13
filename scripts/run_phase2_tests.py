"""Run phase-2 tests with only the dedicated research DB and synthetic fixtures."""
import os,sys,tempfile,threading,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LAB=Path(tempfile.mkdtemp(prefix='cryptotrade-phase2-tests-')).resolve()
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',TEMP=str(LAB),TMP=str(LAB))
for key in list(os.environ):
    if key.startswith('BINANCE_') or key in {'DATABASE_URL','API_PASSWORD','ORDER_INTENT_DB_PATH'}:os.environ.pop(key,None)
tempfile.tempdir=str(LAB);sys.dont_write_bytecode=True;sys.path.insert(0,str(ROOT))
# Bootstrap a fresh empty database before the audit hook; the actual research worker
# remains connected only to cryptotrade_research and cannot claim synthetic test jobs.
for key in ('RESEARCH_TEST_DB','RESEARCH_TEST_MODE','RESEARCH_CONTAINER_MODE'):os.environ.pop(key,None)
from scripts.research_test_database import ResearchTestDatabase
test_database=ResearchTestDatabase()
try:
    os.environ['RESEARCH_TEST_DB']=test_database.create()
    os.environ['RESEARCH_TEST_MODE']='1'
except Exception:
    test_database.close();raise
local=threading.local();original_pair=socket.socketpair
def pair(*args,**kwargs):
    local.pair=True
    try:return original_pair(*args,**kwargs)
    finally:local.pair=False
socket.socketpair=pair
blocked=[]
def guard(event,args):
    if event in {'subprocess.Popen','os.system','os.startfile'}:blocked.append(event);raise PermissionError('Subprocess forbidden in phase2 tests')
    if event=='socket.connect':
        address=args[1]
        if not (address[0] in {'127.0.0.1','::1'} and (address[1]==55432 or getattr(local,'pair',False))):blocked.append(event);raise PermissionError('Only research PostgreSQL/socketpair permitted')
    if event=='socket.getaddrinfo' and args[0] not in {'127.0.0.1','localhost','::1'}:blocked.append(event);raise PermissionError('External network forbidden')
    if event=='import' and (args[0].startswith(('execution.','paper_trading.','config.settings','webapi.app','exchange.binance_client')) or args[0] in {'execution','paper_trading'}):blocked.append('financial_import');raise PermissionError('Financial import forbidden')
    if event=='open' and not isinstance(args[0],int):
        path=Path(args[0]).resolve();mode,flags=args[1],args[2]
        writing=(isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
        if path==ROOT/'.env' or ROOT/'optimization' in path.parents or 'order_intents' in path.parts or path==ROOT/'logs/application.log':blocked.append('protected_file');raise PermissionError('Original financial artifacts forbidden')
        if writing and LAB not in path.parents and path!=LAB:blocked.append('nonlab_write');raise PermissionError('Only temporary fixture writes allowed')
sys.addaudithook(guard)
import pytest
try:
    code=pytest.main([str(ROOT/'tests/phase2'),'-q','--tb=short','--confcutdir='+str(ROOT/'tests/phase2'),'--basetemp='+str(LAB/'pytest'),'-p','no:cacheprovider','-o','addopts=','-o','log_file='+str(LAB/'pytest.log')])
finally:
    test_database.close()
print('ISOLATED_POSTGRES_TEST_DB_REMOVED=True')
print('PHASE2_TEST_LAB='+str(LAB));print('BLOCKED_UNEXPECTED_EVENTS='+str(blocked));raise SystemExit(code)
