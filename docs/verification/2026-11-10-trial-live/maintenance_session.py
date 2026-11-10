"""Create a short-lived maintenance cookie without changing users or passwords.

Run only after the user's explicitly requested release. Token values remain in
the private release directory; the proof contains identity and expiry only.
"""
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent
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
   assert settings.LOCAL_TRIAL_LIVE_ENABLED and str(settings.LOCAL_TRIAL_ENV_ORGANIZATION_ID)==str(user.organization_id)
   now=datetime.datetime.now(datetime.timezone.utc)
   result={'actor_id':str(user.id),'organization_id':str(user.organization_id),
     'project_id':str(project.id),'role':user.role,'authentication':'short_lived_maintenance_cookie',
     'normal_password_login_tested':False,'issued_at_utc':now.isoformat(),
     'expires_at_utc':(now+datetime.timedelta(minutes=45)).isoformat(),
     'cookies':{'access_token':create_access_token(user.id,user.organization_id,user.role,datetime.timedelta(minutes=45))}}
   await db.rollback()
  print(json.dumps(result))
 finally:
  await engine.dispose()
asyncio.run(main())
'''


def main():
    assert sys.argv[1:] == ['--create']
    deployment = json.loads((OUT / 'deployment-result.json').read_text())
    assert deployment['exit_code'] == 0
    destination = RELEASE / 'session-private.json'
    assert not destination.exists(), 'Existing maintenance session must not be silently replaced'
    result = subprocess.run(['docker', 'exec', '-i', 'formwork-backend-dev', 'python', '-'],
                            input=CODE, text=True, capture_output=True)
    assert result.returncode == 0, 'Maintenance session generation failed; no token printed'
    value = json.loads(result.stdout.splitlines()[-1])
    assert value['cookies']['access_token']
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream)
    safe = {key: item for key, item in value.items() if key != 'cookies'}
    safe.update(user_records_changed=False, refresh_token_created=False)
    (OUT / 'maintenance-session.json').write_text(json.dumps(safe, indent=2) + '\n')
    print(json.dumps(safe))


if __name__ == '__main__':
    main()
