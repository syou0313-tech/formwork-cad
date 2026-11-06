// B-4 の実画面の確認（隔離環境 3821/8821 専用）。監査の v16・v17c と反証担当の atk1 s2 の条件を PATCH で測り直す。
// 使い方: PLAYWRIGHT_BROWSERS_PATH=... NODE_PATH=frontend/node_modules node b4_ui.cjs [幅]  期待値はすべて手書き
const { chromium } = require('playwright');
const API='http://127.0.0.1:8821', UI='http://127.0.0.1:3821', XFF='198.51.100.68', ORG='g';
if(!/:8821$/.test(API)||!/:3821$/.test(UI)) throw new Error('port guard');
const WIDTH=+(process.argv[2]||1920);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const fails=[]; const ok=(c,l,x)=>{console.log((c?'OK ':'NG ')+l,x===undefined?'':JSON.stringify(x).slice(0,300)); if(!c) fails.push(l);};
let H,cookieHdr;
const api=async(m,p,b)=>{const r=await fetch(API+p,{method:m,headers:H,body:b===undefined?undefined:JSON.stringify(b)});let j=null;try{j=await r.json()}catch{};return {s:r.status,j}};
const members=async pid=>(await api('GET',`/api/projects/${pid}`)).j.floors.flatMap(f=>f.members);
const gir=(i,extra={})=>({type:'GIR',name:`R${String(i).padStart(3,'0')}`,width:6,depth:0.3,height:0.7,pos_x:i*20,pos_y:0,pos_z:2.65,...extra});
async function mk(label,specs){const p=(await api('POST','/api/projects',{name:'B-4 '+label})).j;const fid=p.floors[0].id;const list=[];for(const s of specs){const r=await api('POST',`/api/floors/${fid}/members`,s);if(r.s!==200)throw new Error('作成 '+r.s+JSON.stringify(r.j).slice(0,200));list.push(r.j.id);}return {pid:p.id,fid,list};}
async function newPage(b){const ctx=await b.newContext({viewport:{width:WIDTH,height:900},locale:'ja-JP',extraHTTPHeaders:{'X-Forwarded-For':XFF}});await ctx.addCookies(cookieHdr.map(c=>{const i=c.indexOf('=');return {name:c.slice(0,i),value:c.slice(i+1),domain:'127.0.0.1',path:'/'}}));const page=await ctx.newPage();const mon={patch:[],put:[],other:[],errors:[],resp:[]};
  page.on('pageerror',e=>mon.errors.push(e.message.slice(0,300)));
  page.on('request',r=>{const me=r.method(),u=r.url();if(!u.includes('/api/')||['GET','HEAD','OPTIONS'].includes(me))return;if(/\/api\/members\//.test(u)&&me==='PUT')mon.put.push(u);else if(me==='PATCH'&&/\/members/.test(u))mon.patch.push({u,body:r.postDataJSON()});else mon.other.push(me+' '+u.replace(UI,''))});
  page.on('response',r=>{const me=r.request().method();if(me==='PATCH'&&/\/members/.test(r.url()))mon.resp.push(r.status())});
  return {page,ctx,mon};}
async function open(page,pid,wide){await page.goto(`${UI}/projects/${pid}`,{waitUntil:'networkidle',timeout:60000});await page.waitForSelector('.spreadsheet-body');await sleep(800);if(wide){await page.getByRole('button',{name:/表を広げる/}).click();await sleep(400);}}
const COL={name:0,width:1,depth:2,height:3,pos_x:4,pos_y:5,pos_z:6};
const cell=(page,id,col)=>page.locator(`[data-ss-row][data-row-id="${id}"]`).locator('[data-editable-cell]').nth(COL[col]);
const toasts=page=>page.locator('[data-sonner-toast]').allInnerTexts().then(a=>a.map(s=>s.replace(/\s+/g,' ').slice(0,90)));
const quiet=async(mon,ms=6000)=>{const t=Date.now();while(Date.now()-t<ms&&mon.resp.length<mon.patch.length)await sleep(40);await sleep(120)};
const finish=(mon,label)=>{ok(mon.errors.length===0,`${label}: page error 0`,mon.errors);ok(mon.put.length===0,`${label}: PUT 0 件`,mon.put.length);const bad=mon.resp.filter(s=>s!==200);ok(bad.length===0,`${label}: 全要求 200（${mon.resp.length} 件）`,bad);};

(async()=>{
  const lr=await fetch(API+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-Forwarded-For':XFF},body:JSON.stringify({email:`owner-${ORG}@audit-${ORG}.example.com`,password:'Audit-Local-2026!'})});
  cookieHdr=lr.headers.getSetCookie().map(c=>c.split(';')[0]);H={'Content-Type':'application/json','X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')};
  const b=await chromium.launch();

  // 反証担当の atk1 s2 と同じ条件: 同じ行を Tab で続けて入力 24 組（修正前は 24 組中 3 組が拒否）
  {const P=await mk('同じ行を Tab',Array.from({length:30},(_,i)=>gir(i)));const {page,mon,ctx}=await newPage(b);await open(page,P.pid,true);let bad=0;
   for(const delay of [0,30,80,150]) for(let k=0;k<6;k++){const i=k+(delay===0?0:delay===30?6:delay===80?12:18);const id=P.list[i];
     await cell(page,id,'width').scrollIntoViewIfNeeded();await cell(page,id,'width').click();const w=(1+i/10).toFixed(1),d=(0.4+i/100).toFixed(2),h=(0.5+i/100).toFixed(2);
     await page.keyboard.type(w,{delay});await page.keyboard.press('Tab');await page.keyboard.type(d,{delay});await page.keyboard.press('Tab');await page.keyboard.type(h,{delay});await page.keyboard.press('Enter');await quiet(mon);
     const m=(await members(P.pid)).find(x=>x.id===id);const good=m.width===+w&&m.depth===+d&&m.height===+h;if(!good){bad++;console.log('  不一致',{delay,i,api:[m.width,m.depth,m.height],want:[w,d,h],t:await toasts(page)});}await page.keyboard.press('Escape');}
   ok(bad===0,'同じ行を Tab 24 組が全部打った値で保存',{bad});finish(mon,'同じ行を Tab');await ctx.close();}

  // v17c: 連続編集（幅→奥行を間隔なし）で 422 が出ない
  {const P=await mk('連続編集',[{type:'GIR',name:'G2',width:6,height:0.7,depth:0.3,pos_x:10,pos_y:5,pos_z:0}]);const {page,mon,ctx}=await newPage(b);await open(page,P.pid);
   await cell(page,P.list[0],'width').click();await page.keyboard.type('5.9',{delay:50});await page.keyboard.press('Enter');await quiet(mon,1500);
   await cell(page,P.list[0],'depth').click();await page.keyboard.type('0.35',{delay:50});await page.keyboard.press('Enter');await quiet(mon);
   const m=(await members(P.pid))[0];ok(m.width===5.9&&m.depth===0.35,'幅→奥行の連続編集が両方残る',[m.width,m.depth]);
   // 手計算: x 10±2.95、y 5±0.175
   const nums=m.geometry.match(/-?\d+(\.\d+)?/g).map(Number);const xs=nums.filter((_,i)=>i%2===0),ys=nums.filter((_,i)=>i%2===1);const near=(a,b)=>Math.abs(a-b)<1e-9;ok(near(Math.min(...xs),7.05)&&near(Math.max(...xs),12.95)&&near(Math.min(...ys),4.825)&&near(Math.max(...ys),5.175),'輪郭が新しい寸法の矩形',{xs:[Math.min(...xs),Math.max(...xs)],ys:[Math.min(...ys),Math.max(...ys)]});
   finish(mon,'連続編集');await ctx.close();}

  // v16: 本物の ＋追加ボタンの行へ 幅→奥→高
  {const P=await mk('＋追加',[gir(0)]);const {page,mon,ctx}=await newPage(b);await open(page,P.pid);
   await page.click('button:has-text("＋追加")');await page.waitForFunction(()=>Array.from(document.querySelectorAll('[data-ss-row]')).length>=2,null,{timeout:10000});await sleep(500);
   const all=await members(P.pid);const added=all.find(x=>x.id!==P.list[0]);ok(added&&added.width===0,'＋追加は寸法なし',added&&{w:added.width,name:added.name});
   await expectText(cell(page,added.id,'width'),'未入力');
   await cell(page,added.id,'width').click();await page.keyboard.type('0.6',{delay:25});await page.keyboard.press('Tab');await page.keyboard.type('0.7',{delay:25});await page.keyboard.press('Tab');await page.keyboard.type('3.2',{delay:25});await page.keyboard.press('Enter');
   const t0=Date.now();let m;while(Date.now()-t0<10000){m=(await members(P.pid)).find(x=>x.id===added.id);if(m.height===3.2)break;await sleep(100);}
   ok(m.width===0.6&&m.depth===0.7&&m.height===3.2,'＋追加の行へ Tab で 3 寸法',[m.width,m.depth,m.height]);const nt=await toasts(page);ok(!nt.some(s=>/保存できません|入力内容|一致/.test(s)),'拒否の通知なし',nt);
   finish(mon,'＋追加');await ctx.close();}

  // グループ編集: 同名 6 本が 1 回の要求で全部保存（System Error なし）
  {const P=await mk('グループ',Array.from({length:6},(_,i)=>gir(i,{name:'S6'})).concat([gir(9,{name:'T1'})]));const {page,mon,ctx}=await newPage(b);await open(page,P.pid,true);
   await page.getByLabel('名前でグループ化').check();await sleep(200);const row=page.locator('[data-ss-row]',{hasText:'S6'});await row.locator('[data-editable-cell]').nth(1).click();await page.keyboard.type('0.45',{delay:30});await page.keyboard.press('Enter');await quiet(mon);await sleep(300);
   const ms=await members(P.pid);ok(ms.filter(x=>x.name==='S6').every(x=>x.width===0.45),'同名 6 本がすべて 0.45');ok(ms.find(x=>x.name==='T1').width===6,'別名は不変');ok(mon.patch.length===1&&mon.patch[0].body.items.length===6,'1 回の要求に 6 本',{requests:mon.patch.length});
   const nt=await toasts(page);ok(!nt.some(s=>/System Error/.test(s)),'System Error なし',nt);finish(mon,'グループ');await ctx.close();}

  // 一括編集のモーダル
  {const P=await mk('一括編集',Array.from({length:3},(_,i)=>gir(i)));const {page,mon,ctx}=await newPage(b);await open(page,P.pid,true);
   await page.getByRole('button',{name:'全て選択'}).click();await sleep(200);await page.getByRole('button',{name:/一括編集/}).click();await sleep(200);
   await page.getByPlaceholder('変更しない').first().fill('2.5');await page.locator('.fixed.inset-0').filter({has:page.getByPlaceholder('変更しない')}).locator('select').first().selectOption('EXPOSED');await page.getByRole('button',{name:'適用',exact:true}).click();await quiet(mon);await sleep(300);
   const ms=await members(P.pid);ok(ms.every(x=>x.width===2.5&&x.formwork_type==='EXPOSED'),'3 本とも幅 2.5・打放',ms.map(x=>[x.width,x.formwork_type]));ok(mon.patch.length===1&&mon.other.length===0,'寸法と区分が 1 回の要求',{requests:mon.patch.length,other:mon.other});
   const before=mon.patch.length;await page.locator('body').click({position:{x:2,y:2}});await page.keyboard.press('Control+z');await sleep(200);await quiet(mon);const ms2=await members(P.pid);ok(ms2.every(x=>x.width===6&&x.formwork_type==='NORMAL')&&mon.patch.length===before+1,'Ctrl+Z 1 回で 3 本とも戻る',ms2.map(x=>[x.width,x.formwork_type]));finish(mon,'一括編集');await ctx.close();}

  // 図面を削除した後の部材の編集（source_drawing_id=null・頁と枠が残る）
  {const P=await mk('図面削除',[gir(0)]);const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M/wHwAEBgIApD5fRAAAAABJRU5ErkJggg==','base64');
   const fd=new FormData();fd.append('file',new Blob([png],{type:'image/png'}),'plan.png');const up=await fetch(`${API}/api/projects/${P.pid}/drawings`,{method:'POST',headers:{'X-Forwarded-For':XFF,Cookie:cookieHdr.join('; ')},body:fd});const dr=await up.json().catch(()=>null);
   console.log('図面の登録',up.status);
   if(up.status<300&&dr&&dr.id){const set=await api('PATCH',`/api/members/${P.list[0]}`,{changes:{source_drawing_id:dr.id,source_page:1,source_bbox:[0.1,0.1,0.2,0.2]},expected:{source_drawing_id:null,source_page:null,source_bbox:null}});ok(set.s===200,'出所を設定',set.s);
     const del=await api('DELETE',`/api/projects/${P.pid}/drawings/${dr.id}`);console.log('図面の削除',del.s);
     const after=(await members(P.pid))[0];console.log('削除後の出所',{d:after.source_drawing_id,p:after.source_page,b:after.source_bbox});
     const {page,mon,ctx}=await newPage(b);await open(page,P.pid);await cell(page,P.list[0],'width').click();await page.keyboard.type('5.5',{delay:30});await page.keyboard.press('Enter');await quiet(mon);const m=(await members(P.pid))[0];ok(m.width===5.5,'図面の削除後も編集できる',m.width);ok(!('source_page' in mon.patch[0].body.changes),'出所を送らない',mon.patch[0].body.changes);finish(mon,'図面削除');await ctx.close();}
   else ok(false,'図面を登録できず未確認',{status:up.status,body:JSON.stringify(dr).slice(0,200)});}

  console.log('失敗',fails.length,fails);await b.close();process.exit(fails.length?1:0);
  async function expectText(loc,text){const t=await loc.innerText();ok(t===text,`表示が「${text}」`,t);}
})().catch(e=>{console.error('FAILED',e.stack.slice(0,900));console.log(fails);process.exit(1)});
