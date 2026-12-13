"""Start only the isolated research API with an import/network financial firewall."""
from __future__ import annotations
import os,sys,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',LOG_TO_FILE='0',API_ENABLE_PROCESS_CONTROL='0',ENABLE_REAL_ORDERS='false')
for key in list(os.environ):
    if key.startswith('BINANCE_') or key in {'DATABASE_URL','API_PASSWORD','ORDER_INTENT_DB_PATH'}: os.environ.pop(key,None)
sys.path.insert(0,str(ROOT))

def boundary(event,args):
    if event=='import' and (args[0].startswith(('execution.','paper_trading.','config.settings','webapi.app','webapi.platform_control','exchange.binance_client')) or args[0] in {'execution','paper_trading'}):
        raise PermissionError('Operational imports forbidden in research process')
    if event in {'subprocess.Popen','os.system','os.startfile','os.posix_spawn'}: raise PermissionError('Research API cannot launch external processes')
    if event=='open' and not isinstance(args[0],int):
        path=Path(args[0]).resolve()
        writing=(isinstance(args[1],str) and any(c in args[1] for c in 'wax+')) or (isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
        if (writing and (path==ROOT/'optimization/results/live_positions.json' or path==ROOT/'logs/application.log')) or path==ROOT/'.env' or 'order_intents' in path.parts or ((ROOT/'optimization') in path.parents and path!=ROOT/'optimization/results/live_positions.json'):
            raise PermissionError('Protected financial artifact blocked')

sys.addaudithook(boundary)
def serve():
    import uvicorn
    from research_platform.app import create_app
    # Bind before create_app/Jobs recovery: a duplicate API cannot alter active jobs.
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        host='0.0.0.0' if os.environ.get('RESEARCH_CONTAINER_MODE')=='1' else '127.0.0.1'
        listener.bind((host,8010));listener.listen(128)
        app=create_app()
        server=uvicorn.Server(uvicorn.Config(app,host=host,port=8010,proxy_headers=False,access_log=False,log_level='warning'))
        server.run(sockets=[listener])

if __name__=='__main__':serve()
