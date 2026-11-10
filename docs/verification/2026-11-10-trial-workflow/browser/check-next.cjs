/* Final Next build against the isolated API. All browser writes are forbidden. */
const fs=require('fs'),path=require('path'),os=require('os'),Module=require('module'),crypto=require('crypto');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../../../..'),front=path.join(root,'frontend');
const req=Module.createRequire(path.join(front,'package.json'));
const state=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const fixture=JSON.parse(fs.readFileSync(state.fixture_path,'utf8'));
const url=process.argv[3],build=path.resolve(process.argv[4]);
assert(['127.0.0.1','localhost'].includes(new URL(url).hostname));assert(state.internal_network);
const buildId=fs.readFileSync(path.join(build,'.next/BUILD_ID'),'utf8').trim();
const nextVersion=JSON.parse(fs.readFileSync(path.join(build,'node_modules/next/package.json'),'utf8')).version;
const lock=JSON.parse(fs.readFileSync(path.join(front,'package-lock.json'),'utf8'));
assert.equal(nextVersion,lock.packages['node_modules/next'].version);
const targets=['app/projects/[id]/page.tsx','app/admin/page.tsx','features/reading-review/ReadingReview.tsx','features/reading-review/LocalTrialPreparation.tsx','features/reading-review/LocalTrialWorkflow.tsx','features/reading-review/TrialRegionSelector.tsx','components/SpreadsheetPanel.tsx','components/Sidebar.tsx','services/api.ts','middleware.ts'];
const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const hashes=folder=>Object.fromEntries(targets.map(name=>[name,hash(path.join(folder,'src',name))]));
const before=hashes(build);assert.deepEqual(before,hashes(front));
assert.equal(hash(path.join(build,'package-lock.json')),hash(path.join(front,'package-lock.json')));
const report={build_id:buildId,next_version:nextVersion,package_lock_sha256:hash(path.join(build,'package-lock.json')),build_directory:build,source_hashes:before,checks:[],page_errors:[],blocked_requests:[],intercepted_font_styles:[],api_responses:[],browser_writes:0,real_provider_requests:0,customer_files_used:false,limitations:['Synthetic empty project. No member edit/confirmation, active import, settings write, real AI or deployed service exercised. Google Fonts stylesheet is replaced with empty local CSS to avoid external traffic.']};
let browser;
(async()=>{
  browser=await req('@playwright/test').chromium.launch({executablePath:path.join(os.homedir(),'.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),headless:true,args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
  const expect=req('@playwright/test').expect;
  for(const width of [1366,1920]){
    const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block'});
    await context.addCookies(Object.entries(fixture.cookies).map(([name,value])=>({name,value,url,httpOnly:true,sameSite:'Lax'})));
    await context.route('**/*',route=>{
      const request=route.request(),target=new URL(request.url());
      if(target.hostname==='fonts.googleapis.com'&&target.pathname==='/css2'&&request.method()==='GET'){
        report.intercepted_font_styles.push({width,path:target.pathname});
        return route.fulfill({status:200,contentType:'text/css',body:''});
      }
      if(target.origin!==url||request.method()!=='GET'){
        report.blocked_requests.push({width,path:target.pathname,method:request.method()});
        if(request.method()!=='GET')report.browser_writes++;
        return route.abort();
      }
      return route.continue();
    });
    const page=await context.newPage();page.on('pageerror',error=>report.page_errors.push({width,message:error.message}));
    page.on('response',response=>{const target=new URL(response.url());if(target.pathname.startsWith('/api/'))report.api_responses.push({width,path:target.pathname,status:response.status()});});
    const record=name=>report.checks.push({width,name,passed:true});
    await page.goto(url+'/projects/'+fixture.project_id);
    await expect(page.getByRole('heading',{name:'合成図面の局所試験',exact:true})).toBeVisible({timeout:30000});
    await expect(page.getByRole('tab',{name:/部材一覧 \(0\)/})).toBeVisible();
    await expect(page.getByRole('button',{name:'選択中の0件の入力を確認'})).toBeDisabled();
    await expect(page.getByText('型枠工事の数量を拾うソフト',{exact:true})).not.toBeVisible({timeout:10000});
    await page.screenshot({path:path.join(__dirname,`next-cad-${width}.png`)});record('cad-project-and-disabled-empty-input-confirmation');
    await page.getByRole('tab',{name:'底受け',exact:true}).click();
    await expect(page.getByLabel('底受け面積')).toContainText('部材がありません。図面を取り込むか部材を登録してください。',{timeout:15000});
    await page.screenshot({path:path.join(__dirname,`next-bottom-${width}.png`)});record('bottom-tab-with-no-invented-quantity');
    await page.getByRole('button',{name:'図面ファイル取込を開く（JWW・PDF・画像・DXF）'}).click();
    await expect(page.getByRole('heading',{name:'📚 図面一括取込'})).toBeVisible();
    await expect(page.getByRole('button',{name:/synthetic\.png/})).toBeVisible({timeout:15000});
    await page.screenshot({path:path.join(__dirname,`next-import-${width}.png`)});
    await page.keyboard.press('Escape');await expect(page.getByRole('heading',{name:'📚 図面一括取込'})).not.toBeVisible();record('import-view-open-and-close-without-sending');
    await page.getByRole('link',{name:'読取確認',exact:true}).click();
    await expect(page.getByRole('main',{name:'読取確認画面'})).toBeVisible({timeout:15000});
    await expect(page.getByRole('region',{name:'AI局所試験の準備情報'})).toBeVisible();
    await expect(page.getByRole('radio',{name:/^小 /})).toBeVisible();
    await page.screenshot({path:path.join(__dirname,`next-review-${width}.png`)});record('reading-review-link-and-trial-panel');
    await page.goto(url+'/admin');await expect(page.getByRole('heading',{name:'管理者ダッシュボード'})).toBeVisible({timeout:30000});
    await page.getByRole('button',{name:'📊 統計',exact:true}).click();
    await expect(page.getByText('総プロジェクト',{exact:true})).toBeVisible();await page.screenshot({path:path.join(__dirname,`next-admin-${width}.png`)});record('admin-statistics');
    await page.getByRole('button',{name:'🤖 AI',exact:true}).click();
    await expect(page.getByRole('heading',{name:'図面AI読み取りの設定（APIキー）'})).toBeVisible({timeout:15000});
    await page.screenshot({path:path.join(__dirname,`next-admin-ai-${width}.png`)});record('admin-ai-settings-read-only');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);record('admin-no-horizontal-overflow');
    await context.close();
  }
  assert.deepEqual(report.page_errors,[]);assert.deepEqual(report.blocked_requests,[]);assert.equal(report.browser_writes,0);
  report.failed_api_responses=report.api_responses.filter(item=>item.status>=400);assert.deepEqual(report.failed_api_responses,[]);
  report.source_unchanged=JSON.stringify(before)===JSON.stringify(hashes(front));assert(report.source_unchanged);
  report.build_sources_unchanged=JSON.stringify(before)===JSON.stringify(hashes(build));assert(report.build_sources_unchanged);
  report.exit_code=0;
})().catch(error=>{report.exit_code=1;report.failure=error.stack;console.error(error.message);process.exitCode=1;}).finally(async()=>{
  await browser?.close();fs.writeFileSync(path.join(__dirname,'next-results.json'),JSON.stringify(report,null,2)+'\n');
  console.log(JSON.stringify({exit_code:report.exit_code,checks:report.checks.length,page_errors:report.page_errors,blocked_requests:report.blocked_requests,source_unchanged:report.source_unchanged}));
});
