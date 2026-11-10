/* Actual ReadingReview/ReadingDrawing/LocalTrialPreparation; synthetic service/store only. */
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict'), http = require('http'), crypto = require('crypto');
const { pathToFileURL } = require('url');
const root = path.resolve(__dirname, '../../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'formwork-trial-browser-'));
const h = path.join(work, 'harness'), snapshot = path.join(work, 'src'), out = path.join(work, 'dist');
const hash = p => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const targets = ['features/reading-review/ReadingReview.tsx', 'features/reading-review/ReadingDrawing.tsx', 'features/reading-review/LocalTrialPreparation.tsx', 'features/reading-review/TrialRegionSelector.tsx', 'features/reading-review/localTrialPreparation.ts', 'features/reading-review/readingReviewModel.ts', 'services/api.ts', 'app/globals.css'];
const hashes = () => Object.fromEntries(targets.map(p => [p, hash(path.join(front, 'src', p))]));
const before = hashes();
fs.cpSync(path.join(__dirname, 'harness'), h, { recursive: true });
fs.cpSync(path.join(front, 'src'), snapshot, { recursive: true });
const report = { workspace: work, source_hashes: before, checks: [], page_errors: [], blocked_requests: [], requests: [], fixture_image_reads: 0, limitations: ['Synthetic service/store, actual product components. No real API, authentication, deployed CAD/admin, customer drawings or real AI tested.'] };
let server, browser;
(async () => {
  const vite = await import(pathToFileURL(req.resolve('vite')).href);
  const react = (await import(pathToFileURL(req.resolve('@vitejs/plugin-react')).href)).default;
  const aliases = ['@/services/api','@/store/useProjectStore','@/store/useAuthStore','@/hooks/useProjectLoading','@/hooks/useUndoRedo','@/hooks/useCalculation','@/constants/errorMessages','@/components/MemberConflictDialog','@/components/EditableCell','next/link'].map(find => ({ find, replacement: path.join(h, 'mocks.tsx') }));
  await vite.build({ configFile: false, root: h, envDir: h, publicDir: false, plugins: [react()], resolve: { alias: [...aliases,{find:'@',replacement:snapshot},{find:'react',replacement:path.dirname(req.resolve('react/package.json'))},{find:'react-dom',replacement:path.dirname(req.resolve('react-dom/package.json'))},{find:'sonner',replacement:req.resolve('sonner')}] }, build: {outDir:out,emptyOutDir:false,minify:false},logLevel:'warn' });
  const postcss = req('postcss'), tailwind = req('tailwindcss'), config = req(path.join(front, 'tailwind.config.js'));
  const css = (await postcss([tailwind({...config,content:[path.join(snapshot,'features/reading-review/*.tsx')]})]).process(fs.readFileSync(path.join(snapshot,'app/globals.css'),'utf8').replace(/^@import[^\n]*(?:\n|$)/gm,''),{from:undefined})).css;
  fs.writeFileSync(path.join(out,'preview.css'),css);
  server = http.createServer((r,s) => { const pathname = new URL(r.url,'http://localhost').pathname; const file = path.join(out,pathname==='/'?'index.html':pathname); if(!file.startsWith(out+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()){s.writeHead(404);s.end();return;} s.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');s.end(fs.readFileSync(file)); });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const url='http://127.0.0.1:'+server.address().port;
  browser=await req('@playwright/test').chromium.launch({executablePath:path.join(os.homedir(),'.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),headless:true});
  const expect = req('@playwright/test').expect;
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="700"><rect width="800" height="700" fill="white"/><text x="30" y="50" font-size="24">Synthetic drawing / no customer data</text><path d="M100 150H650V600H100Z M100 375H650 M375 150V600" stroke="#777" fill="none"/><text x="355" y="360" font-size="25">C1</text></svg>';
  for(const width of [1366,1920]) {
    const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block'});
    await context.route('**/*', route=>{const r=route.request(), u=new URL(r.url()); report.requests.push({width,url:u.pathname,method:r.method()}); if(u.origin!==url||r.method()!=='GET'){report.blocked_requests.push({url:r.url(),method:r.method()});return route.abort();} if(u.pathname.startsWith('/api/')) {assert.match(u.pathname,/^\/api\/projects\/p[12]\/drawings\/drawing-[ab]\/pages\/[12]\/image$/);report.fixture_image_reads++; return route.fulfill({status:200,contentType:u.searchParams.has('fixture_failed')?'image/png':'image/svg+xml',body:u.searchParams.has('fixture_failed')?'broken-fixture-image':svg});} return route.continue();});
    const page=await context.newPage(); page.on('pageerror',e=>report.page_errors.push({width,message:e.message}));
    await page.goto(url); await page.waitForFunction(()=>{const i=document.querySelector('img[alt="原図"]');return i?.complete&&i.naturalWidth>0;});
    const panel=page.getByRole('region',{name:'AI局所試験の準備情報'}), summary=page.getByLabel('選択内容の確認');
    const unset=async()=>{await expect(summary).toContainText('選択：未選択');assert.equal(await panel.locator('input:checked').count(),0);};
    const choose=async(label)=>{await panel.getByRole('radio',{name:new RegExp('^'+label+' ')}).check();await expect(summary).toContainText('選択：'+label);};
    const record=name=>report.checks.push({width,name,passed:true});
    const shot=async name=>page.screenshot({path:path.join(__dirname,`${name}-${width}.png`)});
    await unset();await expect(summary).toContainText('実際の対象：未指定');await expect(summary).toContainText('費用：未確定');await expect(panel).toContainText('実送信不可');await shot('initial');record('initial-unselected-and-blocked');
    const callsBefore=await page.evaluate(()=>window.__fixture.calls.length);
    for(const [label,calls,regions] of [['小',3,1],['中',6,2],['大',12,4]]) {await choose(label);await expect(summary).toContainText(`最大呼び出し：${calls}回（${regions}箇所 × 3工程）`);await expect(summary).toContainText('実際の対象：未指定');await shot('size-'+calls);record('size-'+calls);}
    await page.waitForTimeout(450);assert.equal(await page.evaluate(()=>window.__fixture.calls.length),callsBefore);record('size-no-service-calls');
    const small=panel.getByRole('radio',{name:/^小 /});await small.focus();await page.keyboard.press('ArrowRight');await expect(panel.getByRole('radio',{name:/^中 /})).toBeChecked();record('keyboard-radio');
    const selector=panel.getByLabel('局所試験の対象指定');
    const drag=async(x1,y1,x2,y2)=>{const image=selector.getByAltText('試験対象の原図');await expect(image).toBeVisible();await image.scrollIntoViewIfNeeded();await page.waitForFunction(()=>{const i=document.querySelector('img[alt="試験対象の原図"]');return i?.complete&&i.naturalWidth>0;});const b=await image.boundingBox();assert(b);await page.mouse.move(b.x+b.width*x1,b.y+b.height*y1);await page.mouse.down();await page.mouse.move(b.x+b.width*x2,b.y+b.height*y2,{steps:5});await page.mouse.up();};
    const check=()=>panel.getByRole('button',{name:'対象と原図の版を検査',exact:true});
    const success=()=>panel.getByText(/検査時点の原図と対象候補は一致しました/);
    await choose('小');await expect(check()).toBeDisabled();await drag(.1,.1,.4,.4);await expect(summary).toContainText('1箇所');await expect(selector.getByRole('button',{name:'範囲1を外す'})).toBeVisible();
    await check().click();await expect(success()).toContainText('計3回');await expect(success()).toContainText('送信不可');record('drag-and-preview');
    const payload=await page.evaluate(()=>window.__fixture.previews.at(-1));assert.equal(payload.mode,'small');assert.equal(payload.regions.length,1);assert(payload.regions[0].every((v,i)=>Math.abs(v-[.1,.1,.4,.4][i])<.01));assert.match(payload.selection_id,/^[a-f0-9-]{36}$/);record('normalized-explicit-region-request');
    await drag(.5,.5,.8,.8);assert.equal(await selector.getByRole('button',{name:/範囲\dを外す/}).count(),1);record('small-region-cap');
    await selector.getByRole('button',{name:'範囲1を外す'}).click();await expect(check()).toBeDisabled();assert.equal(await success().count(),0);record('remove-invalidates-preview');
    await choose('中');await selector.getByText('キーボードで範囲を指定',{exact:true}).click();for(const [name,value] of [['左','10'],['上','10'],['右','40'],['下','40']])await selector.getByRole('spinbutton',{name:`範囲の${name}（%）`}).fill(value);await selector.getByRole('button',{name:'範囲を追加',exact:true}).click();await drag(.5,.5,.8,.8);await check().click();await expect(success()).toContainText('計6回');record('keyboard-region-and-medium-preview');await shot('regions-medium');
    await choose('大');assert.equal(await selector.getByRole('button',{name:/範囲\dを外す/}).count(),0);assert.equal(await success().count(),0);record('mode-invalidates-regions-and-preview');
    for(const r of [[.05,.05,.2,.2],[.3,.3,.4,.4],[.5,.5,.6,.6],[.7,.7,.8,.8]])await drag(...r);await check().click();await expect(success()).toContainText('計12回');await drag(.1,.7,.2,.8);assert.equal(await selector.getByRole('button',{name:/範囲\dを外す/}).count(),4);record('large-four-regions-and-cap');await shot('regions-large');
    await page.evaluate(()=>window.__fixture.controlPreview('slow'));await check().click();await expect(panel.getByRole('button',{name:'対象を検査中…'})).toBeDisabled();await choose('小');await choose('大');await page.evaluate(()=>window.__fixture.controlPreview('resolve'));await expect(check()).toBeDisabled();assert.equal(await success().count(),0);record('late-response-mode-ABA-rejected');
    await page.evaluate(()=>window.__fixture.controlPreview('invalid'));await drag(.1,.1,.3,.3);await check().click();await expect(panel.getByRole('alert')).toContainText('対象を検査できませんでした');assert.equal(await success().count(),0);record('executable-envelope-rejected');
    await page.evaluate(()=>window.__fixture.controlPreview('success'));await check().click();await expect(success()).toBeVisible();await selector.getByAltText('試験対象の原図').dispatchEvent('error');await expect(selector.getByRole('alert')).toContainText('範囲と検査結果を解除');await expect(check()).toBeDisabled();assert.equal(await success().count(),0);record('selector-image-error-invalidates-region-preview');
    await choose('小');await drag(.1,.1,.3,.3);await page.evaluate(()=>window.__fixture.controlPreview('slow'));await check().click();await page.evaluate(()=>window.__fixture.change('organization','o2'));await unset();await page.evaluate(()=>window.__fixture.controlPreview('resolve'));await page.waitForTimeout(500);assert.equal(await success().count(),0);await page.evaluate(()=>window.__fixture.change('organization','o1'));await page.waitForTimeout(500);await page.evaluate(()=>window.__fixture.controlPreview('success'));await unset();record('late-response-identity-rejected');
    for(const [field,a,b] of [['project','p1','p2'],['organization','o1','o2'],['actor','u1','u2'],['floor','f1','f2'],['drawing','drawing-a','drawing-b'],['page','1','2'],['hash','a','b']]) {
      await choose('大'); await page.evaluate(([f,v])=>window.__fixture.change(f,v),[field,b]); await unset(); await page.waitForTimeout(500);await unset();
      await page.evaluate(([f,v])=>window.__fixture.change(f,v),[field,a]);await unset();await page.waitForTimeout(500);await unset();record(field+'-ABA-reset');
    }
    await choose('中');await page.evaluate(()=>window.__fixture.change('input','next'));await unset();await page.waitForTimeout(500);await unset();record('input-reset');
    await choose('大');await page.locator('img[alt="原図"]').dispatchEvent('error');await expect(page.getByRole('alert')).toHaveText('原図を読み込めませんでした');await unset();
    await panel.getByText('未確認の条件・現在の図面参照',{exact:true}).click();await expect(panel).toContainText('原図の読込に失敗しました');assert.equal(await panel.getByLabel('現在の図面参照').count(),0);await shot('image-error');record('image-error-resets-and-hides-reference');
    await page.evaluate(()=>window.__fixture.change('hash','b'));await page.waitForFunction(()=>{const i=document.querySelector('img[alt="原図"]');return i?.complete&&i.naturalWidth>0;});await unset();record('image-recovery-no-choice-resurrection');
    const bounds=await panel.boundingBox();assert(bounds&&bounds.x>=0&&bounds.x+bounds.width<=width);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);record('no-horizontal-overflow');
    assert.deepEqual(await page.evaluate(()=>window.__fixture.mutations),[]);record('no-mutations');await context.close();
  }
  assert.deepEqual(report.page_errors,[]);assert.deepEqual(report.blocked_requests,[]);
  report.source_unchanged=JSON.stringify(before)===JSON.stringify(hashes());assert.equal(report.source_unchanged,true);
  report.snapshot_matches=targets.every(p=>hash(path.join(snapshot,p))===before[p]);assert.equal(report.snapshot_matches,true);
  report.exit_code=0;
})().catch(e=>{report.exit_code=1;report.failure=e.stack;console.error(e);process.exitCode=1;}).finally(async()=>{await browser?.close();if(server)await new Promise(r=>server.close(r));fs.writeFileSync(path.join(__dirname,'results.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify({exit_code:report.exit_code,checks:report.checks.length,page_errors:report.page_errors,blocked_requests:report.blocked_requests,source_unchanged:report.source_unchanged,workspace:work}));});
