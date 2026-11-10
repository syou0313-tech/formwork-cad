// Real Zustand store, ApprovalModal, DrawingCoverageReview and BottomFormworkPanel.
// Synthetic APIs only; no server, database, browser or network calls.
const path=require('path');const fs=require('fs');const assert=require('node:assert/strict');const Module=require('module');
const root=path.resolve(__dirname,'../../..');const frontend=path.join(root,'frontend');const sourceRoot=path.join(frontend,'src');const req=Module.createRequire(path.join(frontend,'package.json'));
const ts=req('typescript');const React=req('react');const {JSDOM}=req('jsdom');const dom=new JSDOM('<html><body></body></html>',{url:'http://localhost/'});
global.window=dom.window;global.document=dom.window.document;Object.defineProperty(global,'navigator',{value:dom.window.navigator,configurable:true});global.HTMLElement=dom.window.HTMLElement;global.IS_REACT_ACT_ENVIRONMENT=true;
const {render,screen,fireEvent,waitFor,cleanup,act}=req('@testing-library/react');
let projectGet,calculationGet,bottomGet,coverageGet,coveragePost,projectCalls,calculationCalls,bottomCalls,postCalls,notifications;
const fullScope={version:'1',fingerprint:'scope',adopted_basis:'saved_standard',issues:[],summary:{blockers:0,reviews:0,can_approve:true,requires_scope_review:false}};
const api={projectsApi:{get:(...args)=>{projectCalls.push(args);return projectGet(...args);},calculationScope:async()=>fullScope,drawingCoverage:(...args)=>coverageGet(...args),confirmDrawingCoverage:(...args)=>{postCalls.push(args);return coveragePost(...args);}},
    calculationApi:{get:(...args)=>{calculationCalls.push(args);return calculationGet(...args);}},bottomFormworkApi:{get:(...args)=>{bottomCalls.push(args);return bottomGet(...args);}},membersApi:{}};
const compiledModules=new Map();
function resolveSource(base){return [base,base+'.ts',base+'.tsx',path.join(base,'index.ts')].find(p=>fs.existsSync(p)&&fs.statSync(p).isFile());}
function loadSource(filename){
    filename=resolveSource(filename);if(!filename)throw new Error('Missing source');if(compiledModules.has(filename))return compiledModules.get(filename).exports;
    const compiled=ts.transpileModule(fs.readFileSync(filename,'utf8'),{fileName:filename,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true},reportDiagnostics:true});
    assert.equal(compiled.diagnostics.filter(d=>d.category===ts.DiagnosticCategory.Error).length,0);
    const mod=new Module(filename,module);mod.filename=filename;mod.paths=Module._nodeModulePaths(path.dirname(filename));compiledModules.set(filename,mod);mod._compile(compiled.outputText,filename);return mod.exports;
}
const originalLoad=Module._load;Module._load=function(name,parent,isMain){
    if(name==='@/services/api')return api;
    if(name==='sonner')return {toast:{error:(...args)=>notifications.push(args),success(){},warning(){},info(){}}};
    if(name==='@/constants/errorMessages')return {formatApiError:error=>String(error.message??error),notifyApiError:error=>notifications.push([String(error.message??error)])};
    if(name.startsWith('@/'))return loadSource(path.join(sourceRoot,name.slice(2)));
    if(name.startsWith('.')&&parent?.filename?.startsWith(sourceRoot)){const target=resolveSource(path.resolve(path.dirname(parent.filename),name));if(target)return loadSource(target);}
    return originalLoad.call(this,name,parent,isMain);
};
const store=loadSource(path.join(sourceRoot,'store/useProjectStore.ts')).useProjectStore;
const Approval=loadSource(path.join(sourceRoot,'components/ApprovalModal.tsx')).ApprovalModal;
const Bottom=loadSource(path.join(sourceRoot,'components/spreadsheet/BottomFormworkPanel.tsx')).BottomFormworkPanel;
function project(id='p1'){return {id,name:id,settings:{},floors:[]};}
function calculation(id='p1',status='complete',area=1.2){return {project_id:id,total_formwork_area:area,total_concrete_volume:0,by_floor:{},by_type:{},details:[],completion:{status,calculated_count:1,excluded_count:0,unconfirmed_count:0}};}
function coverage(confirmed=true){return {version:2,fingerprint:confirmed?'complete-fp':'partial-fp',required:true,is_confirmed:confirmed,review_state:'current',
    summary:{total_page_count:1,reviewed_page_count:confirmed?1:0,excluded_page_count:0,pending_page_count:confirmed?0:1,failed_page_count:0,unresolved_page_count:confirmed?0:1},issues:confirmed?[]:['未確認の頁があります'],
    pages:[{drawing_id:'d1',page:1,filename:'合成.pdf',member_count:0,status:confirmed?'reviewed':'pending',note:'原図で確認済み',content_sha256:'h1',classification_role:null,classification_failed:false}],possible_duplicates:[],unassigned_count:0,review:{note:'全体を確認'}};}
