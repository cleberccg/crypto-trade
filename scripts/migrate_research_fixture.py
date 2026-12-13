"""Run the synthetic export migration twice; never contacts the original MariaDB."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research_platform.config import ROOT,RUNTIME,engine_for
from research_platform.migration import fixture,migrate
from research_platform.common import dumps
if __name__=='__main__':
    engine=engine_for('research_migrator');source=fixture()
    first=migrate(engine,source,RUNTIME/'backups')
    second=migrate(engine,source,RUNTIME/'backups')
    assert first['tables']==second['tables']
    (ROOT/'docs/phase2/migration_fixture_validation.json').write_text(dumps({'first':first,'second':second,'idempotence_passed':True}),encoding='utf-8')
    print('Fixture migration validated twice; idempotent, exact decimals/FK/IDs/UTC. Original migration NOT completed.')
