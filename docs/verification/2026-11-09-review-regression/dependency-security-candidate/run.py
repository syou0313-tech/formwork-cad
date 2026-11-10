import subprocess,pathlib,os,json,time
root=pathlib.Path(__file__).parent; f=root/'frontend'; ev=root/'evidence'
env=os.environ.copy();env['PATH']='/home/syou/.nvm/versions/node/v22.23.4/bin:'+env['PATH'];env['NEXT_TELEMETRY_DISABLED']='1';env['npm_config_cache']=str(root/'npm-cache')
steps=[('lock-update',['npm','install','--package-lock-only','--ignore-scripts','--no-audit','--no-fund']),('redirect-update',['npm','update','follow-redirects','--package-lock-only','--ignore-scripts','--no-audit','--no-fund']),('install',['npm','ci','--ignore-scripts','--no-audit','--no-fund']),('typegen',['node','node_modules/next/dist/bin/next','typegen']),('tsc',['node','node_modules/typescript/bin/tsc','--noEmit']),('lint',['npm','run','lint']),('suite',['npm','test','--','--run']),('build',['npm','run','build']),('audit',['npm','audit','--omit=dev','--json']),('tree',['npm','ls','next','eslint-config-next','follow-redirects','axios','sharp','--json'])]
results=[]
for name,cmd in steps:
 t=time.time()
 with (ev/(name+'.log')).open('w') as log:
  p=subprocess.run(cmd,cwd=f,env=env,stdout=log,stderr=subprocess.STDOUT)
 results.append({'step':name,'exit':p.returncode,'seconds':round(time.time()-t,2)})
 (ev/'results.json').write_text(json.dumps(results,indent=2));print(results[-1],flush=True)
 if name in ['lock-update','redirect-update','install'] and p.returncode: break
