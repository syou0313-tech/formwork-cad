const fs = require('fs'), path = require('path'), Module = require('module'), crypto = require('crypto'), assert = require('node:assert/strict'), http = require('http');
const { pathToFileURL } = require('url');
const root = path.resolve(__dirname, '../../..'), frontend = path.join(root, 'frontend'), req = Module.createRequire(path.join(frontend, 'package.json'));
const feature = path.join(frontend, 'src/features/independent-review'), route = path.join(frontend, 'src/app/dev/independent-review/page.tsx');
const sources = [...fs.readdirSync(feature).filter(n => /\.tsx?$/.test(n)).map(n => path.join(feature,n)), route];
const hashes = () => Object.fromEntries(sources.map(p => [path.relative(root,p), crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex')]));
(async () => {
 const before = hashes();
 const ts = req('typescript'), config = ts.readConfigFile(path.join(frontend,'tsconfig.json'),ts.sys.readFile);
 const parsed = ts.parseJsonConfigFileContent(config.config,ts.sys,frontend);
 const roots = [...sources,path.join(frontend,'node_modules/@testing-library/jest-dom/types/vitest.d.ts'),path.join(frontend,'node_modules/@types/node/index.d.ts')];
 const program = ts.createProgram(roots,{...parsed.options,noEmit:true,incremental:false});
 const diagnostics = ts.getPreEmitDiagnostics(program);
 const types = {passed:diagnostics.length===0,source_files:program.getSourceFiles().length,errors:diagnostics.map(d=>({file:d.file?.fileName,line:d.file&&d.start!==undefined?d.file.getLineAndCharacterOfPosition(d.start).line+1:null,message:ts.flattenDiagnosticMessageText(d.messageText,'\n')}))};
 fs.writeFileSync(path.join(__dirname,'ui-targeted-types.json'),JSON.stringify(types,null,2));
 const {ESLint} = req('eslint'), eslint = new ESLint({cwd:frontend}), lint=await eslint.lintFiles(sources);
 const lintReport={passed:lint.every(r=>r.errorCount===0),errors:lint.reduce((n,r)=>n+r.errorCount,0),warnings:lint.reduce((n,r)=>n+r.warningCount,0)};
 fs.writeFileSync(path.join(__dirname,'ui-targeted-lint.json'),JSON.stringify(lintReport,null,2));
 fs.writeFileSync(path.join(__dirname,'ui-targeted-lint.txt'),await (await eslint.loadFormatter('stylish')).format(lint));
 console.log(JSON.stringify({types,lint:lintReport}));
 assert(types.passed && lintReport.passed, 'targeted quality checks failed');
 const vite = await import(pathToFileURL(req.resolve('vite')).href), react = (await import(pathToFileURL(req.resolve('@vitejs/plugin-react')).href)).default;
 const buildDir = path.join(__dirname,'synthetic-browser-bundle');
 const html = '<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>合成・独立観測照合プレビュー</title><link rel="stylesheet" href="/preview.css"></head><body><div id="root"></div><script type="module">import React from "react"; import {createRoot} from "react-dom/client"; import {IndependentReviewDemo} from "/frontend/src/features/independent-review/IndependentReviewDemo.tsx"; createRoot(document.getElementById("root")).render(React.createElement(IndependentReviewDemo));</script></body></html>';
 const input = path.join(__dirname,'synthetic-preview.html');
 fs.writeFileSync(input,html);
 await vite.build({configFile:false,root,envDir:buildDir,publicDir:false,base:'/',plugins:[react()],resolve:{alias:{react:path.dirname(req.resolve('react/package.json')),'react-dom':path.dirname(req.resolve('react-dom/package.json'))}},build:{outDir:buildDir,emptyOutDir:false,rollupOptions:{input},minify:false},logLevel:'warn'});
 const postcss=req('postcss'), tailwind=req('tailwindcss'), tailwindConfig=req(path.join(frontend,'tailwind.config.js'));
 const raw=sources.map(p=>fs.readFileSync(p,'utf8')).join('\n');
 const cssInput=fs.readFileSync(path.join(frontend,'src/app/globals.css'),'utf8').replace(/^@import[^\n]*(?:\n|$)/gm,'');
 const css=(await postcss([tailwind({...tailwindConfig,content:[{raw,extension:'tsx'}]})]).process(cssInput,{from:undefined})).css;
 fs.writeFileSync(path.join(buildDir,'preview.css'),css);
 const htmlFiles=[]; const walk=d=>{for(const item of fs.readdirSync(d,{withFileTypes:true})){const p=path.join(d,item.name);if(item.isDirectory())walk(p);else if(p.endsWith('.html'))htmlFiles.push(p);}};walk(buildDir);
 assert.equal(htmlFiles.length,1);
 const server=http.createServer((request,response)=>{
   let file=request.url==='/'?htmlFiles[0]:path.resolve(buildDir,'.'+decodeURIComponent(new URL(request.url,'http://localhost').pathname));
   if(!file.startsWith(buildDir+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()){response.writeHead(404);response.end();return;}
   response.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');response.end(fs.readFileSync(file));
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const address=server.address(),url='http://127.0.0.1:'+address.port;
 const {chromium}=req('@playwright/test');
 let browser; const results=[];
 try {
  browser=await chromium.launch({executablePath:path.join(process.env.HOME,'.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),headless:true});
  for(const width of [1366,1920]){
   const context=await browser.newContext({viewport:{width,height:900}}),errors=[],consoleErrors=[],requests=[];
   await context.route('**/*',route=>{const r=route.request();requests.push({url:r.url(),method:r.method()});return r.url().startsWith(url+'/')&&r.method()==='GET'?route.continue():route.abort();});
   const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')consoleErrors.push(m.text());});
   await page.goto(url,{waitUntil:'networkidle'});
   for(const scenario of ['issues','matched','unavailable','stale','paused','loading','error']){
    await page.getByRole('combobox',{name:'表示ケース'}).selectOption(scenario);
    if(['issues','matched'].includes(scenario))await page.getByRole('region',{name:'選択した出典'}).waitFor();else await page.locator('[data-review-state]').waitFor();
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
    assert.equal(overflow,false,scenario+' horizontal overflow');
    if(!['issues','matched'].includes(scenario)){assert.equal(await page.getByRole('region',{name:'選択した出典'}).count(),0);assert.equal(await page.getByRole('article').count(),0);}
    const screenshot='preview-'+scenario+'-'+width+'x900.png';await page.screenshot({path:path.join(__dirname,screenshot),fullPage:true});
    results.push({scenario,viewport:[width,900],horizontal_overflow:overflow,screenshot});
   }
   await page.getByRole('combobox',{name:'表示ケース'}).selectOption('issues');
   await page.getByRole('article',{name:'検査項目 3',exact:true}).getByRole('button',{name:/比較観測側/}).click();
   assert.match(await page.getByRole('region',{name:'選択した出典'}).innerText(),/合成・独立比較伏図/);
   await page.getByRole('combobox',{name:'出典記録を選択'}).selectOption(JSON.stringify(['review','e-section']));
   assert.match(await page.getByRole('region',{name:'選択した出典'}).innerText(),/合成・基礎断面表/);
   await page.getByRole('button',{name:'入力変更を模擬'}).click();await page.getByRole('button',{name:'入力変更を模擬'}).click();
   assert.equal(await page.getByRole('article').count(),0);
   await page.getByRole('button',{name:'合成結果を再表示'}).click();assert.equal(await page.getByRole('article').count(),5);
   assert.equal(await page.locator('a, img, iframe').count(),0);
   assert.equal(errors.length,0);assert.equal(consoleErrors.length,0);
   assert(requests.every(r=>r.method==='GET'&&r.url.startsWith(url+'/')));
   results.push({scenario:'interactive-navigation-and-invalidation',viewport:[width,900],page_errors:errors,console_errors:consoleErrors,write_requests:requests.filter(r=>r.method!=='GET'),external_requests:requests.filter(r=>!r.url.startsWith(url+'/')),requests:requests.length});
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
 const after=hashes(),result={passed:true,types,lint:lintReport,source_hashes_before:before,source_hashes_after:after,source_stable:JSON.stringify(before)===JSON.stringify(after),checks:results,limitations:['Hydrated actual React component in isolated Vite bundle, not Next route/auth integration.','No real drawing, API, Celery, project database or deployed service.','External font imports omitted; existing project Tailwind/global CSS used.','No quantity rendering/adoption or real source image inspection.']};
 assert(result.source_stable,'source changed during UI checks');
 fs.writeFileSync(path.join(__dirname,'frontend-preview-verification.json'),JSON.stringify(result,null,2)+'\n');
 console.log(JSON.stringify({passed:true,cases:results.length,screenshots:14,page_errors:0,console_errors:0,write_requests:0,external_requests:0}));
})().catch(error=>{console.error(error);process.exitCode=1;});
