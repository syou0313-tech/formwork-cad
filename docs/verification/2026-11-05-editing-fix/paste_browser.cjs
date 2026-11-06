// 主担当の確認: 1 人の貼り付けで接続が枯渇しないこと（隔離環境 3821/8821 専用）。監査の v19_paste.cjs と同じ操作を 10 回。
// B-4 から画面の保存は PATCH。一括の要求と、部材への PUT（0 件であるべき）を別に数える。
// 使い方: node paste_browser.cjs overlap|touch 回数 組織の文字 XFF
const { chromium } = require('playwright');
const { execSync } = require('child_process');
const API='http://127.0.0.1:8821', UI='http://127.0.0.1:3821', XFF=process.argv[5]||'198.51.100.48';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const pg=(sql)=>execSync(`docker exec fwfix-db psql -U postgres -d formwork_dev -At -c "${sql}"`).toString().trim();
const stuck=()=>parseInt(pg("select count(*) from pg_stat_activity where datname='formwork_dev' and state like 'idle in transaction%'"));
const health=async()=>{const t=Date.now();try{const r=await fetch(API+'/api/health',{signal:AbortSignal.timeout(35000)});return {ms:Date.now()-t,code:r.status}}catch(e){return {ms:Date.now()-t,code:'timeout'}}};
(async()=>{
  const mode=process.argv[2]||'overlap', ROUNDS=+(process.argv[3]||10), acct=process.argv[4]||'c';
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:`owner-${acct}@audit-${acct}.example.com`,password:'Audit-Local-2026!'})});
  const cookieHdr=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(API+p,{method:m,headers:H,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j}};
  const p=(await api('POST','/api/projects',{name:'主担当確認貼付'+mode})).j; const pid=p.id, fid=p.floors[0].id;
  await api('PUT',`/api/projects/${pid}`,{settings:{edge_face_policy:'exclude'}});
  const span=6.0, gap=mode==='overlap'?0:0.6;
  const ms=[]; const xs=[0,6,12,18], ys=[0,6,12];
  xs.forEach((x,i)=>ys.forEach((y,j)=>ms.push({type:'COL',name:`C${i}${j}`,width:0.6,depth:0.6,height:3.0,pos_x:x,pos_y:y,pos_z:1.5})));
  ys.forEach((y,j)=>[0,1,2].forEach(i=>ms.push({type:'GIR',name:`GX${i}${j}`,width:span-gap,depth:0.3,height:0.7,pos_x:xs[i]+3,pos_y:y,pos_z:2.65})));
  xs.forEach((x,i)=>[0,1].forEach(j=>ms.push({type:'GIR',name:`GY${i}${j}`,width:0.3,depth:span-gap,height:0.7,pos_x:x,pos_y:ys[j]+3,pos_z:2.65})));
  for(const m of ms){const r=await api('POST',`/api/floors/${fid}/members`,m);if(r.s!==200)console.log('作成失敗',r.s,JSON.stringify(r.j).slice(0,120));}
  console.log('作成',ms.length,'本 滞留',stuck(),'health',await health());
  const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1920,height:1000},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(cookieHdr.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));
  const page=await ctx.newPage(); const st={}; const pageErrors=[];
  page.on('pageerror',e=>pageErrors.push(e.message.slice(0,120)));
  const puts=[]; const batchSizes=[];
  page.on('request',r=>{if(r.method()==='PUT'&&r.url().includes('/api/members/'))puts.push(r.url());if(r.method()==='PATCH'&&r.url().includes('/members/batch'))batchSizes.push((r.postDataJSON().items||[]).length)});
  page.on('response',r=>{const m=r.request().method();if(m==='PATCH'&&(r.url().includes('/api/members/')||r.url().includes('/members/batch'))){st[r.status()]=(st[r.status()]||0)+1}});
  await page.goto(UI+'/projects/'+pid,{waitUntil:'networkidle',timeout:60000}); await page.waitForTimeout(3000);
  const cells=page.locator('[data-editable-cell]');
  console.log('表示セル',await cells.count());
  let worstAll=0,maxAll=0;
  for(let round=1;round<=ROUNDS;round++){
    const value=(3.0+round/10).toFixed(1);
    const text=Array(ms.length).fill(value).join('\n');
    await cells.nth(3).click(); await page.waitForTimeout(500);
    const before=JSON.stringify(st);
    await page.evaluate((text)=>{const dt=new DataTransfer();dt.setData('text/plain',text);const el=document.activeElement;el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))},text);
    let maxA=0,worst=0;
    for(let i=0;i<5;i++){await sleep(3000);maxA=Math.max(maxA,stuck());const h=await health();worst=Math.max(worst,h.ms);if(h.code!==200)console.log('  health',h);}
    worstAll=Math.max(worstAll,worst);maxAll=Math.max(maxAll,maxA);
    console.log(`貼付 ${round} 回目（値 ${value}）: PATCH 累計`,JSON.stringify(st),'一括の要求',batchSizes.length,'回（最後の件数',batchSizes[batchSizes.length-1],'）PUT',puts.length,'件','滞留の最大',maxA,'稼働確認の最悪',worst,'ms');
    await sleep(8000);
  }
  console.log('通知',(await page.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.slice(0,60)).slice(0,4));
  await b.close();
  const log=(await health());
  await sleep(5000);
  console.log('全要求の状態',JSON.stringify(st),'部材への PUT',puts.length,'件'); console.log('終了: 滞留',stuck(),'health',log,'全体の滞留の最大',maxAll,'稼働確認の最悪',worstAll,'pageerror',pageErrors.length,pageErrors.slice(0,3));
  const rc=await api('POST',`/api/projects/${pid}/calculation/recalc`); const tid=rc.j.task_id; let t0=Date.now(),s='';
  while(Date.now()-t0<180000){await sleep(2000);const t=await api('GET',`/api/spatial-calc/tasks/${tid}`);s=t.j.status;if(s==='COMPLETED'||s==='FAILED')break;}
  const rep=await api('GET',`/api/projects/${pid}/calculation`);
  console.log('再計算',s,Math.round((Date.now()-t0)/1000)+'秒','completion',JSON.stringify(rep.j.completion),'合計',rep.j.total_formwork_area);
  console.log('project',pid);
})().catch(e=>{console.error('FAILED',e.message.split('\n').slice(0,4).join(' / '));process.exit(1)});
