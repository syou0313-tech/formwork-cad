// 主担当の裏取り: 1 人の貼り付け操作で接続枯渇が起きるか（隔離環境 3811/8811 専用・他担当なし）
const { chromium } = require('playwright');
const { execSync } = require('child_process');
const API='http://127.0.0.1:8811', UI='http://127.0.0.1:3811', XFF='198.51.100.47';
if(!/:8811$/.test(API)||!/:3811$/.test(UI)) throw new Error('port guard');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const aborted=()=>{try{return parseInt(execSync(`docker exec fwaudit-db psql -U postgres -d formwork_dev -At -c "select count(*) from pg_stat_activity where datname='formwork_dev' and state like 'idle in transaction%'"`).toString().trim())}catch{return -1}};
const health=async()=>{const t=Date.now();try{const r=await fetch(API+'/api/health',{signal:AbortSignal.timeout(35000)});const j=await r.json();return {ms:Date.now()-t,st:j.status}}catch(e){return {ms:Date.now()-t,st:'timeout'}}};
(async()=>{
  const mode=process.argv[2]||'overlap';
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:'owner-c@audit-c.example.com',password:'Audit-Local-2026!'})});
  const cookieHdr=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(API+p,{method:m,headers:H,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j}};
  const p=(await api('POST','/api/projects',{name:'主担当検証貼付'+mode})).j; const pid=p.id, fid=p.floors[0].id;
  await api('PUT',`/api/projects/${pid}`,{settings:{edge_face_policy:'exclude'}});
  const span=6.0, gap=mode==='overlap'?0:0.6; // overlap=芯々の梁（柱に重なる）/ touch=内法の梁（柱に接するだけ）
  const ms=[]; const xs=[0,6,12,18], ys=[0,6,12];
  xs.forEach((x,i)=>ys.forEach((y,j)=>ms.push({type:'COL',name:`C${i}${j}`,width:0.6,depth:0.6,height:3.0,pos_x:x,pos_y:y,pos_z:1.5})));
  ys.forEach((y,j)=>[0,1,2].forEach(i=>ms.push({type:'GIR',name:`GX${i}${j}`,width:span-gap,depth:0.3,height:0.7,pos_x:xs[i]+3,pos_y:y,pos_z:2.65})));
  xs.forEach((x,i)=>[0,1].forEach(j=>ms.push({type:'GIR',name:`GY${i}${j}`,width:0.3,depth:span-gap,height:0.7,pos_x:x,pos_y:ys[j]+3,pos_z:2.65})));
  for(const m of ms){const r=await api('POST',`/api/floors/${fid}/members`,m);if(r.s!==200)console.log('作成失敗',r.s,JSON.stringify(r.j).slice(0,120));await sleep(1500)}
  console.log('作成',ms.length,'本（1.5 秒間隔）滞留',aborted()); await sleep(60000); console.log('60 秒後 滞留',aborted(),'health',await health());
  const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1920,height:1000},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(cookieHdr.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));
  const page=await ctx.newPage(); const st={}; page.on('response',r=>{const m=r.request().method();if(m==='PUT'&&r.url().includes('/api/members/')){st[r.status()]=(st[r.status()]||0)+1}});
  await page.goto(UI+'/projects/'+pid,{waitUntil:'networkidle',timeout:60000}); await page.waitForTimeout(4000);
  const cells=page.locator('[data-editable-cell]');
  const vals=await cells.evaluateAll(els=>els.map(e=>e.innerText)); console.log('表示セル',vals.length,vals.slice(0,5));
  for(const round of [1,2,3]){
    const value=round===1?'3.1':round===2?'3.2':'3.3';
    const text=Array(ms.length).fill(value).join('\n');
    await cells.nth(3).click(); await page.waitForTimeout(800);
    const t0=Date.now();
    await page.evaluate((text)=>{const dt=new DataTransfer();dt.setData('text/plain',text);const el=document.activeElement;el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))},text);
    let maxA=0,worst=0,stopAt=null;
    for(let i=0;i<30;i++){await sleep(3000);const a=aborted();maxA=Math.max(maxA,a);const h=await health();worst=Math.max(worst,h.ms);if(h.ms>5000&&!stopAt){stopAt=Math.round((Date.now()-t0)/1000);console.log(`  ${stopAt} 秒時点で稼働確認 ${h.ms}ms ${h.st} 滞留 ${a}`)};if(h.ms>=25000)break;}
    console.log(`貼付 ${round} 回目（${ms.length} 行・値 ${value}）: PUT 集計`,JSON.stringify(st),'滞留の最大',maxA,'稼働確認の最悪',worst,'ms');
    console.log('  通知',(await page.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.slice(0,50)).slice(0,4));
    if(worst>=25000){console.log('全停止を検知'); break;}
    await sleep(30000);
  }
  await b.close();
  const after=await health(); console.log('終了時 health',after,'滞留',aborted());
})().catch(e=>{console.error('FAILED',e.message.split('\n').slice(0,4).join(' / '));process.exit(1)});
