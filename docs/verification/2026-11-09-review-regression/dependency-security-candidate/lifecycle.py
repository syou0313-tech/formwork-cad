import subprocess,pathlib,os,json,time
r=pathlib.Path(__file__).parent;p=r/'lifecycle-install';e=os.environ.copy();e['PATH']='/home/syou/.nvm/versions/node/v22.23.4/bin:'+e['PATH'];e['npm_config_cache']=str(r/'lifecycle-npm-cache');t=time.time()
with (r/'evidence/lifecycle-ci.log').open('w') as log:q=subprocess.run(['npm','ci','--no-audit','--no-fund'],cwd=p,env=e,stdout=log,stderr=subprocess.STDOUT)
(r/'evidence/lifecycle-ci-result.json').write_text(json.dumps({'exit':q.returncode,'seconds':time.time()-t},indent=2))
