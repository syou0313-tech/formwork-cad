"""Create the short-lived maintenance cookie for the read-only browser check.

Copy of docs/verification/2026-11-10-trial-live/maintenance_session.py with two changes:
the precondition is the recovery result (the original deployment result ended with exit 1),
and the trial flags are recorded instead of required (the recovery may have disabled them).

It does not log in: no row in users / refresh_tokens changes and last_login_at stays as is.
The DB session is READ ONLY. The signing key never leaves the API container; only the signed
token is written, to a 0600 file outside the repository. The token cannot be revoked before
it expires (45 minutes), so delete the file after the check and do not copy it anywhere.

  python3 maintenance_session_readonly.py --create
  python3 maintenance_session_readonly.py --create --rehearsal --container fwfechk-backend --out <file>
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
RELEASE = Path('/home/syou/backups/formwork-cad/trial-live-20261110-0645')
CODE = '''import asyncio,datetime,json
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from src.config import settings
from src.core.security import create_access_token
from src.db.models import User,Project
async def main():
 engine=create_async_engine(settings.DATABASE_URL.replace('postgresql://','postgresql+asyncpg://'),echo=False)
 try:
  async with async_sessionmaker(engine)() as db:
   await db.execute(text('SET TRANSACTION READ ONLY'))
   user=await db.get(User,UUID('663bcdee-8333-43bf-9d6f-fb647a1cfaa7'))
   project=await db.get(Project,UUID('a01dc7aa-9023-4851-8e38-3f90dfb133ed'))
   assert user and user.is_active and user.role=='owner' and user.full_name=='Demo User'
   assert str(user.organization_id)=='0d78d371-6941-430b-a444-4bf818a7e233'
   assert project and project.organization_id==user.organization_id
   now=datetime.datetime.now(datetime.timezone.utc)
   result={'actor_id':str(user.id),'organization_id':str(user.organization_id),
     'project_id':str(project.id),'role':user.role,'authentication':'short_lived_maintenance_cookie',
     'normal_password_login_tested':False,'issued_at_utc':now.isoformat(),
     'expires_at_utc':(now+datetime.timedelta(minutes=45)).isoformat(),
     'trial_live_enabled':bool(settings.LOCAL_TRIAL_LIVE_ENABLED),
     'trial_organization_matches':str(settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID)==str(user.organization_id),
     'cookies':{'access_token':create_access_token(user.id,user.organization_id,user.role,datetime.timedelta(minutes=45))}}
   await db.rollback()
  print(json.dumps(result))
 finally:
  await engine.dispose()
asyncio.run(main())
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--create', action='store_true', required=True)
    parser.add_argument('--rehearsal', action='store_true')
    parser.add_argument('--container', default='formwork-backend-dev')
    parser.add_argument('--out', type=Path, default=RELEASE / 'session-private.json')
    arguments = parser.parse_args()
    destination = arguments.out.resolve()
    assert ROOT not in destination.parents, 'The cookie file must stay outside the repository'
    if arguments.rehearsal:
        assert arguments.container.startswith('fwfechk-'), 'A rehearsal uses its own isolated container'
        proof = OUT / 'maintenance-session-readonly-rehearsal.json'
    else:
        assert arguments.container == 'formwork-backend-dev'
        assert Path('/home/syou/backups/formwork-cad') in destination.parents
        recovery = json.loads((OUT.parent / 'recovery-result.json').read_text())
        assert recovery['mode'] == 'apply' and recovery['exit_code'] == 0, 'Run this only after the recovery succeeded'
        proof = OUT / 'maintenance-session-readonly.json'
    assert not destination.exists(), 'Existing maintenance session must not be silently replaced'
    result = subprocess.run(['docker', 'exec', '-i', arguments.container, 'python', '-B', '-'],
                            input=CODE, text=True, capture_output=True)
    assert result.returncode == 0, 'Maintenance session generation failed; no token printed'
    value = json.loads(result.stdout.splitlines()[-1])
    assert value['cookies']['access_token']
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream)
    safe = {key: item for key, item in value.items() if key != 'cookies'}
    safe.update(user_records_changed=False, refresh_token_created=False, container=arguments.container,
                cookie_file_mode=oct(destination.stat().st_mode & 0o777))
    proof.write_text(json.dumps(safe, indent=2) + '\n')
    print(json.dumps(safe))


if __name__ == '__main__':
    main()
