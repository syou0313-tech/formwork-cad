// 第 4 項の実画面確認（隔離環境 3821 だけ・組織 e）。使い方: node browser.cjs 1366 900
const { chromium } = require('playwright');
const UI='http://127.0.0.1:3821', XFF='198.51.100.74', PW='Audit-Local-2026!', DIR=__dirname;
const W=+(process.argv[2]||1366), H=+(process.argv[3]||900);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const BAD=/\[object Object\]|System Error|Request failed|Field required|Input should|Rate limit|Internal Server Error|Network Error/;
const results=[], pageErrors=[];
const ok=(name,cond,info='')=>{results.push({name,ok:!!cond});console.log(`${cond?'合格':'不合格'} ${name}${info?' | '+info:''}`)};
const toasts=async p=>(await p.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.replace(/\s+/g,' ').trim()).filter(Boolean);
const shot=(p,n)=>p.screenshot({path:`${DIR}/shot-${n}-${W}.png`});
const noScroll=p=>p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth);
(async()=>{
  const lr=await fetch(UI+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:'owner-e@audit-e.example.com',password:PW})});
  if(lr.status!==200) throw new Error('login '+lr.status);
  const raw=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H2={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:raw.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(UI+p,{method:m,headers:H2,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j}};
  const recalc=async pid=>{const a=await api('POST',`/api/projects/${pid}/calculation/recalc`);if(a.s!==202)throw new Error('recalc '+a.s);for(let i=0;i<120;i++){const t=await api('GET',`/api/spatial-calc/tasks/${a.j.task_id}`);if(['COMPLETED','FAILED'].includes(t.j.status))return t.j.status;await sleep(1000)}throw new Error('timeout')};
  const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:W,height:H},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(raw.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));
  const page=await ctx.newPage();
  page.on('dialog',d=>d.dismiss().catch(()=>{}));
  page.on('pageerror',e=>pageErrors.push(e.message.slice(0,200)));
  const p0=(await api('POST','/api/projects',{name:`第4項 画面 ${W}-${Date.now()%100000}`})).j; const pid=p0.id, fid=p0.floors[0].id;
  const made=await api('POST',`/api/floors/${fid}/members/bulk`,[
    {type:'COL',name:'C1',width:.6,depth:.6,height:3,pos_x:0,pos_y:0,pos_z:1.5},
    {type:'STR',name:'ST1',width:1.2,depth:3,height:1.75,pos_x:20,pos_y:0,pos_z:.875,properties:{riser:175}},
    {type:'FGB',name:'FG1',width:4,depth:.4,height:.8,pos_x:40,pos_y:0,pos_z:.4},
  ]);
  if(made.s!==200) throw new Error('bulk '+made.s+JSON.stringify(made.j));
  const id=n=>made.j.find(m=>m.name===n).id;
  await sleep(3000); await recalc(pid);
  const open=async()=>{await page.goto(`${UI}/projects/${pid}`,{waitUntil:'networkidle',timeout:60000});await sleep(800)};
  const select=async n=>{await page.locator('[data-ss-row]',{hasText:n}).first().click({position:{x:8,y:8}});await sleep(600)};
  await open();

  // 準備チェックに小口の選択が無い
  await page.getByTitle('積算準備の状態（クリックで詳細）').click(); await sleep(500);
  const chip=await page.locator('text=積算準備チェック').locator('xpath=ancestor::div[2]').innerText();
  ok('準備チェックに小口の選択が無い',!chip.includes('小口')&&await page.getByRole('button',{name:'この現場では拾う'}).count()===0);
  await shot(page,'readiness');
  await page.keyboard.press('Escape'); await sleep(200);

  // 階段の段数不足
  await select('ST1');
  const alert=page.getByRole('alert').filter({hasText:'入力不足'});
  ok('階段の段数不足が「入力不足」と出る',await alert.first().isVisible().catch(()=>false),await alert.first().innerText().catch(()=>''));
  ok('不足の項目を名指しする',(await alert.first().innerText().catch(()=>'')).includes('段数、踏面'));
  await shot(page,'stair-missing');

  // 基礎梁の底面の指定
  await select('FG1');
  const bottom=page.getByLabel('基礎梁の底面型枠');
  ok('基礎梁に底面の指定が出る',await bottom.isVisible().catch(()=>false));
  ok('既定は計上しない',await bottom.inputValue().catch(()=>'')==='default');
  const before=(await api('GET',`/api/members/${id('FG1')}`)).j;
  ok('既定の数量は側面と空いた両端だけ（7.04㎡）',before.formwork_area_sfcgal===7.04,String(before.formwork_area_sfcgal));
  await bottom.selectOption('include'); await sleep(1200);
  const saved=(await api('GET',`/api/members/${id('FG1')}`)).j;
  ok('計上するが保存される',saved.bottom_face_policy==='include',String(saved.bottom_face_policy));
  await shot(page,'fgb-bottom');
  await recalc(pid);
  const after=(await api('GET',`/api/members/${id('FG1')}`)).j;
  ok('指定すると底面を足す（8.64㎡）',after.formwork_area_sfcgal===8.64,String(after.formwork_area_sfcgal));

  // 寸法を変えた直後のロックは理由つきで断られる
  await api('PATCH',`/api/members/${id('C1')}`,{changes:{height:4,pos_z:2},expected:{height:3,pos_z:1.5}});
  await open(); await select('C1');
  await page.getByTitle('編集をロック').click(); await sleep(1200);
  const refused=(await toasts(page)).join(' / ');
  ok('寸法を変えた直後のロックは理由つきで断られる',refused.includes('再計算してからロック'),refused);
  const stillOpen=(await api('GET',`/api/members/${id('C1')}`)).j;
  ok('ロックされていない',stillOpen.is_locked===false);
  await shot(page,'lock-refused');

  // 積算の後はロックできる
  await recalc(pid); await open(); await select('C1');
  await page.getByTitle('編集をロック').click(); await sleep(1200);
  const okToast=(await toasts(page)).join(' / ');
  ok('積算の後はロックできる',okToast.includes('ロックしました'),okToast);
  const locked=(await api('GET',`/api/members/${id('C1')}`)).j;
  ok('ロックが保存され数量は新しい寸法（9.60㎡）',locked.is_locked===true&&locked.formwork_area_sfcgal===9.6,`${locked.is_locked} ${locked.formwork_area_sfcgal}`);
  const detail=(await api('GET',`/api/projects/${pid}`)).j;
  ok('ロックだけでは要再計算にならない',detail.calculation_stale_at==null,String(detail.calculation_stale_at));
  await shot(page,'locked');

  const text=await page.locator('body').innerText();
  ok('生の英語の失敗文が出ない',!BAD.test(text));
  ok('横のはみ出しなし',await noScroll(page));
  ok('page error 0',pageErrors.length===0,pageErrors.join(' | '));
  await b.close();
  const failed=results.filter(r=>!r.ok);
  console.log(`=== ${W}×${H} 合格 ${results.length-failed.length} / ${results.length}`);
  process.exit(failed.length?1:0);
})().catch(e=>{console.error(e);process.exit(2)});
