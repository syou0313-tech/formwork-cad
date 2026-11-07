// 読取確認の画面を実際のブラウザで操作し、操作回数を数える。接続先は隔離環境だけ
const {chromium}=require('playwright');
const [pid,fid,mode,out]=process.argv.slice(2);
const FIELD={a:0,b:1,h:2,top:3,x:4,y:5};
let ops=0; const log=[];
const count=(what)=>{ops++;log.push(`${ops}. ${what}`);};
(async()=>{
 const b=await chromium.launch();
 const c=await b.newContext({viewport:{width:1366,height:900},extraHTTPHeaders:{'X-Forwarded-For':'198.51.100.'+(160+(Date.now()%60))}}); const p=await c.newPage();
 const errs=[]; p.on('pageerror',e=>errs.push(e.message));
 await p.goto('http://127.0.0.1:3821/login'); await p.fill('input[type=email]','owner-c@audit-c.example.com'); await p.fill('input[type=password]','Audit-Local-2026!'); await p.click('button[type=submit]'); await p.waitForTimeout(2500);
 await p.goto(`http://127.0.0.1:3821/projects/${pid}/review`); await p.waitForTimeout(6000);
 const members=async()=>p.evaluate(async f=>(await (await fetch(`/api/floors/${f}/members`)).json()).members,fid);
 const flags=async()=>p.evaluate(async f=>(await (await fetch(`/api/floors/${f}/reading-review`)).json()),fid);
 const childId=async(name,x,y)=>{const ms=await members();const hit=ms.filter(m=>m.name===name&&!m.is_deleted).sort((q,r)=>Math.hypot(q.pos_x-x,q.pos_y-y)-Math.hypot(r.pos_x-x,r.pos_y-y))[0];return 'm:'+hit.id;};
 const setCell=async(rowId,field,value)=>{const tr=p.locator(`tr[data-review-row="${rowId}"]`);const input=tr.locator('td[data-ss-cell]').nth(FIELD[field]).locator('[data-editable-cell]');await input.click();await p.keyboard.type(String(value));await p.keyboard.press('Enter');count(`${rowId} ${field}=${value}`);await p.waitForTimeout(700);};
 const expand=async(name)=>{await p.getByRole('button',{name:`${name} を部材ごとに分ける`}).first().click();count(`${name} を分ける`);await p.waitForTimeout(300);};
 const fill=async()=>{await p.getByRole('button',{name:'入れる',exact:true}).first().click();count('同じ種類へ入れる');await p.waitForTimeout(900);};
 const status=async()=>p.locator('header [role=status]').innerText();
 const clickBulk=async(re)=>{const btn=p.locator('header button',{hasText:re});if(await btn.isEnabled()){await btn.click();count(await btn.innerText());await p.waitForTimeout(1800);}};
 console.log('開いた時',await status());
 const first=await flags(); const names=Object.fromEntries((await members()).map(m=>[m.id,m.name]));
 const by={};for(const[k,v]of Object.entries(first.flags))for(const f of v)if(f.severity!=='info')(by[names[k]]=by[names[k]]||new Set()).add(f.code+':'+f.message);
 console.log('検査が出した部材',JSON.stringify(Object.fromEntries(Object.entries(by).map(([k,v])=>[k,[...v]])),null,0).slice(0,2600));
 console.log('読み落とし',first.missing_symbols.map(s=>s.symbol+'@'+s.x+','+s.y).join(' '));
 await p.screenshot({path:`${out}/${mode}-open.png`});
 if(mode==='errors'){
  await setCell('g:COL|C1','a',1.015); await setCell('g:COL|C1','b',1.015);
  await setCell('g:FGB|FB3','b',4.25);
  await setCell('g:FGB|FB2','a',0.3); await setCell('g:FGB|FB2','h',2.0);
  await expand('FCG3'); await setCell(await childId('FCG3',0.725,13.15),'b',1.45);
  await expand('FG3'); await setCell(await childId('FG3',-0.3675,3.675),'h',2.55);
  await expand('F1'); await setCell(await childId('F1',0.125,6.94),'h',2.4);
  console.log('誤りを直すまでの操作',ops); await p.screenshot({path:`${out}/${mode}-fixed.png`});
 }
 if(mode==='dropped'){
  for(const name of ['F1','FG2','C4']){const btn=p.getByRole('region',{name:'読み落としの候補'}).getByRole('button',{name:`＋ ${name}`}).first();await btn.click();count(`${name} を追加`);await p.waitForTimeout(1500);}
  await expand('F1');const f1=await childId('F1',-7.4,13.5);
  const added=async n=>{const ms=await members();return ms.filter(m=>m.name===n&&!m.ai_extracted).map(m=>'m:'+m.id)[0];};
  const nf=await added('F1'); await setCell(nf,'x',-7.975); await setCell(nf,'y',13.36);
  const ngId=await added('FG2'); const ng='g:FGB|FG2'; await setCell(ng,'a',0.915); await setCell(ng,'h',2.6); await setCell(ng,'top',0.05); await setCell(ng,'b',5.6);
  await p.waitForTimeout(600); const row=p.locator(`tr[data-review-row="${ng}"]`); const ms=await members(); const g=ms.find(m=>'m:'+m.id===ngId); if((g.width||0)>(g.depth||0)){await row.getByRole('button',{name:/向きを変える/}).click();count('FG2 の向き');await p.waitForTimeout(800);}
  await setCell(ng,'x',-7.4825); await setCell(ng,'y',10.15);
  await expand('C4'); const nc=await added('C4'); await setCell(nc,'a',1.015); await setCell(nc,'b',1.035); await setCell(nc,'x',-7.5325); await setCell(nc,'y',19.2875);
  console.log('読み落としを直すまでの操作',ops);
 }
 const before=ops;
 await clickBulk(/問題のない/); await clickBulk(/注意の/);
 console.log('読めた部材の確認までの操作',ops-before,await status());
 const entryStart=ops;
 const after=await members(); const col=after.find(m=>m.type==='COL'); const colRow='g:COL|'+col.name;
 const colRows=[...new Set(after.filter(m=>m.type==='COL').map(m=>m.name))];
 const anyGroup=await p.locator(`tr[data-review-row="${colRow}"]`).count()?colRow:'g:COL|C1';
 await setCell(anyGroup,'h',0.35); await fill(); await setCell(anyGroup,'top',0); await fill();
 await expand('B2'); await setCell(await childId('B2',-2.6,16.325),'h',0.74); await setCell(await childId('B2',-2.6,16.325),'top',0.09);
 await setCell('g:PIT|釜場','top',-2.4);
 console.log('図面に無い値の入力までの操作',ops-entryStart,await status());
 await clickBulk(/問題のない/); await clickBulk(/注意の/);
 await p.locator('header button',{hasText:'積算を実行'}).click(); count('積算を実行');
 await p.waitForFunction(()=>[...document.querySelectorAll('header button')].some(x=>/積算中/.test(x.textContent)),{timeout:15000,polling:200}).catch(()=>{});
 const t0=Date.now(); await p.waitForFunction(()=>![...document.querySelectorAll('header button')].some(x=>/積算中/.test(x.textContent)),{timeout:300000,polling:1000}).catch(()=>console.log('積算が終わらない'));
 console.log('積算の時間(秒)',Math.round((Date.now()-t0)/1000));
 await p.waitForTimeout(4000);
 await p.waitForFunction(()=>!/更新しています/.test(document.querySelector('header span.tabular-nums').textContent),{timeout:280000,polling:1000}).catch(()=>console.log('更新が終わらない'));
 console.log('見出しの数量',await p.locator('header span.tabular-nums').innerText());
 await p.screenshot({path:`${out}/${mode}-done.png`});
 console.log('最後',await status(),'総操作',ops,'画面エラー',errs.length,errs.slice(0,2));
 console.log(log.join(' | ').slice(0,1600));
 await b.close();
})().catch(e=>{console.error('失敗',e.message.slice(0,500),'操作',ops,log.slice(-4));process.exit(1)});
