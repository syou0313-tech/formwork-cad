"""Full frontend checks in a new copy, never touching existing .next or deployed services."""
import hashlib,json,os,pathlib,shutil,signal,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[3]
FRONT=ROOT/"frontend"
OUT=pathlib.Path(__file__).parent
node="/home/syou/.nvm/versions/node/v22.23.4/bin/node"
npm="/home/syou/.nvm/versions/node/v22.23.4/bin/npm"
protected=list((FRONT/"src").rglob("*"))
protected += [p for p in FRONT.iterdir() if p.is_file() and p.name not in (".env",".env.local",".env.production",".env.development")]
def hashes():
 return {str(p.relative_to(FRONT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected if p.is_file()}
before=hashes()
copy=pathlib.Path(tempfile.mkdtemp(prefix="formwork-independent-ui-"))
shutil.copytree(FRONT/"src",copy/"src")
if (FRONT/"public").is_dir():shutil.copytree(FRONT/"public",copy/"public")
for name in ("package.json","package-lock.json","tsconfig.json","next-env.d.ts","next.config.mjs","tailwind.config.js","postcss.config.js",".eslintrc.json","vitest.config.ts"):
 if (FRONT/name).exists():shutil.copy2(FRONT/name,copy/name)
(copy/"node_modules").symlink_to(FRONT/"node_modules",target_is_directory=True)
env={**os.environ,"NEXT_TELEMETRY_DISABLED":"1","PATH":str(pathlib.Path(node).parent)+":"+os.environ["PATH"]}
checks=[]
def run(name,command,timeout=180):
 start=time.monotonic()
 with (OUT/("aggregate-"+name+"-output.txt")).open("w") as log:
  process=subprocess.Popen(command,cwd=copy,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  timed_out=False
  try:code=process.wait(timeout=timeout)
  except subprocess.TimeoutExpired:
   timed_out=True
   os.killpg(process.pid,signal.SIGTERM)
   try:code=process.wait(timeout=10)
   except subprocess.TimeoutExpired:
    os.killpg(process.pid,signal.SIGKILL);code=process.wait()
 result={"name":name,"exit_code":code,"timed_out":timed_out,"seconds":round(time.monotonic()-start,2),"command":command}
 checks.append(result);print(json.dumps(result),flush=True)
run("typegen",[node,str(copy/"node_modules/next/dist/bin/next"),"typegen"])
run("typecheck",[node,str(copy/"node_modules/typescript/bin/tsc"),"--noEmit","--incremental","false"])
run("lint",[npm,"run","lint"])
run("build",[npm,"run","build"],240)
after=hashes()
result={"copy":str(copy),"checks":checks,"original_frontend_unchanged":before==after,"hashes_before":before,"hashes_after":after,"limits":["Check copy omits environment secrets and reuses installed node_modules; no package install.","No changes to existing .next, original source or deployed service."]}
(OUT/"frontend-aggregate-verification.json").write_text(json.dumps(result,indent=2)+"\n")
print(json.dumps({"original_frontend_unchanged":result["original_frontend_unchanged"],"copy":str(copy)}),flush=True)
