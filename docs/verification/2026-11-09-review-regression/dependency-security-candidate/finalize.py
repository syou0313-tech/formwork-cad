import pathlib,json,os,time,subprocess,shutil,hashlib,difflib
r=pathlib.Path(__file__).parent; ev=r/'evidence'; f=r/'frontend'; repo=pathlib.Path('/home/syou/Projects/formwork-cad')
while not (ev/'tree.log').exists() or len(json.loads((ev/'results.json').read_text()))<10:time.sleep(5)
shutil.copytree(ev,r/'first-run-evidence')
a=json.loads((repo/'frontend/package-lock.json').read_text()); b=json.loads((f/'package-lock.json').read_text()); normalized=[]
for k,v in b['packages'].items():
 old=a['packages'].get(k,{})
 if old.get('version')==v.get('version') and 'libc' in old and 'libc' not in v:v['libc']=old['libc'];normalized.append(k)
(f/'package-lock.json').write_text(json.dumps(b,indent=2)+'\n');(ev/'normalization.json').write_text(json.dumps({'restored_unchanged_package_libc_metadata':normalized},indent=2))
env=os.environ.copy();env['PATH']='/home/syou/.nvm/versions/node/v22.23.4/bin:'+env['PATH'];env['NEXT_TELEMETRY_DISABLED']='1';env['npm_config_cache']=str(r/'npm-cache')
steps=[('install',['npm','ci','--ignore-scripts','--no-audit','--no-fund']),('typegen',['node','node_modules/next/dist/bin/next','typegen']),('tsc',['node','node_modules/typescript/bin/tsc','--noEmit']),('lint',['npm','run','lint']),('suite',['npm','test','--','--run']),('build',['npm','run','build']),('audit',['npm','audit','--omit=dev','--json']),('tree',['npm','ls','next','eslint-config-next','follow-redirects','axios','sharp','--json'])]
results=[]
for name,cmd in steps:
 t=time.time()
 with (ev/('final-'+name+'.log')).open('w') as log:p=subprocess.run(cmd,cwd=f,env=env,stdout=log,stderr=subprocess.STDOUT)
 results.append({'step':name,'exit':p.returncode,'seconds':round(time.time()-t,2)});(ev/'final-results.json').write_text(json.dumps(results,indent=2))
 if name=='install' and p.returncode:break
before=json.loads((ev/'original-source-hashes.json').read_text());after={str(p.relative_to(repo)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (repo/'frontend').rglob('*') if p.is_file() and not p.is_symlink() and 'node_modules' not in p.parts and '.next' not in p.parts};(ev/'source-preservation.json').write_text(json.dumps({'changed':[k for k in before if before[k]!=after.get(k)],'new':[k for k in after if k not in before],'files_checked':len(before)},indent=2))
for n in ['package.json','package-lock.json']:
 shutil.copy2(f/n,ev/(n+'.candidate'))
 (ev/(n+'.patch')).write_text(''.join(difflib.unified_diff((repo/'frontend'/n).read_text().splitlines(True),(f/n).read_text().splitlines(True),fromfile='a/frontend/'+n,tofile='b/frontend/'+n)))
b=json.loads((f/'package-lock.json').read_text());(ev/'lock-changes.json').write_text(json.dumps([{'path':k,'old':a['packages'].get(k,{}).get('version'),'new':b['packages'].get(k,{}).get('version'),'fields':[v for v in set(a['packages'].get(k,{}))|set(b['packages'].get(k,{})) if a['packages'].get(k,{}).get(v)!=b['packages'].get(k,{}).get(v)]} for k in sorted(set(a['packages'])|set(b['packages'])) if a['packages'].get(k)!=b['packages'].get(k)],indent=2))
print('DONE',flush=True)
