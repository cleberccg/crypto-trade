"""Local code fingerprint without subprocesses or operational configuration."""
import hashlib,os
from research_platform.config import ROOT

def code_provenance():
    head=(ROOT/'.git/HEAD').read_text(encoding='ascii').strip() if (ROOT/'.git/HEAD').exists() else os.environ.get('RESEARCH_CODE_REVISION','')
    if not head:raise RuntimeError('Explicit code revision required outside Git checkout')
    commit=head
    if head.startswith('ref: refs/heads/'):
        reference=head[5:]
        path=(ROOT/'.git'/reference).resolve()
        if ROOT/'.git' not in path.parents:raise ValueError('Invalid Git reference')
        commit=path.read_text(encoding='ascii').strip() if path.exists() else 'UNRESOLVED_PACKED_REF'
    files=['simulation/engine.py','simulation/execution_model.py','simulation/metrics.py','research_platform/jobs.py','research_platform/lake.py','research_platform/quant_signals.py']
    return {'commit':commit,'source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in files},'captured':'API_PROCESS_START','uncommitted_source_identified_by_hash':True}
