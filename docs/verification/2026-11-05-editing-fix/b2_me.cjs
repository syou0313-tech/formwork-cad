// 主担当の確認: B-2（隔離環境 3821/8821 専用・合成データのみ）。使い方: node b2_me.cjs 1366 900
const { chromium } = require('playwright');
const API='http://127.0.0.1:8821', UI='http://127.0.0.1:3821', PW='Audit-Local-2026!';
const W=+(process.argv[2]||1366), H=+(process.argv[3]||900), BASE=W===1366?110:150;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const BAD=/\[object Object\]|System Error|Request failed|Field required|Input should|Internal Server Error|Network Error|Not Found|psycopg|Traceback|undefined/;
let fails=0, passed=0, xffN=0; const pageErrors=[]; const writes=[];
const ok=(name,cond,info='')=>{ if(cond) passed++; else fails++; console.log(`${cond?'合格':'不合格'} ${name}${info?' | '+info:''}`); };
const nextXff=()=>`198.51.100.${BASE+(xffN++)}`;
async function session(email){
  const xff=nextXff();
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':xff},body:JSON.stringify({email,password:PW})});
  if(lr.status!==200) throw new Error('login '+email+' '+lr.status);
  const raw=lr.headers.getSetCookie().map(c=>c.split(';')[0]);
  const hdr={'Content-Type':'application/json','X-Forwarded-For':xff,Cookie:raw.join('; ')};
  const api=async(m,p,b)=>{const r=await fetch(API+p,{method:m,headers:hdr,body:b?JSON.stringify(b):undefined});let j;try{j=await r.json()}catch{j=null};return {s:r.status,j,h:r.headers}};
  return {raw,api,hdr,cookies:raw.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}})};
}
async function newPage(b,sess){
  const ctx=await b.newContext({viewport:{width:W,height:H},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':nextXff()}});
  if(sess) await ctx.addCookies(sess.cookies);
  const page=await ctx.newPage();
  page.dialogs=[]; page.outside=[];
  page.on('dialog',d=>{page.dialogs.push(d.message());d.dismiss().catch(()=>{})});
  page.on('pageerror',e=>pageErrors.push(e.message.slice(0,200)));
  page.on('request',r=>{const u=r.url();if(!u.startsWith(UI)&&!u.startsWith(API)&&!u.startsWith('data:')&&!u.startsWith('blob:')&&!u.includes('fonts.g'))page.outside.push(u)});
  page.on('response',r=>{const m=r.request().method();if(!['GET','HEAD','OPTIONS'].includes(m))writes.push(`${m} ${new URL(r.url()).pathname} ${r.status()}`)});
  return {ctx,page};
}
const toasts=async page=>(await page.locator('[data-sonner-toast]').allInnerTexts().catch(()=>[])).map(s=>s.replace(/\s+/g,' ').trim()).filter(Boolean);
async function settle(page,ms=7000){const t=Date.now();while(Date.now()-t<ms){if((await toasts(page)).length)break;await sleep(120)}await sleep(1200);return toasts(page)}
const clean=list=>list.every(s=>!BAD.test(s));
async function login(page,email,password=PW){await page.locator('#email').fill(email);await page.locator('#password').fill(password);await page.locator('button[type=submit]').click()}
async function makeProject(api,name,n=2){const p=(await api('POST','/api/projects',{name})).j;const fid=p.floors[0].id;const ids=[];for(let i=0;i<n;i++){const m=await api('POST',`/api/floors/${fid}/members`,{type:'COL',name:`C${i}`,width:0.6,depth:0.6,height:3.0,pos_x:i*6,pos_y:0,pos_z:1.5});ids.push(m.j.id)}return {pid:p.id,fid,ids}}
const firstEditable=async(page)=>{const c=page.locator('[data-editable-cell]');await c.first().waitFor({timeout:30000});return c};
async function editCellTo(page,value,idx=3){
  const c=await firstEditable(page); await c.nth(idx).dblclick(); await sleep(250);
  await page.keyboard.press('Control+A'); await page.keyboard.type(value); await page.keyboard.press('Tab'); }
(async()=>{
  const b=await chromium.launch();
  const owner=await session('owner-c@audit-c.example.com');
  const admin=await session('admin-c@audit-c.example.com');
  const member=await session('member-c@audit-c.example.com');
  const prj=await makeProject(owner.api,`B2確認${W}`);
  console.log(`=== 画面幅 ${W}×${H} project ${prj.pid}`);

  // A. 戻り先（危険な形は 1 件も外へ出ない）
  const attacks=[['javascript:alert(1)','/projects'],['JaVaScRiPt:alert(1)','/projects'],['data:text/html,x','/projects'],['//example.com','/projects'],['///example.com','/projects'],['////example.com','/projects'],['https://example.com','/projects'],['/\\example.com','/projects'],['\\\\example.com','/projects'],['/\t/example.com','/projects'],['/\n/example.com','/projects'],['/.//example.com','/projects'],['/..//example.com','/projects'],['/a/..//example.com','/projects'],['/login','/projects'],['/settings/users','/settings/users'],[`/projects/${prj.pid}?x=1#y`,`/projects/${prj.pid}?x=1#y`]];
  for(const [raw,want] of attacks){
    const {ctx,page}=await newPage(b);
    await page.goto(`${UI}/login?redirect=${encodeURIComponent(raw)}`,{waitUntil:'domcontentloaded'});
    for(let attempt=0;attempt<3;attempt++){
      await login(page,'owner-c@audit-c.example.com');
      await page.waitForURL(u=>!u.pathname.startsWith('/login'),{timeout:6000}).catch(()=>{});
      if(!new URL(page.url()).pathname.startsWith('/login')) break;
      const text=await page.locator('body').innerText();
      if(!text.includes('1 分ほど待って')) break;
      console.log('  （ログイン画面経由は回数制限を共有するので 62 秒待つ）'); await sleep(62000);
    }
    await sleep(600);
    const u=new URL(page.url()); const got=u.pathname+u.search+u.hash;
    ok(`戻り先 ${JSON.stringify(raw)}`,u.origin===UI&&got===want&&page.dialogs.length===0&&page.outside.length===0,got);
    await ctx.close();
  }

  // B. 招待
  const stamp=Date.now();const mail=s=>`b2-${W}-${stamp}-${s}@invite.example.com`;
  { const r=await admin.api('POST','/api/invitations',{email:mail('a-owner'),role:'owner'}); ok('管理者→所有者の招待は 403',r.s===403,JSON.stringify(r.j).slice(0,100));
    const t=await admin.api('POST','/api/invitations',{email:'owner-d@audit-d.example.com',role:'owner',allow_transfer:true}); ok('管理者→所有者の転籍招待も 403',t.s===403,String(t.s));
    const up=await admin.api('POST','/api/invitations',{email:mail('a-owner2'),role:'OWNER'}); ok('表記を変えても所有者を与えられない',up.s===403||up.s===400,String(up.s));
    const aa=await admin.api('POST','/api/invitations',{email:mail('a-admin'),role:'admin'}); ok('管理者→管理者は可',aa.s===200||aa.s===201,String(aa.s));
    const oo=await owner.api('POST','/api/invitations',{email:mail('o-owner'),role:'owner'}); ok('所有者→所有者は可',oo.s===200||oo.s===201,String(oo.s));
    const m=await member.api('POST','/api/invitations',{email:mail('m-viewer'),role:'viewer'}); ok('担当者は招待できない',m.s===403,String(m.s));
    const la=await admin.api('GET','/api/invitations'); ok('管理者の一覧に所有者招待は出ない',la.s===200&&la.j.every(i=>i.role!=='owner'),`${la.j.length} 件`);
    const lo=await owner.api('GET','/api/invitations'); ok('所有者の一覧には出る',lo.s===200&&lo.j.some(i=>i.role==='owner'));
    for(const [who,sess,expectOwner] of [['管理者',admin,false],['所有者',owner,true]]){
      const {ctx,page}=await newPage(b,sess);
      await page.goto(UI+'/settings/users',{waitUntil:'networkidle'}); await sleep(800);
      await page.getByRole('button',{name:'+ 新規招待'}).click(); await sleep(500);
      const opts=await page.locator('select option').allInnerTexts();
      ok(`${who}の招待画面の選択肢`,opts.includes('オーナー')===expectOwner&&opts.includes('管理者'),opts.join('/'));
      if(expectOwner){ await page.locator('select').first().selectOption('owner'); await sleep(200); ok('所有者を選ぶと警告',(await page.locator('body').innerText()).includes('オーナーは招待後に画面から外せません')); }
      await ctx.close();
    }
    const token=(oo.j&&oo.j.invitation_link||'').toString().split('/').pop();
    if(token){ const {ctx,page}=await newPage(b); await page.goto(`${UI}/invite/${token}`,{waitUntil:'networkidle'}); await sleep(600);
      const t=await page.locator('body').innerText(); const hrefs=await page.locator('a[href="/terms"],a[href="/privacy"]').count();
      ok('招待画面に規約の同意文とリンク',t.includes('に同意したものとします')&&hrefs===2,`リンク ${hrefs}`); await ctx.close(); }
    else ok('招待のトークンを取得',false,JSON.stringify(oo.j).slice(0,120));
  }

  // C. 規約の公開
  { const {ctx,page}=await newPage(b);
    for(const path of ['/terms','/privacy']){const r=await page.goto(UI+path,{waitUntil:'domcontentloaded'});ok(`未ログインで ${path}`,r.status()===200&&new URL(page.url()).pathname===path)}
    await page.goto(UI+`/projects/${prj.pid}`,{waitUntil:'domcontentloaded'}); ok('未ログインの案件はログインへ',new URL(page.url()).pathname==='/login',page.url());
    await ctx.close(); }

  // D. デモ用モック
  { const hdr={...owner.hdr}; delete hdr['Content-Type'];
    const fd=new FormData(); fd.append('file',new Blob(['%PDF-1.4 dummy'],{type:'application/pdf'}),'dummy.pdf');
    const used=`/api/projects/${prj.pid}/floors/${prj.fid}/import/ai?use_mock=true`;
    const r=await fetch(API+used,{method:'POST',headers:hdr,body:fd}); const code=r.status; const bodyText=await r.text();
    ok('use_mock は 403',code===403&&bodyText.includes('デモ用の解析はこの環境では使えません'),`${code}`);
    const before=(await owner.api('GET',`/api/floors/${prj.fid}/members`)).j.members.length;
    ok('部材は増えていない',before===2,`${before} 本`);
    const {ctx,page}=await newPage(b,owner);
    await page.goto(`${UI}/projects/${prj.pid}`,{waitUntil:'networkidle'}); await firstEditable(page); await sleep(800);
    const n=await page.locator('#useMock').count(); ok('画面にデモ用の入力なし（案件画面）',n===0);
    await ctx.close(); }

  // E. エラー通知
  { const {ctx,page}=await newPage(b,owner);
    const startWrites=writes.length;
    await page.goto(`${UI}/projects/${prj.pid}`,{waitUntil:'networkidle'}); await firstEditable(page); await sleep(1500);
    ok('開くだけで書込なし',writes.length===startWrites,writes.slice(startWrites).join(','));
    // 422（送信本文を壊して実サーバーの応答を受ける）
    await page.route('**/api/members/*',async route=>{const req=route.request();if(req.method()!=='PUT')return route.continue();const body=JSON.parse(req.postData());body.width='abc';await route.continue({postData:JSON.stringify(body)})});
    const pasteCell=async v=>{const c=await firstEditable(page);await c.nth(3).click();await sleep(400);await page.evaluate(t=>{const dt=new DataTransfer();dt.setData('text/plain',t);document.activeElement.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))},v)};
    await pasteCell('0.7'); let t=await settle(page);
    ok('422 は日本語 1 件',t.length===1&&t[0].includes('入力内容を確認してください')&&clean(t),JSON.stringify(t));
    await page.unroute('**/api/members/*'); await sleep(5200);
    // 通信断
    await page.route('**/api/members/*',route=>route.request().method()==='PUT'?route.abort():route.continue());
    await pasteCell('0.71'); t=await settle(page);
    ok('通信断は日本語 1 件',t.length===1&&t[0].includes('サーバーに接続できません')&&clean(t),JSON.stringify(t));
    await page.unroute('**/api/members/*'); await sleep(5200);
    // 503（稼働確認）
    await page.route('**/api/health',route=>route.fulfill({status:503,contentType:'application/json',body:'{"status":"unhealthy"}'}));
    await page.goto(UI+'/',{waitUntil:'networkidle'}); await sleep(1500);
    t=await toasts(page); const bodyText=await page.locator('body').innerText();
    ok('稼働確認の 503 は通知なしで「未接続」',t.length===0&&bodyText.includes('未接続'),JSON.stringify(t));
    await page.unroute('**/api/health');
    await ctx.close(); }
  { const {ctx,page}=await newPage(b,owner);
    await page.goto(`${UI}/projects/${prj.pid}`,{waitUntil:'networkidle'}); await firstEditable(page); await sleep(1000);
    page.removeAllListeners('dialog'); page.on('dialog',d=>d.accept().catch(()=>{}));
    await page.route('**/api/spatial-calc/nudge*',route=>route.fulfill({status:500,contentType:'application/json',body:'{"detail":"boom psycopg host"}'}));
    await page.locator('summary[aria-label="その他の操作"]').click(); await sleep(300);
    await page.locator('button[title^="通り芯に吸着"]').click(); await sleep(600);
    const t=await settle(page,4000);
    ok('補正の失敗で「補正中...」が残らず 1 件',t.length===1&&!t.join('').includes('補正中')&&clean(t),JSON.stringify(t));
    await ctx.close(); }
  // 401
  { const {ctx,page}=await newPage(b,owner);
    await page.goto(`${UI}/projects/${prj.pid}`,{waitUntil:'networkidle'}); await firstEditable(page); await sleep(1000);
    await ctx.clearCookies();
    await editCellTo(page,'0.73'); await sleep(800); const t=await toasts(page);
    ok('401 は案内 1 件',t.length===1&&t[0].includes('セッションが切れました'),JSON.stringify(t));
    await page.waitForURL(u=>u.pathname==='/login',{timeout:10000}).catch(()=>{});
    const u=new URL(page.url()); ok('ログインへ移動し戻り先を保持',u.pathname==='/login'&&u.searchParams.get('redirect')===`/projects/${prj.pid}`,page.url());
    await login(page,'owner-c@audit-c.example.com'); await page.waitForURL(v=>v.pathname===`/projects/${prj.pid}`,{timeout:15000}).catch(()=>{});
    ok('ログイン後に元の案件へ',new URL(page.url()).pathname===`/projects/${prj.pid}`,page.url());
    await firstEditable(page); ok('案件の表が描かれる',true);
    await ctx.close(); }
  // ログイン失敗の理由
  { const {ctx,page}=await newPage(b);
    await page.goto(UI+'/login',{waitUntil:'domcontentloaded'});
    await login(page,'owner-c@audit-c.example.com','wrong-password'); await sleep(900);
    let text=await page.locator('body').innerText(); const toastN=(await toasts(page)).length;
    ok('ログイン失敗の理由が画面に出る',text.includes('メールアドレスまたはパスワードが正しくありません')&&!BAD.test(text)&&toastN===0);
    for(let i=0;i<11;i++){await page.locator('#password').fill('wrong-'+i);await page.locator('button[type=submit]').click();await sleep(250)}
    await sleep(800); text=await page.locator('body').innerText();
    ok('回数制限は日本語で案内',text.includes('1 分ほど待って')&&!BAD.test(text),text.split('\n').filter(s=>s.includes('待って')).join('/'));
    await ctx.close(); }
  // 取込: 頁判定の確認が失敗し続けても手動選択へ進める
  { const {ctx,page}=await newPage(b,owner);
    const drawing={id:'11111111-1111-4111-8111-111111111111',filename:'確認用.pdf',page_count:2,size_bytes:2048,mime_type:'application/pdf'};
    await page.route(`**/api/projects/${prj.pid}/drawings`,route=>route.request().method()==='GET'?route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({drawings:[drawing]})}):route.continue());
    await page.route('**/classify-pages*',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({task_id:'22222222-2222-4222-8222-222222222222'})}));
    await page.route('**/api/spatial-calc/tasks/22222222-*',route=>route.abort());
    await page.goto(`${UI}/projects/${prj.pid}`,{waitUntil:'networkidle'}); await firstEditable(page); await sleep(800);
    await page.getByRole('button',{name:'図面ファイル取込を開く（JWW・PDF・画像・DXF）'}).first().click(); await sleep(900);
    const pick=page.getByText('確認用.pdf').first();
    if(await pick.count()){
      await pick.click(); await page.getByText('選択した図面の頁を判定する →').click();
      await sleep(1500); const during=await page.getByText('実行内容の確認 →').isDisabled();
      const t0=Date.now(); let warned=[]; while(Date.now()-t0<30000){warned=(await toasts(page)).filter(s=>s.includes('手動で選択'));if(warned.length)break;await sleep(300)}
      const after=await page.getByText('実行内容の確認 →').isEnabled();
      ok('頁判定の確認が続けて失敗すると案内して先へ進める',during&&warned.length===1&&after,`${Math.round((Date.now()-t0)/1000)} 秒 ${JSON.stringify(warned)}`);
    } else ok('取込画面を開く',false,'確認用.pdf が見えない');
    await ctx.close(); }

  // F. API の統一形式
  { const r=await fetch(API+'/api/no-such-route',{headers:owner.hdr}); const j=await r.json(); ok('経路なしの 404 は統一形式',r.status===404&&j.error&&j.error.code==='NOT_FOUND');
    const d=await fetch(API+'/api/health',{method:'DELETE',headers:owner.hdr}); const k=await d.json(); ok('405 の code',d.status===405&&k.error.code==='METHOD_NOT_ALLOWED',k.error.code);
    const secret='my-secret-'+W; const v=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':nextXff()},body:JSON.stringify({email:123,password:secret})}); const vt=await v.text(); ok('422 に入力値を返さない',v.status===422&&!vt.includes(secret)&&vt.includes('入力内容を確認してください'),vt.slice(0,120)); }

  await b.close();
  const unintended=writes.filter(w=>!/\/api\/auth\/(login|refresh|logout)|\/api\/members\/|\/api\/invitations/.test(w)&&!/classify-pages|nudge|snap/.test(w));
  console.log('書込の内訳',JSON.stringify(writes.reduce((a,w)=>{const k=w.replace(/[0-9a-f-]{36}/g,'{id}');a[k]=(a[k]||0)+1;return a},{})));
  ok('想定外の書込なし',unintended.length===0,unintended.slice(0,5).join(','));
  ok('page error 0',pageErrors.length===0,pageErrors.slice(0,3).join(' / '));
  console.log(`結果 ${W}×${H}: 合格 ${passed} 不合格 ${fails}`);
  process.exit(fails?1:0);
})().catch(e=>{console.error('FAILED',e.message.split('\n').slice(0,5).join(' / '));process.exit(2)});
