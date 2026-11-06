// 第 3 項の実画面確認（隔離環境 3821 だけ・組織 e）。使い方: node browser.cjs 1366 900
const { chromium } = require('playwright');
const fs=require('fs');
const UI='http://127.0.0.1:3821', XFF='198.51.100.70', PW='Audit-Local-2026!', DIR=__dirname;
const W=+(process.argv[2]||1366), H=+(process.argv[3]||900);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const BAD=/\[object Object\]|System Error|Request failed|Field required|Input should|Rate limit|Internal Server Error|Network Error/;
const results=[], pageErrors=[], writes=[];
const ok=(name,cond,info='')=>{results.push({name,ok:!!cond});console.log(`${cond?'合格':'不合格'} ${name}${info?' | '+info:''}`)};
async function session(email){
  const lr=await fetch(UI+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email,password:PW})});
  if(lr.status!==200) throw new Error('login '+lr.status);
  const raw=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const H2={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:raw.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(UI+p,{method:m,headers:H2,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j}};
  return {raw,api,cookies:raw.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}})};
}
async function newPage(b,s){
  const ctx=await b.newContext({viewport:{width:W,height:H},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});
  await ctx.addCookies(s.cookies);
  const page=await ctx.newPage();
  page.on('dialog',d=>d.dismiss().catch(()=>{}));
  page.on('pageerror',e=>pageErrors.push(e.message.slice(0,200)));
  page.on('response',r=>{const m=r.request().method();if(!['GET','HEAD','OPTIONS'].includes(m))writes.push(`${m} ${new URL(r.url()).pathname} ${r.status()}`)});
  return {ctx,page};
}
const toasts=async p=>(await p.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.replace(/\s+/g,' ').trim()).filter(Boolean);
const shot=(p,n)=>p.screenshot({path:`${DIR}/shot-${n}-${W}.png`});
const noScroll=p=>p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth);
const open=async(p,id)=>{await p.goto(`${UI}/projects/${id}`,{waitUntil:'networkidle',timeout:60000});await sleep(600)};
async function recalc(api,pid){
  const a=await api('POST',`/api/projects/${pid}/calculation/recalc`);
  if(a.s!==202) throw new Error('recalc '+a.s+JSON.stringify(a.j));
  const tid=a.j.task_id;
  for(let i=0;i<120;i++){const t=await api('GET',`/api/spatial-calc/tasks/${tid}`);if(['COMPLETED','FAILED'].includes(t.j.status))return t.j.status;await sleep(1000)}
  throw new Error('recalc timeout');
}
(async()=>{
  const b=await chromium.launch();
  const owner=await session('owner-e@audit-e.example.com');
  const api=owner.api; const stamp=`${W}-${Date.now()%100000}`;
  console.log(`=== 画面幅 ${W}×${H}`);

  // 3. 空の階への貼り付け
  { const p0=(await api('POST','/api/projects',{name:`第3項 貼付 ${stamp}`})).j; const fid=p0.floors[0].id;
    const {ctx,page}=await newPage(b,owner); await open(page,p0.id);
    const section=page.getByRole('region',{name:'空の階への貼り付け'});
    ok('空の階に貼り付けの入口が出る',await section.isVisible());
    const before=writes.length;
    await page.getByLabel('貼り付ける表').fill('名称\t幅\t奥行\t高さ\nP1\t0.9\t\t3.3\nP2\tabc\t1\t3');
    await sleep(200);
    ok('不正な行は行番号と理由が出る',(await page.getByRole('alert',{name:'貼り付けの問題'}).innerText()).includes('3行目'));
    const add=page.getByRole('button',{name:/件を追加する/});
    ok('不正な行があると追加できない',await add.isDisabled());
    await page.getByLabel('貼り付ける表').fill('名称\t幅\t奥行\t高さ\tX\tY\nP1\t0.9\t\t3.3\t0\t0\nP2\t0.8\t0.8\t3.3\t6\t0');
    await sleep(200);
    ok('種別を選ぶまで追加できない',await add.isDisabled());
    await page.getByLabel('貼り付ける部材の種別').selectOption('COL');
    ok('確認表に空欄の寸法が未入力と出る',(await page.getByRole('table',{name:'貼り付けた内容の確認'}).innerText()).includes('未入力'));
    ok('確認の間は書込が 0',writes.length===before,writes.slice(before).join(','));
    ok('横のはみ出しなし（貼り付け）',await noScroll(page));
    await shot(page,'paste');
    await add.click(); await page.waitForSelector('[data-editable-cell]',{timeout:15000}); await sleep(800);
    const bulk=writes.slice(before).filter(w=>w.includes('/members/bulk'));
    ok('確定で一括作成を 1 回',bulk.length===1&&bulk[0].endsWith(' 200'),bulk.join(','));
    ok('追加後は表へ移る',!(await section.isVisible().catch(()=>false)));
    const m1=(await api('GET',`/api/floors/${fid}/members`)).j; const rows=m1.members||m1;
    const P1=rows.find(r=>r.name==='P1');
    ok('空欄の寸法は未入力のまま',P1.input_status.missing_fields.join()==='depth',JSON.stringify(P1.input_status.missing_fields));
    // そのまま編集できる（B-3・B-4）
    const beforeEdit=writes.length;
    const cell=page.locator('[data-editable-cell]').filter({hasText:'未入力'}).first();
    await cell.click(); await sleep(300); await page.keyboard.type('1.2'); await page.keyboard.press('Enter'); await sleep(1800);
    const m2=(await api('GET',`/api/floors/${fid}/members`)).j; const P1b=(m2.members||m2).find(r=>r.name==='P1');
    ok('未入力のセルへ入力して保存できる',P1b.depth===1.2&&P1b.input_status.missing_fields.length===0,`奥行=${P1b.depth} ${writes.slice(beforeEdit).join(',')}`);
    await page.keyboard.press('Control+z'); await sleep(1500);
    const m3=(await api('GET',`/api/floors/${fid}/members`)).j; const P1c=(m3.members||m3).find(r=>r.name==='P1');
    ok('取り消しで未入力へ戻る',P1c.input_status.missing_fields.join()==='depth',`奥行=${P1c.depth}`);
    await ctx.close();
    await api('DELETE',`/api/projects/${p0.id}`);
  }

  // 2. AI の状態
  { const p0=(await api('POST','/api/projects',{name:`第3項 AI ${stamp}`})).j;
    const st=await api('GET','/api/ai/status');
    ok('状態の API は未設定を返す',st.s===200&&st.j.reason==='not_configured'&&st.j.available===false,JSON.stringify(st.j));
    const member=await session('member-e@audit-e.example.com');
    const st2=await member.api('GET','/api/ai/status');
    ok('一般の利用者も読める',st2.s===200&&st2.j.reason==='not_configured');
    const {ctx,page}=await newPage(b,owner); await open(page,p0.id);
    await page.getByRole('button',{name:/図面ファイル取込を開く/}).click(); await sleep(800);
    const alert=page.getByRole('alert',{name:'AI の読み取りは使えません'});
    ok('取込の入口で最初から理由が出る',(await alert.innerText()).includes('設定されていません'));
    ok('代わりの手段が出る',/DXF/.test(await alert.innerText())&&/貼り付け/.test(await alert.innerText()));
    await page.locator('input[type=file][accept*=".pdf"][accept*=".dxf"]').first().setInputFiles(`${DIR}/small.pdf`);
    await page.getByText(/全1頁/).first().waitFor({timeout:20000}); await sleep(600);
    const start=page.getByText('選択した図面の頁を判定する →');
    ok('AI を始めるボタンが押せない',await start.isDisabled());
    ok('横のはみ出しなし（取込）',await noScroll(page));
    await shot(page,'ai-wizard');
    await ctx.close();
    const a=await newPage(b,owner); await a.page.goto(UI+'/admin',{waitUntil:'networkidle',timeout:60000}); await sleep(500);
    const tab=a.page.getByRole('button',{name:/AI/}).first(); if(await tab.count()) await tab.click().catch(()=>{}); await sleep(500);
    ok('管理画面は未設定と出す',(await a.page.getByText('○ 未設定').count())>0);
    await shot(a.page,'admin'); await a.ctx.close();
    await api('DELETE',`/api/projects/${p0.id}`);
  }

  // 1. DXF の高さの関門
  { const p0=(await api('POST','/api/projects',{name:`第3項 DXF ${stamp}`})).j; const fid=p0.floors[0].id;
    await api('PUT',`/api/projects/${p0.id}`,{settings:{edge_face_policy:'exclude'}});
    const {ctx,page}=await newPage(b,owner); await open(page,p0.id);
    await page.getByRole('button',{name:/図面ファイル取込を開く/}).click(); await sleep(600);
    await page.locator('input[type=file][accept*=".pdf"][accept*=".dxf"]').first().setInputFiles(`${DIR}/plain.dxf`);
    await page.getByRole('status',{name:'高さが未入力の部材'}).waitFor({timeout:20000}); await sleep(300);
    const t=await toasts(page);
    ok('取込の結果で未入力の件数を伝える',t.some(s=>s.includes('高さが未入力の部材 5 件')),t.join(' / '));
    const banner=page.getByRole('status',{name:'高さが未入力の部材'});
    ok('表の下に案内が出る',(await banner.innerText()).includes('5 件'));
    const list=async()=>{const r=(await api('GET',`/api/floors/${fid}/members`)).j;return r.members||r};
    let rows=await list();
    ok('全部材の高さが未入力',rows.every(r=>r.input_status.missing_fields.join()==='height'&&r.pos_z===0));
    {const n=await page.locator('[data-editable-cell]').filter({hasText:'未入力'}).count();ok('表は未入力と出す',n>=1,`見えている行で ${n} セル`);}
    ok('横のはみ出しなし（DXF）',await noScroll(page));
    await shot(page,'dxf-banner');
    const status0=await recalc(api,p0.id);
    const c0=(await api('GET',`/api/projects/${p0.id}/calculation`)).j;
    ok('積算は確定しない',c0.completion.status==='partial'&&c0.completion.calculated_count===0&&c0.completion.excluded_count===5,`${status0} ${JSON.stringify(c0.completion)} 型枠=${c0.total_formwork_area}`);
    const s0=(await api('GET',`/api/projects/${p0.id}/calculation-scope`)).j;
    ok('承認が止まる',s0.summary.can_approve===false&&s0.issues.some(i=>i.code==='MISSING_REQUIRED_DIMENSIONS'));
    const ap=await api('POST',`/api/projects/${p0.id}/approve`,{safety_factor:1.0,scope_fingerprint:s0.fingerprint});
    ok('承認の要求も拒否される',ap.s>=400&&ap.s<500,`status=${ap.s}`);
    await open(page,p0.id);
    const heights={'柱':'3.2','大梁':'0.7','壁':'2.8','スラブ':'0.15'};
    for(const [label,val] of Object.entries(heights)){
      await page.getByRole('button',{name:new RegExp(`^${label} \\d+ 件の高さをまとめて指定`)}).click(); await sleep(300);
      ok(`${label}: 既定値なしで開く`,(await page.getByText('既定値は入りません').count())>0&&(await page.evaluate(()=>document.activeElement.value))==='');
      if(label==='柱') await shot(page,'dxf-modal');
      await page.keyboard.type(val); await page.getByRole('button',{name:/適用/}).click(); await sleep(1500);
    }
    await sleep(800);
    ok('入れ終えると案内が消える',!(await banner.isVisible().catch(()=>false)));
    const after=await recalc(api,p0.id);
    const c1=(await api('GET',`/api/projects/${p0.id}/calculation`)).j;
    const expect={COL:[6.40,0.768],GIR:[10.20,1.260],WAL:[28.00,2.800],SLB:[20.00,3.000]};
    for(const d of c1.details){const e=expect[d.type];ok(`手計算と一致 ${d.name}`,e&&d.formwork_area===e[0]&&d.concrete_volume===e[1],`面積=${d.formwork_area}（手計算 ${e&&e[0]}） 体積=${d.concrete_volume}（手計算 ${e&&e[1]}）`)}
    ok('合計も確定',c1.completion.excluded_count===0,`${after} ${JSON.stringify(c1.completion)}`);
    rows=await list();
    ok('中心は高さの半分',rows.every(r=>Math.abs(r.pos_z-r.height/2)<1e-9),rows.map(r=>`${r.type}:${r.pos_z}`).join(','));
    await ctx.close();
  }

  // 4. 12.6MB を画面経由で
  { const p0=(await api('POST','/api/projects',{name:`第3項 大容量 ${stamp}`})).j;
    const {ctx,page}=await newPage(b,owner); await open(page,p0.id);
    await page.getByRole('button',{name:/図面ファイル取込を開く/}).click(); await sleep(600);
    const wait=page.waitForResponse(r=>r.url().includes('/drawings')&&r.request().method()==='POST',{timeout:120000});
    const t0=Date.now();
    await page.locator('input[type=file][accept*=".pdf"][accept*=".dxf"]').first().setInputFiles(`${DIR}/p12_6.pdf`);
    const r=await wait;
    ok('12.6MB の PDF を画面経由で保管できる',r.status()===200,`status=${r.status()} ${((Date.now()-t0)/1000).toFixed(1)}秒 経路=${new URL(r.url()).host}`);
    await sleep(500); const tt=await toasts(page);
    ok('失敗の表示が無い',!tt.some(s=>BAD.test(s)),tt.join(' / '));
    await ctx.close();
    await api('DELETE',`/api/projects/${p0.id}`);
  }

  ok('page error 0',pageErrors.length===0,pageErrors.slice(0,3).join(' / '));
  const unexpected=writes.filter(w=>/ (4\d\d|5\d\d)$/.test(w));
  ok('書込の失敗なし',unexpected.length===0,unexpected.slice(0,5).join(','));
  console.log(`書込の内訳: ${[...new Set(writes.map(w=>w.replace(/[0-9a-f-]{36}/g,'*')))].join(' ; ')}`);
  const bad=results.filter(r=>!r.ok).length;
  console.log(`結果: ${results.length-bad}/${results.length}`);
  await b.close();
  process.exit(bad?1:0);
})().catch(e=>{console.error('中断',e);process.exit(2)});