function bottom(complete=true,id='p1'){return {project_id:id,rows:[{member_id:'m1',member_name:'B1',member_type:'GIR',floor_id:'1F',floor_name:'1F',bottom_formwork:{version:1,source:'geometry_b',basis:'physical_before_safety_factor',gross_area_m2:1.2,contact_deduction_m2:0,opening_deduction_m2:0,excluded_area_m2:0,net_area_m2:1.2,status:'complete',reason_codes:[],calculation_run:'synthetic'}}],
    summary:{known_area_m2:1.2,total_area_m2:complete?1.2:null,unavailable_count:0,member_count:1},by_floor:[{floor_id:'1F',floor_name:'1F',known_area_m2:1.2,total_area_m2:complete?1.2:null,unavailable_count:0,member_count:1}],stale_warning:null,
    drawing_coverage:{status:complete?'complete':'partial',review_state:'current',...coverage(complete).summary,issues:coverage(complete).issues}};}
function deferred(){let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};}
function reset(){projectCalls=[];calculationCalls=[];bottomCalls=[];postCalls=[];notifications=[];projectGet=async id=>({data:project(id)});calculationGet=async id=>({data:calculation(id)});bottomGet=async id=>bottom(true,id);coverageGet=async()=>coverage();coveragePost=async()=>coverage(false);store.setState({currentProject:project(),calculationMode:'standard',calculationResult:calculation(),isLoading:false,error:null});}
const checks=[];async function test(name,fn){reset();try{await fn();checks.push({name,passed:true});}finally{cleanup();}}
(async()=>{
    await test('invalidate clears old quantities, changes only project reference and keeps member input references',async()=>{
        const before=store.getState().currentProject;assert.equal(store.getState().invalidateCalculation('p1'),true);const after=store.getState();
        assert.equal(after.calculationResult,null);assert.notEqual(after.currentProject,before);assert.deepEqual(after.currentProject,before);assert.equal(after.currentProject.floors,before.floors);
    });
    await test('old same-project response cannot restore complete or stop loading of post-save read',async()=>{
        const old=deferred(),fresh=deferred();let n=0;calculationGet=()=>++n===1?old.promise:fresh.promise;
        const oldRead=store.getState().fetchCalculation('p1');store.getState().invalidateCalculation('p1');const freshRead=store.getState().fetchCalculation('p1');
        old.resolve({data:calculation('p1','complete',99)});await oldRead;assert.equal(store.getState().calculationResult,null);assert(store.getState().isLoading);
        fresh.resolve({data:calculation('p1','partial')});await freshRead;assert.equal(store.getState().calculationResult.completion.status,'partial');assert(!store.getState().isLoading);
    });
    await test('old response arriving after fresh partial cannot replace it',async()=>{
        const old=deferred();let n=0;calculationGet=()=>++n===1?old.promise:Promise.resolve({data:calculation('p1','partial')});
        const oldRead=store.getState().fetchCalculation('p1');store.getState().invalidateCalculation('p1');await store.getState().fetchCalculation('p1');
        old.resolve({data:calculation('p1','complete',99)});await oldRead;assert.equal(store.getState().calculationResult.completion.status,'partial');assert.equal(store.getState().calculationResult.total_formwork_area,1.2);
    });
    await test('project refresh failure leaves invalidated quantities empty',async()=>{
        store.getState().invalidateCalculation('p1');projectGet=async()=>{throw new Error('offline');};
        assert.equal(await store.getState().fetchProject('p1',{onlyIfCurrent:true}),false);assert.equal(store.getState().calculationResult,null);assert(store.getState().error.includes('再読み込みに失敗'));
    });
    await test('quantity refresh failure after project reload leaves old quantities empty',async()=>{
        store.getState().invalidateCalculation('p1');calculationGet=async()=>{throw new Error('offline');};
        assert.equal(await store.getState().fetchProject('p1',{onlyIfCurrent:true}),true);await Promise.resolve();assert.equal(store.getState().calculationResult,null);assert.equal(notifications.length,1);
    });
    await test('different-project invalidation is a no-op',async()=>{
        const nextProject=project('p2'),nextResult=calculation('p2');store.setState({currentProject:nextProject,calculationResult:nextResult,isLoading:true});
        assert.equal(store.getState().invalidateCalculation('p1'),false);assert.equal(store.getState().currentProject,nextProject);assert.equal(store.getState().calculationResult,nextResult);assert(store.getState().isLoading);
    });
    await test('guarded project reload after invalidation cannot overwrite next project',async()=>{
        const response=deferred();projectGet=()=>response.promise;store.getState().invalidateCalculation('p1');const read=store.getState().fetchProject('p1',{onlyIfCurrent:true});
        const nextResult=calculation('p2');store.setState({currentProject:project('p2'),calculationResult:nextResult,isLoading:true});
        response.resolve({data:project('p1')});assert.equal(await read,false);assert.equal(store.getState().currentProject.id,'p2');assert.equal(store.getState().calculationResult,nextResult);assert.equal(calculationCalls.length,0);
    });
    await test('real Approval save invalidates real store and bottom complete view even when both reloads fail',async()=>{
        render(React.createElement(React.Fragment,null,React.createElement(Approval,{onClose(){}}),React.createElement(Bottom)));
        await screen.findByText(/案件全体合計/);await screen.findByLabelText('合成.pdf 1頁の確認状態');
        projectGet=async()=>{throw new Error('project offline');};bottomGet=async()=>{throw new Error('bottom offline');};
        fireEvent.change(screen.getByLabelText('合成.pdf 1頁の確認状態'),{target:{value:'pending'}});fireEvent.click(screen.getByRole('button',{name:'途中保存（未完了）'}));
        await waitFor(()=>assert.equal(postCalls.length,1));await waitFor(()=>assert.equal(store.getState().calculationResult,null));
        await waitFor(()=>assert(bottomCalls.length>=2));await waitFor(()=>assert.equal(screen.queryByText(/案件全体合計/),null));assert.equal(projectCalls[0][0],'p1');
        assert(screen.getByText('bottom offline'));
    });
    await test('real Approval save updates real bottom display from complete to pending subtotal after successful reload',async()=>{
        render(React.createElement(React.Fragment,null,React.createElement(Approval,{onClose(){}}),React.createElement(Bottom)));
        await screen.findByText(/案件全体合計/);await screen.findByLabelText('合成.pdf 1頁の確認状態');bottomGet=async()=>bottom(false);calculationGet=async()=>({data:calculation('p1','partial')});
        fireEvent.change(screen.getByLabelText('合成.pdf 1頁の確認状態'),{target:{value:'pending'}});fireEvent.click(screen.getByRole('button',{name:'途中保存（未完了）'}));
        await screen.findByLabelText('底受けの図面照合未完了');assert(screen.getByText(/案件全体の既知分小計/).textContent.includes('1.20'));assert.equal(screen.queryByText(/案件全体合計/),null);
        await waitFor(()=>assert.equal(store.getState().calculationResult.completion.status,'partial'));
    });
    const result={passed:true,check_count:checks.length,checks,mode:'Actual Zustand store and TSX components with synthetic APIs',limitations:['Not Vitest runner','No real API/database or browser','useCalculation hook-local result caching is a separate existing state path']};
    fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-sync-result.json'),JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result,null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
