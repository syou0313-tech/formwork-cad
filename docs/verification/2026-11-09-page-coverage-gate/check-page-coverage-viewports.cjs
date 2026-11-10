// Offline static DOM layout check. Uses an isolated, temporary headless Chrome context.
const path=require('path');const fs=require('fs');const assert=require('node:assert/strict');const Module=require('module');const {pathToFileURL}=require('url');
const root=path.resolve(__dirname,'../../..');const frontend=path.join(root,'frontend');const req=Module.createRequire(path.join(frontend,'package.json'));
const {chromium}=req('@playwright/test');const postcss=req('postcss');const tailwind=req('tailwindcss');
const fixtures=[{name:'pending',file:'page-coverage-pending-dom.html',modal:true},{name:'many',file:'page-coverage-many-dom.html',modal:true},{name:'list',file:'project-coverage-partial-dom.html',modal:false},{name:'bottom',file:'bottom-coverage-partial-dom.html',modal:false},{name:'calculation',file:'calculation-coverage-partial-dom.html',modal:false}];
const wrapper='fixed inset-0 flex items-center justify-center p-4 bg-black/60';
const panel='w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-lg border border-gray-700 bg-gray-900 p-4';
(async()=>{
    const config=require(path.join(frontend,'tailwind.config.js'));
    const raw=fixtures.map(f=>fs.readFileSync(path.join(__dirname,f.file),'utf8')).join('\n')+`<div class="${wrapper}"><div class="${panel}"></div></div>`;
    const globalCss=fs.readFileSync(path.join(frontend,'src/app/globals.css'),'utf8').replace(/^@import[^\n]*(?:\n|$)/gm,'');
    const css=(await postcss([tailwind({...config,content:[{raw,extension:'html'}]})]).process(globalCss,{from:undefined})).css;
    fs.writeFileSync(path.join(__dirname,'isolated-page-coverage.css'),css);
    for(const f of fixtures){
        const body=fs.readFileSync(path.join(__dirname,f.file),'utf8').match(/<body[^>]*>([\s\S]*)<\/body>/)[1];
        const content=f.modal?`<main class="${wrapper}"><div data-fixture-panel class="${panel}">${body}</div></main>`:body;
        f.url=pathToFileURL(path.join(__dirname,`isolated-${f.name}.html`)).href;
        fs.writeFileSync(path.join(__dirname,`isolated-${f.name}.html`),`<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>頁別確認の隔離レイアウト検証</title><style>${css}</style></head><body>${content}</body></html>`);
    }
    const browser=await chromium.launch({executablePath:'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true});
    const checks=[];
    try{
        for(const width of [1366,1920]) for(const fixture of fixtures){
            const context=await browser.newContext({viewport:{width,height:900}});let external=0;const pageErrors=[];
            await context.route('**/*',route=>{if(route.request().url().startsWith('file:'))return route.continue();external++;return route.abort();});
            const page=await context.newPage();page.on('pageerror',e=>pageErrors.push(e.message));
            await page.goto(fixture.url,{waitUntil:'load'});
            const measurements=await page.evaluate(()=>{
                const metric=e=>({width:e.getBoundingClientRect().width,clientWidth:e.clientWidth,scrollWidth:e.scrollWidth,height:e.clientHeight,scrollHeight:e.scrollHeight});
                const list=document.querySelector('[aria-label="頁ごとの照合"]');const panel=document.querySelector('[data-fixture-panel]');
                return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,panel:panel&&metric(panel),list:list&&metric(list),
                    controls:[...document.querySelectorAll('select,textarea')].map(metric),cards:[...document.querySelectorAll('[data-testid="project-card"]')].map(metric)};
            });
            assert(measurements.documentWidth<=width,`${fixture.name}: document overflow`);
            if(measurements.panel)assert(measurements.panel.scrollWidth<=measurements.panel.clientWidth,`${fixture.name}: panel overflow`);
            if(measurements.list)assert(measurements.list.scrollWidth<=measurements.list.clientWidth,`${fixture.name}: page list overflow`);
            for(const card of measurements.cards)assert(card.scrollWidth<=card.clientWidth,'card overflow');
            for(const control of measurements.controls)assert(control.width<=(measurements.panel?.clientWidth??width),'control outside panel');
            const screenshots=[`isolated-${fixture.name}-${width}x900.png`];await page.screenshot({path:path.join(__dirname,screenshots[0]),fullPage:true});
            let scroll=null;
            if(fixture.name==='many'){
                assert(measurements.list.scrollHeight>measurements.list.height);assert(measurements.list.height<=448);
                scroll=await page.evaluate(()=>{const list=document.querySelector('[aria-label="頁ごとの照合"]');list.scrollTop=list.scrollHeight;return {scrollTop:list.scrollTop,max:list.scrollHeight-list.clientHeight,lastLabel:list.lastElementChild.querySelector('a').textContent};});
                assert(scroll.scrollTop>0);assert.equal(scroll.scrollTop,scroll.max);assert(scroll.lastLabel.includes('30頁'));
                screenshots.push(`isolated-many-scrolled-${width}x900.png`);await page.screenshot({path:path.join(__dirname,screenshots[1]),fullPage:true});
                await page.evaluate(()=>{const panel=document.querySelector('[data-fixture-panel]');panel.scrollTop=panel.scrollHeight;});
                screenshots.push(`isolated-many-save-actions-${width}x900.png`);await page.screenshot({path:path.join(__dirname,screenshots[2]),fullPage:true});
                const buttons=await page.locator('button').evaluateAll(nodes=>nodes.map(n=>({text:n.textContent,top:n.getBoundingClientRect().top,bottom:n.getBoundingClientRect().bottom})));
                assert(buttons.every(b=>b.top>=0&&b.bottom<=900),'save actions unreachable after scroll');
            }
            assert.equal(pageErrors.length,0);assert.equal(external,0);
            checks.push({fixture:fixture.name,viewport:[width,900],screenshots,measurements,scroll,page_errors:pageErrors,external_requests_blocked:external});
            await context.close();
        }
    }finally{await browser.close();}
    const result={passed:true,checks,mode:'Saved actual TSX DOM + freshly generated project Tailwind/global CSS in isolated headless Chrome, file URLs only',limitations:['Static layout, not hydrated React or Next app','No API/auth/database/network calls','System-font fallback; external Inter import removed','Coverage panel reproduced at ApprovalModal max-w-lg width; other modal content not included']};
    fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-viewports.json'),JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify({passed:true,cases:checks.length,screenshots:checks.reduce((n,c)=>n+c.screenshots.length,0),document_overflow:0,page_errors:0,external_requests:0}));
})().catch(e=>{console.error(e);process.exitCode=1;});
