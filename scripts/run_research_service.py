"""Role entrypoint for isolated Compose research services."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
# Install the existing operational import/file/subprocess boundary for every role.
import scripts.serve_research
role=sys.argv[1] if len(sys.argv)>1 else 'backend'
if role=='backend':
    scripts.serve_research.serve()
elif role=='research-worker':
    from research_platform.worker import run_worker
    run_worker()
elif role=='prospective-eth':
    from research_platform.prospective_eth import run
    run()
elif role=='market-data':
    from research_platform.services import run_market_data
    run_market_data()
else:raise SystemExit('Unknown research service role')
