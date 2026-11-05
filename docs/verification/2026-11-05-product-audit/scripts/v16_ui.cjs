// 主担当の裏取り: 表のセル入力（隔離環境 3811/8811 専用）
const { chromium } = require('playwright');
const API='http://127.0.0.1:8811', UI='http://127.0.0.1:3811', XFF='198.51.100.39';
if(!/:8811$/.test(API)||!/:3811$/.test(UI)) throw new Error('port guard');
(async()=>{
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:'owner-c@audit-c.example.com',password:'Audit-Local-2026!'})});
  const cookieHdr=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(API+p,{method:m,headers:H,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j}};
  const p=(await api('POST','/api/projects',{name:'主担当検証セル入力'})).j; const pid=p.id, fid=p.floors[0].id;
  const mk=async(n)=>(await api('POST',`/api/floors/${fid}/members`,{type:'COL',name:n,width:0.6,height:3.0,depth:0.6})).j;
  const m1=await mk('A1'); const m2=await mk('A2'); const m3=await mk('A3');
  const get=async(id)=>{const g=(await api('GET',`/api/projects/${pid}`)).j;return g.floors[0].members.find(x=>x.id===id)};
  await new Promise(r=>setTimeout(r,5000));
  const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1920,height:900},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(cookieHdr.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));
  const page=await ctx.newPage(); const writes=[];
  page.on('response',async r=>{if(['PUT','POST','PATCH','DELETE'].includes(r.request().method())&&r.url().includes('/api/')){let t='';try{t=(await r.text()).slice(0,120)}catch{};writes.push(r.status()+' '+r.request().method()+' '+r.url().replace(UI,'').slice(0,50)+(r.status()>=400?' '+t:''))}});
  await page.goto(UI+'/projects/'+pid,{waitUntil:'networkidle'}); await page.waitForTimeout(4000);
  const cells=page.locator('[data-editable-cell]');
  const vals=await cells.evaluateAll(els=>els.map(e=>e.innerText)); console.log('編集可能セル数',vals.length,'先頭',vals.slice(0,10));
  // 行内の位置: 名称の次の並びを探す
  const idx=async(name,off)=>{const v=await cells.evaluateAll(els=>els.map(e=>e.innerText));const i=v.indexOf(name);return i+off};
  const off=(()=>{const i=vals.indexOf('A1');return vals.slice(i,i+6)})(); console.log('A1 行の先頭6セル',off);
  const wOff=off.findIndex((v,i)=>i>0&&String(v).startsWith('0.6'));
  const hOff=off.findIndex(v=>String(v)==='3'||String(v).startsWith('3'));
  console.log('幅の位置',wOff,'高さの位置',hOff);
  const cases=[['A1','クリック→打鍵 3.5 (Tab)','3.5',180,'click','Tab'],['A2','クリック→打鍵 1.2 (Enter)','1.2',220,'click','Enter'],['A3','F2→打鍵 2.5 (Tab)','2.5',180,'f2','Tab']];
  for(const [name,label,txt,delay,how,end] of cases){
    const c=cells.nth(await idx(name,wOff));
    await c.click();
    if(how==='f2'){await page.keyboard.press('F2');await page.waitForTimeout(100);await page.keyboard.press('Control+A');}
    await page.keyboard.type(txt,{delay});
    const shown=await page.evaluate(()=>document.activeElement&&document.activeElement.value);
    await page.keyboard.press(end); await page.waitForTimeout(1500);
    const id={A1:m1.id,A2:m2.id,A3:m3.id}[name];
    console.log(label,'| 入力欄の表示',shown,'| 保存された幅',(await get(id)).width);
  }
  console.log('書込',writes.splice(0));
  await page.reload({waitUntil:'networkidle'}); await page.waitForTimeout(3500);
  // 続けて直す: 幅→奥行
  const vals2=await cells.evaluateAll(els=>els.map(e=>e.innerText)); const i1=vals2.indexOf('A3');
  await cells.nth(i1+wOff).click(); await page.keyboard.press('F2'); await page.keyboard.press('Control+A'); await page.keyboard.type('0.7',{delay:150}); await page.keyboard.press('Tab'); await page.waitForTimeout(1500);
  console.log('1 回目（幅）',writes.splice(0));
  await page.keyboard.press('F2'); await page.keyboard.press('Control+A'); await page.keyboard.type('0.8',{delay:150}); await page.keyboard.press('Tab'); await page.waitForTimeout(1500);
  console.log('2 回目（奥行）',writes.splice(0));
  const m=await get(m3.id); console.log('保存値 幅',m.width,'奥',m.depth);
  console.log('表示された通知',(await page.locator('[data-sonner-toast]').allInnerTexts()).map(s=>s.slice(0,70)));
  // ＋追加
  await page.reload({waitUntil:'networkidle'}); await page.waitForTimeout(3500);
  await page.click('button:has-text("＋追加")'); await page.waitForTimeout(1500); console.log('＋追加',writes.splice(0));
  const g=(await api('GET',`/api/projects/${pid}`)).j; const added=g.floors[0].members.filter(x=>![m1.id,m2.id,m3.id].includes(x.id)); console.log('追加された部材',added.map(x=>({name:x.name,type:x.type,w:x.width,d:x.depth,h:x.height})));
  const vals3=await cells.evaluateAll(els=>els.map(e=>e.innerText)); const nm=added[0]&&added[0].name; const i3=vals3.indexOf(nm); console.log('追加行の位置',i3);
  if(i3>=0){await cells.nth(i3+wOff).click();await page.keyboard.press('F2');await page.keyboard.press('Control+A');await page.keyboard.type('0.6',{delay:150});await page.keyboard.press('Tab');await page.waitForTimeout(1500);console.log('追加行の幅入力',writes.splice(0));console.log('通知',(await page.locator('[data-sonner-toast]').allInnerTexts()).map(s=>s.slice(0,70)));}
  // 削除→取り消し
  await page.reload({waitUntil:'networkidle'}); await page.waitForTimeout(3500);
  const vals4=await cells.evaluateAll(els=>els.map(e=>e.innerText)); const i4=vals4.indexOf('A2');
  await cells.nth(i4).click(); await page.waitForTimeout(300);
  const before=(await api('GET',`/api/projects/${pid}`)).j.floors[0].members.length;
  page.once('dialog',d=>d.accept());
  await page.locator('button:has-text("件削除")').first().click(); await page.waitForTimeout(1200);
  const conf=page.locator('button:has-text("削除")').last(); console.log('削除ボタン数',await page.locator('button:has-text("削除")').count());
  console.log('削除後の書込',writes.splice(0)); await page.waitForTimeout(800);
  const afterDel=(await api('GET',`/api/projects/${pid}`)).j.floors[0].members.filter(x=>!x.is_deleted).length; console.log('削除前',before,'削除後（API）',afterDel);
  const undo=page.locator('button[title*="元に戻す"]'); console.log('取り消しボタン有効',await undo.isEnabled());
  if(await undo.isEnabled()){await undo.click();await page.waitForTimeout(2000);console.log('取り消し後の書込',writes.splice(0));console.log('通知',(await page.locator('[data-sonner-toast]').allInnerTexts()).map(s=>s.slice(0,70)));console.log('画面の A2',(await cells.evaluateAll(els=>els.map(e=>e.innerText))).includes('A2'));console.log('API の部材',(await api('GET',`/api/projects/${pid}`)).j.floors[0].members.filter(x=>!x.is_deleted).map(x=>x.name));await page.reload({waitUntil:'networkidle'});await page.waitForTimeout(3000);console.log('再読込後の画面に A2',(await cells.evaluateAll(els=>els.map(e=>e.innerText))).includes('A2'));}
  await b.close();
})().catch(e=>{console.error('FAILED',e.message.split('\n').slice(0,4).join(' / '));process.exit(1)});
