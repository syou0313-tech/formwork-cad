from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from read_dev_runtime import HERE, collect, save
from apply_backend_worker_proposal import verified_source, container_source_matches

cleanup=json.loads(sorted(HERE.glob('cleanup-apply-*.json'))[-1].read_text())
assert cleanup['completed'] and cleanup['apply_requested']
source=verified_source(HERE/'tested-source-manifest.json')
state=collect()
assert state['worker_idle'] and state['schema']['matches_head']
assert state['health']=={'http_status':200,'status':'healthy','database':'connected'}
versions={}
for name in ('formwork-backend-dev','formwork-celery-dev'):
    assert container_source_matches(name,source)
    value=subprocess.check_output(['docker','exec',name,'python','-c',
        'from src.db.geometry_hash import GEOMETRY_ALGORITHM_VERSION; print(GEOMETRY_ALGORITHM_VERSION)'],text=True).strip()
    assert value=='geometry-v9-connected-solid-components', value
    versions[name]=value
assert not subprocess.check_output(['docker','ps','-aq','--filter','network=formwork-noritake-1009-internal'],text=True).strip()
result={'checked_at_utc':datetime.now(timezone.utc).isoformat(),'passed':True,'runtime':state,
 'versions':versions,'tested_source_matches':True,'checked_production_migration_files':len(source),
 'task_environment_removed':True,'actual_project_inputs_modified':False,'actual_project_recalculation':False}
save(HERE/'after-cleanup.json',result)
print(json.dumps({'passed':True,'versions':versions,'task_environment_removed':True}))
