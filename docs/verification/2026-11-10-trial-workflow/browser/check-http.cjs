/* Real product preparation UI + real API client -> isolated HTTP/Redis/Celery/DB.
   Only provider transport is synthetic. Private cookie is never put into evidence. */
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict'), http = require('http'), crypto = require('crypto');
const { pathToFileURL } = require('url');
const { execFileSync } = require('child_process');
const root = path.resolve(__dirname, '../../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const state = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fixture = JSON.parse(fs.readFileSync(state.fixture_path, 'utf8'));
const backend = new URL(process.argv[3] || state.api_url);
const transportFile = path.join(state.workspace, 'proof', 'requests.jsonl');
const transportRecords = () => fs.existsSync(transportFile) ? fs.readFileSync(transportFile, 'utf8').trim().split('\n').filter(Boolean).map(line=>JSON.parse(line)) : [];
const transportBefore = transportRecords().length;
assert(['127.0.0.1', 'localhost'].includes(backend.hostname) || /^192\.168\.\d+\.\d+$/.test(backend.hostname));
assert.equal(state.internal_network, true);
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'formwork-trial-http-browser-'));
const h = path.join(work, 'harness'), snapshot = path.join(work, 'src'), out = path.join(work, 'dist');
fs.mkdirSync(h);
fs.cpSync(path.join(front, 'src'), snapshot, {recursive:true});
const targets = ['features/reading-review/LocalTrialPreparation.tsx', 'features/reading-review/LocalTrialWorkflow.tsx', 'features/reading-review/TrialRegionSelector.tsx', 'features/reading-review/localTrialPreparation.ts', 'services/api.ts', 'constants/errorMessages.ts', 'app/globals.css'];
const hash = p => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const hashes = () => Object.fromEntries(targets.map(p => [p, hash(path.join(front, 'src', p))]));
const before = hashes();
const { cookies, ...publicFixture } = fixture;
fs.writeFileSync(path.join(h, 'fixture.json'), JSON.stringify(publicFixture));
fs.writeFileSync(path.join(h, 'index.html'), '<!doctype html><html lang="ja"><head><meta charset="UTF-8"><link rel="stylesheet" href="/preview.css"><title>局所試験の隔離受入</title></head><body><div id="root"></div><script type="module" src="./entry.tsx"></script></body></html>');
fs.writeFileSync(path.join(h, 'entry.tsx'), `import React from 'react';
import {createRoot} from 'react-dom/client';
import {LocalTrialPreparation} from '@/features/reading-review/LocalTrialPreparation';
import fixture from './fixture.json';
const data={drawing:{id:fixture.drawing_id,page:1,image_url:'/api/projects/'+fixture.project_id+'/drawings/'+fixture.drawing_id+'/pages/1/image?source_sha256='+fixture.source_sha256},overlay:null,flags:{},missing_symbols:[],page_member_ids:[]};
createRoot(document.getElementById('root')!).render(<main className="min-h-screen bg-zinc-950 p-4 text-zinc-100"><h1 className="mb-3 text-lg">合成図面の局所試験</h1><LocalTrialPreparation projectId={fixture.project_id} floorId={fixture.floor_id} scopeKey={fixture.organization_id+'/'+fixture.actor_id+'/'+fixture.project_id+'/'+fixture.floor_id} imageState="loaded" data={data as any}/></main>);`);
const report = {workspace:work, source_hashes:before, checks:[], page_errors:[], blocked_requests:[], api_requests:[], api_responses:[], real_provider_requests:0, customer_files_used:false, internal_network:true};
let server, browser;
(async()=>{
  const vite = await import(pathToFileURL(req.resolve('vite')).href);
  const react = (await import(pathToFileURL(req.resolve('@vitejs/plugin-react')).href)).default;
  await vite.build({configFile:false,root:h,envDir:h,publicDir:false,plugins:[react()],define:{'process.env.NEXT_PUBLIC_API_URL':'""'},resolve:{alias:[
    {find:'@',replacement:snapshot},{find:'react',replacement:path.dirname(req.resolve('react/package.json'))},
    {find:'react-dom',replacement:path.dirname(req.resolve('react-dom/package.json'))},
    {find:'axios',replacement:path.join(path.dirname(req.resolve('axios/package.json')),'dist/browser/axios.cjs')},
    {find:'sonner',replacement:req.resolve('sonner')}]},build:{outDir:out,emptyOutDir:false,minify:false},logLevel:'warn'});
  const postcss=req('postcss'), tailwind=req('tailwindcss'), config=req(path.join(front,'tailwind.config.js'));
  const css=(await postcss([tailwind({...config,content:[path.join(snapshot,'features/reading-review/*.tsx')]})]).process(fs.readFileSync(path.join(snapshot,'app/globals.css'),'utf8').replace(/^@import[^\n]*(?:\n|$)/gm,''),{from:undefined})).css;
  fs.writeFileSync(path.join(out,'preview.css'),css);
  server=http.createServer((r,s)=>{
    const pathname=new URL(r.url,'http://localhost').pathname;
    if(pathname.startsWith('/api/')) {
      const upstream=http.request({hostname:backend.hostname,port:backend.port,path:r.url,method:r.method,headers:{...r.headers,host:backend.host}}, response=>{s.writeHead(response.statusCode,response.headers);response.pipe(s);});
      upstream.on('error',()=>{s.writeHead(502);s.end('isolated API unavailable');});r.pipe(upstream);return;
    }
    const file=path.join(out,pathname==='/'?'index.html':pathname);
    if(!file.startsWith(out+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()){s.writeHead(404);s.end();return;}
    s.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');s.end(fs.readFileSync(file));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const url='http://127.0.0.1:'+server.address().port;
  browser=await req('@playwright/test').chromium.launch({executablePath:path.join(os.homedir(),'.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),headless:true});
  const expect=req('@playwright/test').expect;
  for(const width of [1366,1920]) {
    const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block'});
    await context.addCookies(Object.entries(cookies).map(([name,value])=>({name,value,url,httpOnly:true,sameSite:'Lax'})));
    await context.route('**/*',route=>{
      const request=route.request(), target=new URL(request.url()), method=request.method();
      const permitted=target.origin===url&&(method==='GET'||(method==='POST'&&new RegExp('^/api/floors/'+fixture.floor_id+'/local-trial-(?:preview|preparations(?:/[a-f0-9-]+/(?:approval|execute|revoke))?)$').test(target.pathname)));
      if(!permitted){report.blocked_requests.push({width,path:target.pathname,method});return route.abort();}
      if(target.pathname.startsWith('/api/'))report.api_requests.push({width,path:target.pathname,method});
      return route.continue();
    });
    const page=await context.newPage();page.on('pageerror',error=>report.page_errors.push({width,message:error.message}));
    page.on('response',response=>{const target=new URL(response.url());if(target.pathname.startsWith('/api/'))report.api_responses.push({width,path:target.pathname,status:response.status()});});
    await page.goto(url);
    const record=name=>report.checks.push({width,name,passed:true});
    const panel=page.getByRole('region',{name:'AI局所試験の準備情報'});
    await panel.getByRole('radio',{name:/^小 /}).check();
    const selector=panel.getByLabel('局所試験の対象指定');
    await expect(selector.getByAltText('試験対象の原図')).toBeVisible();
    await page.waitForFunction(()=>{const img=document.querySelector('img[alt="試験対象の原図"]');return img?.complete&&img.naturalWidth>0;});
    record('authenticated-original-image');
    await selector.getByText('キーボードで範囲を指定',{exact:true}).click();
    for(const [name,value] of [['左','10'],['上','20'],['右','50'],['下','60']])await selector.getByRole('spinbutton',{name:`範囲の${name}（%）`}).fill(value);
    await selector.getByRole('button',{name:'範囲を追加',exact:true}).click();
    await panel.getByRole('button',{name:'対象と原図の版を検査',exact:true}).click();
    await expect(panel.getByText(/検査時点の原図と対象候補は一致しました/)).toBeVisible();record('real-preview-api');
    const workflow=panel.getByRole('region',{name:'保存した試験準備'});
    await workflow.getByRole('button',{name:'指定範囲を切り出して保存'}).click();
    await expect(workflow.getByAltText('保存した試験画像1')).toBeVisible({timeout:30000});
    await expect(workflow).toContainText('320 × 240画素');await expect(workflow).toContainText('22.83968米ドル');
    await expect(workflow.getByRole('checkbox')).toBeEnabled();await workflow.getByRole('checkbox').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(__dirname,`http-prepared-${width}.png`)});record('real-immutable-crop-and-cost');
    await expect(workflow.getByRole('button',{name:'承認した試験を実行'})).toBeDisabled();
    await workflow.getByRole('checkbox').check();await workflow.getByRole('button',{name:'この条件を承認'}).click();
    await expect(workflow).toContainText('状態：承認済み・実行待ち');record('real-explicit-approval');
    await workflow.getByRole('button',{name:'承認した試験を実行'}).click();
    await expect(workflow).toContainText('状態：読取結果の確認待ち',{timeout:30000});
    await expect(workflow).toContainText('2回の読取は一致しています。人の確認はまだです。');
    await expect(workflow).toContainText('初回の抽出');await expect(workflow).toContainText('独立した再読');
    await expect(workflow).toContainText('正式な部材や確定数量には反映していません');
    await workflow.getByRole('region',{name:'範囲1の読取候補'}).scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(__dirname,`http-results-${width}.png`)});record('http-celery-review-result');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);record('no-horizontal-overflow');
    assert.equal(report.api_requests.filter(item=>item.width===width&&item.path.endsWith('/execute')).length,1);record('one-execution-request');
    await context.close();
  }
  assert.deepEqual(report.page_errors,[]);assert.deepEqual(report.blocked_requests,[]);
  assert.deepEqual(report.api_responses.filter(item=>item.status>=400),[]);
  const ids=report.api_requests.filter(item=>item.method==='POST'&&item.path.endsWith('/execute')).map(item=>item.path.match(/\/local-trial-preparations\/([a-f0-9-]+)\/execute$/)[1]);
  assert.equal(new Set(ids).size,2);assert.equal(ids.length,2);
  assert(state.containers.worker.startsWith('fw-trial-acceptance-'));
  report.database_checks=ids.map(id=>{
    const result=JSON.parse(execFileSync('docker',['exec',state.containers.worker,'python','-B','acceptance_support.py','inspect',id],{encoding:'utf8',timeout:30000}));
    assert.equal(result.attempt_count,3);assert.equal(result.member_count,0);assert.equal(result.quantity_adoption,false);
    return {trial_id:id,...result};
  });
  const transportAfter=transportRecords();
  assert.equal(transportAfter.length-transportBefore,6);
  assert.deepEqual(transportAfter.slice(transportBefore).map(item=>item.payload_sha256),report.database_checks.flatMap(item=>item.payload_digests));
  report.transport_requests_before=transportBefore;report.transport_requests_after=transportAfter.length;
  report.browser_trial_attempts=6;report.transport_increment_matches_trial_attempts=true;
  report.source_unchanged=JSON.stringify(before)===JSON.stringify(hashes());assert(report.source_unchanged);
  report.snapshot_matches=targets.every(p=>hash(path.join(snapshot,p))===before[p]);assert(report.snapshot_matches);
  report.exit_code=0;
})().catch(error=>{report.exit_code=1;report.failure=error.stack;console.error(error.message);process.exitCode=1;}).finally(async()=>{
  await browser?.close();if(server)await new Promise(resolve=>server.close(resolve));
  fs.writeFileSync(path.join(__dirname,'http-results.json'),JSON.stringify(report,null,2)+'\n');
  console.log(JSON.stringify({exit_code:report.exit_code,checks:report.checks.length,page_errors:report.page_errors,blocked_requests:report.blocked_requests,source_unchanged:report.source_unchanged,workspace:work}));
});
