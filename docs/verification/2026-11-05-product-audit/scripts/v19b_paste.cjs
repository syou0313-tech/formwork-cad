const { chromium } = require('playwright');
const { execSync } = require('child_process');
const API='http://127.0.0.1:8811', UI='http://127.0.0.1:3811', XFF='198.51.100.47';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const aborted=()=>{try{return parseInt(execSync(`docker exec fwaudit-db psql -U postgres -d formwork_dev -At -c "select count(*) from pg_stat_activity where datname='formwork_dev' and state like 'idle in transaction%'"`).toString().trim())}catch{return -1}};
const health=async()=>{const t=Date.now();try{const r=await fetch(API+'/api/health',{signal:AbortSignal.timeout(35000)});const j=await r.json();return {ms:Date.now()-t,st:j.status}}catch(e){return {ms:Date.now()-t,st:'timeout'}}};
(async()=>{
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:'owner-c@audit-c.example.com',password:'Audit-Local-2026!'})});
  const cookieHdr=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')};
  const api=async(m,p)=>{const r=await fetch(API+p,{method:m,headers:H});return r.json()};
  const list=await api('GET','/api/projects'); const pr=(list.projects||list).find(x=>x.name==='主担当検証貼付'+(process.argv[2]||'overlap')); const pid=pr.id;
  const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1920,height:1000},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(cookieHdr.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));
  const page=await ctx.newPage(); const st={}; page.on('response',r=>{if(r.request().method()==='PUT'&&r.url().includes('/api/members/')){st[r.status()]=(st[r.status()]||0)+1}});
  await page.goto(UI+'/projects/'+pid,{waitUntil:'networkidle',timeout:60000}); await page.waitForTimeout(4000);
  const cells=page.locator('[data-editable-cell]');
  console.log('開始時 滞留',aborted());
  for(let round=4;round<=10;round++){
    const value=(3+round/10).toFixed(1); const text=Array(29).fill(value).join('\n');
    await cells.nth(3).click(); await page.waitForTimeout(800);
    const t0=Date.now(); await page.evaluate((text)=>{const dt=new DataTransfer();dt.setData('text/plain',text);document.activeElement.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))},text);
    let maxA=0,worst=0;
    for(let i=0;i<12;i++){await sleep(3000);maxA=Math.max(maxA,aborted());const h=await health();worst=Math.max(worst,h.ms);if(h.ms>=25000)break;}
    console.log(`貼付 ${round} 回目 経過${Math.round((Date.now()-t0)/1000)}秒: PUT`,JSON.stringify(st),'滞留の最大',maxA,'稼働確認の最悪',worst,'ms');
    if(worst>=25000){console.log('全停止を検知 時刻',new Date().toISOString());console.log('  通知',(await page.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.slice(0,60)).slice(0,4));break;}
    await sleep(15000);
  }
  await b.close();
  console.log('終了時 health',await health(),'滞留',aborted());
})().catch(e=>{console.error('FAILED',e.message.split('\n').slice(0,4).join(' / '));process.exit(1)});
