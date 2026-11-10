"""Test actual Next route gates only in previously built isolated copy."""
import json,os,pathlib,signal,socket,subprocess,time,urllib.request,urllib.error
OUT=pathlib.Path(__file__).parent
copy=pathlib.Path(json.loads((OUT/"frontend-aggregate-verification.json").read_text())["copy"])
node="/home/syou/.nvm/versions/node/v22.23.4/bin/node"
checks=[]
for name,mode,flag,expected in [("production-opt-in","start","1",404),("development-default","dev","",404),("development-opt-in","dev","1",200)]:
 with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
 env={**os.environ,"NEXT_TELEMETRY_DISABLED":"1","FORMWORK_INDEPENDENT_REVIEW_PREVIEW":flag,"BACKEND_INTERNAL_URL":"http://127.0.0.1:1","PATH":str(pathlib.Path(node).parent)+":"+os.environ["PATH"]}
 env.pop("NODE_ENV",None)
 with (OUT/("next-route-"+name+"-output.txt")).open("w") as log:
  process=subprocess.Popen([node,str(copy/"node_modules/next/dist/bin/next"),mode,"--hostname","127.0.0.1","--port",str(port)],cwd=copy,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  try:
   deadline=time.monotonic()+100
   while True:
    try:
     request=urllib.request.Request("http://127.0.0.1:"+str(port)+"/dev/independent-review",headers={"Cookie":"access_token=synthetic-local-gate-test"})
     try:
      with urllib.request.urlopen(request,timeout=30) as response:status=response.status;body=response.read().decode()
     except urllib.error.HTTPError as error:status=error.code;body=error.read().decode()
     break
    except (urllib.error.URLError,TimeoutError):
     if process.poll() is not None or time.monotonic()>deadline:raise
     time.sleep(.4)
   assert status==expected,(name,status,expected)
   contains_demo="開発用・合成デモ" in body
   assert contains_demo==(expected==200),(name,contains_demo)
   checks.append({"case":name,"status":status,"demo_visible":contains_demo,"hostname":"127.0.0.1","source":"isolated-copy","only_request":"/dev/independent-review"})
  finally:
   if process.poll() is None:
    os.killpg(process.pid,signal.SIGTERM)
    try:process.wait(timeout=10)
    except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
   checks[-1:]=[{**item,"own_process_stopped":process.poll() is not None} for item in checks[-1:]]
(OUT/"next-route-gate-verification.json").write_text(json.dumps({"passed":True,"checks":checks,"limits":["Synthetic local middleware cookie only; no real authentication or backend request.","HTTP response check, not full CAD workflow.","No existing dev/public ports or deployed services used."]},indent=2)+"\n")
print(json.dumps({"passed":True,"cases":len(checks)}))
