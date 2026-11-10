// Actual TSX + JSDOM, synthetic data only. No network, browser, API or database.
const path = require('path');
const fs = require('fs');
const assert = require('node:assert/strict');
const Module = require('module');
const root = path.resolve(__dirname, '../../..');
const fromFrontend = Module.createRequire(path.join(root, 'frontend/package.json'));
const ts = fromFrontend('typescript');
const React = fromFrontend('react');
const { JSDOM } = fromFrontend('jsdom');
const dom = new JSDOM('<html><body></body></html>', { url: 'http://localhost/' });
global.window = dom.window;
global.document = dom.window.document;
Object.defineProperty(global, 'navigator', { value: dom.window.navigator, configurable: true });
global.HTMLElement = dom.window.HTMLElement;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { render, screen, cleanup, within, fireEvent, waitFor, act } = fromFrontend('@testing-library/react');
let current, approved, response, error, calls, projects, load, post, saved, storeProject, bottomData;
const originalLoad = Module._load;
Module._load = function(name, parent, isMain) {
    if (name === 'next/navigation') return { useRouter: () => ({ push() {} }) };
    if (name === 'next/link') return { __esModule: true, default: ({ children, ...props }) => React.createElement('a', props, children) };
    if (name === '@/services/api' || name === '../services/api') return { projectsApi: {
        drawingCoverage: (...args) => load(...args),
        confirmDrawingCoverage: async (...args) => { calls.push(args); return post(...args); },
        list: async () => ({ data: { projects } }),
    }, bottomFormworkApi: { get: async () => bottomData }, calculationApi: {}, auditApi: {} };
    if (name === '@/store/useProjectStore') return { useProjectStore: () => {
        storeProject.settings.status = approved ? 'approved' : 'draft';
        return { currentProject: storeProject, calculationResult: null, selectedMemberIds: [], setSelection() {}, setCurrentFloor() {} };
    } };
    if (name === '@/store/useAuthStore') return { useAuthStore: () => ({ user: null, checkAuth() {} }) };
    if (name === '@/constants/errorMessages') return { formatApiError: error => error.response?.data?.detail ?? String(error), notifyApiError() { throw new Error('Unexpected API error'); } };
    if (name === '@/constants/terms') return { TERMS: { stale: '要再計算', adopted: '提出する数量（採用値）', adoptedShort: '提出する数量' } };
    if (name === '@/features/calculation/reportQuantity') return { reportQuantityLabel: component('frontend/src/features/calculation/reportQuantity.ts', 'reportQuantityLabel') };
    if (name === '@/hooks/useEscapeToClose') return { useEscapeToClose: component('frontend/src/hooks/useEscapeToClose.ts', 'useEscapeToClose') };
    if (name === 'sonner') return { toast: {} };
    return originalLoad.call(this, name, parent, isMain);
};
function component(rel, name) {
    const sourcePath = path.join(root, rel);
    const compiled = ts.transpileModule(fs.readFileSync(sourcePath, 'utf8'), { compilerOptions: {
        module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
    }, reportDiagnostics: true });
    assert.equal(compiled.diagnostics.filter(d => d.category === ts.DiagnosticCategory.Error).length, 0);
    const mod = new Module(sourcePath, module); mod.filename = sourcePath;
    mod.paths = Module._nodeModulePaths(path.dirname(sourcePath)); mod._compile(compiled.outputText, sourcePath);
    return mod.exports[name];
}
const Review = component('frontend/src/components/DrawingCoverageReview.tsx', 'DrawingCoverageReview');
const Page = component('frontend/src/app/projects/page.tsx', 'default');
const Bottom = component('frontend/src/components/spreadsheet/BottomFormworkPanel.tsx', 'BottomFormworkPanel');
const CalculationModal = component('frontend/src/components/CalculationModal.tsx', 'CalculationModal');
const fixture = {
    version: 2, fingerprint: 'f1', required: true, is_confirmed: false, review_state: 'none',
    summary: { total_page_count: 2, reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 2, failed_page_count: 0, unresolved_page_count: 2 },
    issues: ['未確認の頁があります'], pages: [
        { drawing_id: 'd1', page: 1, filename: '基礎.pdf', member_count: 2, status: 'pending', note: '', content_sha256: 'h1', classification_role: 'foundation', classification_failed: false },
        { drawing_id: 'd2', page: 1, filename: '土間.pdf', member_count: 0, status: 'pending', note: '', content_sha256: 'h2', classification_role: null, classification_failed: false },
    ], possible_duplicates: [['m1','m2']], unassigned_count: 1, review: null,
};
function reset() {
    storeProject = { id: 'p1', settings: { status: 'draft' }, floors: [{ members: [{ id: 'm1', name: '基礎FG1' }, { id: 'm2', name: '土間FG1' }] }] };
    current = structuredClone(fixture); approved = false; calls = []; saved = 0; error = null; response = null; projects = [];
    load = async () => current;
    post = async (_id, body) => {
        if (error) throw error;
        return response ?? { ...current, fingerprint: 'f2', is_confirmed: body.checked, review_state: 'current',
            review: { note: body.note }, pages: current.pages.map((p, i) => ({...p, ...body.pages[i]})) };
    };
}
const change = (name, value) => fireEvent.change(screen.getByLabelText(name), { target: { value } });
const page = (name, status, note) => { change(`${name} 1頁の確認状態`, status); change(`${name} 1頁の確認根拠`, note); };
const full = () => screen.getByRole('button', { name: '全頁を確認して照合完了' });
const draft = () => screen.getByRole('button', { name: '途中保存（未完了）' });
async function open(id = 'p1') {
    const view = render(React.createElement(Review, { projectId: id, onSaved: () => { saved++; } }));
    await screen.findByLabelText('図面全体の照合根拠'); return view;
}
async function fill() {
    page('基礎.pdf', 'reviewed', '原図の全部材と照合'); page('土間.pdf', 'excluded', '表紙のみ');
    change('図面全体の照合根拠', '全2頁の範囲と重複を照合'); fireEvent.click(screen.getByRole('checkbox'));
}
const checks = [];
async function test(name, fn) {
    reset(); try { await fn(); checks.push({ name, passed: true }); } finally { cleanup(); }
}
(async () => {
    await test('pending pages, zero-member page, duplicate names, explicit image route, no blanket confirmation', async () => {
        await open(); assert(screen.getByText('基礎FG1 / 土間FG1'));
        assert.equal(screen.getByRole('link', { name: '土間.pdf — 1頁' }).getAttribute('href'), '/api/projects/p1/drawings/d2/pages/1/image');
        change('図面全体の照合根拠', 'blanket'); assert(full().disabled); assert(screen.getByRole('checkbox').disabled); assert.equal(calls.length, 0);
        fs.writeFileSync(path.join(__dirname, 'page-coverage-pending-dom.html'), document.documentElement.outerHTML);
    });
    await test('partial save includes every page, checked false and only explicit state', async () => {
        await open(); page('基礎.pdf','reviewed','原図を確認'); fireEvent.click(draft());
        await screen.findByText('途中保存しました。図面全体の照合完了にはしていません。');
        assert.deepEqual(calls[0], ['p1', { fingerprint: 'f1', checked: false, note: '', pages: [
            {drawing_id:'d1',page:1,status:'reviewed',note:'原図を確認'}, {drawing_id:'d2',page:1,status:'pending',note:''},
        ] }]); assert.equal(saved, 1); assert(full().disabled);
    });
    await test('reviewed/excluded/failed need individual reason; failed may be saved but not finalized', async () => {
        await open(); for (const status of ['reviewed','excluded','failed']) { page('土間.pdf',status,'   '); assert(draft().disabled); assert(full().disabled); }
        page('土間.pdf','failed','判読不能'); assert(!draft().disabled); assert(full().disabled);
        fireEvent.click(draft()); await waitFor(() => assert.equal(saved, 1)); assert.equal(calls[0][1].pages[1].status, 'failed');
    });
    await test('cannot exclude pages with linked members even under synthetic event', async () => {
        await open(); assert(screen.getByLabelText('基礎.pdf 1頁の確認状態').querySelector('option[value=excluded]').disabled);
        page('基礎.pdf','excluded','無視しない'); assert(draft().disabled); assert(full().disabled);
    });
    await test('AI classification failure stays separate from explicit human review', async () => {
        current.pages[1] = {...current.pages[1],classification_failed:true,status:'failed',note:'画像未確認'};
        await open(); assert.equal(screen.getByLabelText('土間.pdf 1頁の確認状態').value,'failed'); assert(full().disabled);
        await fill(); assert(screen.getByText('分類失敗（人の原図確認とは別）')); assert(!full().disabled);
    });
    for (const state of ['legacy','stale']) await test(`${state} preserves reference note, issues and pending states`, async () => {
        current.review_state = state; current.review={note:'旧確認根拠'}; current.issues=['再確認してください'];
        await open(); assert.equal(screen.getByLabelText('図面全体の照合根拠').value,'旧確認根拠');
        assert.equal(screen.getByLabelText('基礎.pdf 1頁の確認状態').value,'pending'); assert(screen.getByText('再確認してください')); assert(full().disabled);
    });
    await test('final save requires all terminal states and global evidence; returned fingerprint is used', async () => {
        await open(); await fill(); fireEvent.click(full()); await screen.findByText(/図面全体を照合済み/);
        assert.equal(calls[0][1].checked,true); assert.deepEqual(calls[0][1].pages.map(p=>p.status),['reviewed','excluded']);
        assert.equal(saved,1); fireEvent.click(draft()); await waitFor(() => assert.equal(calls.length,2)); assert.equal(calls[1][1].fingerprint,'f2');
        await waitFor(() => assert.equal(saved,2));
    });
    await test('409 never reports success, preserves draft, resets checkbox and permits explicit reload', async () => {
        error={response:{status:409,data:{detail:'他の確認が更新されました。再照合してください'}}};
        await open(); await fill(); fireEvent.click(full()); await screen.findByRole('alert'); assert.equal(saved,0);
        assert.equal(screen.getByLabelText('基礎.pdf 1頁の確認状態').value,'reviewed'); assert(!screen.getByRole('checkbox').checked);
        fireEvent.click(screen.getByRole('button',{name:'未保存の編集を破棄して再取得'}));
        await waitFor(() => assert.equal(screen.getByLabelText('基礎.pdf 1頁の確認状態').value,'pending'));
    });
    await test('editing revokes checkbox; in-flight duplicate save cannot submit again', async () => {
        let resolve; post = () => new Promise(done=>{resolve=done;}); await open(); await fill();
        change('土間.pdf 1頁の確認根拠','表紙と凡例'); assert(!screen.getByRole('checkbox').checked);
        fireEvent.click(screen.getByRole('checkbox')); const button=full(); fireEvent.click(button); fireEvent.click(button);
        assert.equal(calls.length,1); assert(screen.getByLabelText('基礎.pdf 1頁の確認状態').disabled);
        await act(async()=>{resolve(current);});
    });
    await test('approved project disables all mutations and preserves saved evidence', async () => {
        approved=true; current.review={note:'承認時根拠'}; await open(); assert(screen.getByText(/先に承認を解除/));
        for (const control of [...screen.getAllByRole('textbox'),...screen.getAllByRole('combobox'),...screen.getAllByRole('checkbox')]) assert(control.disabled);
        assert.equal(screen.getByLabelText('図面全体の照合根拠').value,'承認時根拠'); assert(draft().disabled); assert(full().disabled); assert.equal(calls.length,0);
    });
    await test('no drawings retains existing message and offers no confirmation', async () => {
        current.required=false;current.pages=[]; render(React.createElement(Review,{projectId:'p1',onSaved(){}}));
        await screen.findByText('保存された照合対象の図面はありません。'); assert.equal(screen.queryByRole('button'),null);
    });
    await test('late load from previous project is ignored', async () => {
        let resolve; load=id=>id==='old'?new Promise(done=>{resolve=done;}):Promise.resolve({...fixture,required:false,pages:[]});
        const view=render(React.createElement(Review,{projectId:'old',onSaved(){}}));
        view.rerender(React.createElement(Review,{projectId:'new',onSaved(){}})); await screen.findByText('保存された照合対象の図面はありません。');
        await act(async()=>{resolve(fixture);}); assert.equal(screen.queryByRole('link'),null);
    });
    await test('late save from previous project neither overwrites next project nor calls old completion', async () => {
        let resolve; post=()=>new Promise(done=>{resolve=done;}); const view=await open('old'); await fill(); fireEvent.click(full());
        current={...fixture,required:false,pages:[]}; view.rerender(React.createElement(Review,{projectId:'new',onSaved(){saved++;}}));
        await screen.findByText('保存された照合対象の図面はありません。'); await act(async()=>{resolve(fixture);});
        assert.equal(screen.queryByRole('link'),null); assert.equal(saved,0);
    });
    await test('many pages keep individually keyed controls in scrollable list', async () => {
        current.pages=Array.from({length:30},(_,i)=>({...fixture.pages[0],page:i+1}));current.summary.total_page_count=30;current.summary.pending_page_count=30;current.summary.unresolved_page_count=30;
        await open();assert.equal(screen.getAllByRole('combobox').length,30);assert(screen.getByLabelText('頁ごとの照合').className.includes('overflow-y-auto'));
        fs.writeFileSync(path.join(__dirname,'page-coverage-many-dom.html'),document.documentElement.outerHTML);
    });
    await test('list separates missing/failed pages from member counts and retains safe subtotal', async () => {
        projects=[{id:'coverage',name:'図面再確認',created_at:'2026-11-09',calculation_status:'partial',total_formwork_area:4,total_concrete_volume:.001,
            completion:{status:'partial',calculated_count:1,excluded_count:0,unconfirmed_count:0,drawing_coverage:{status:'partial',review_state:'stale',...fixture.summary,pending_page_count:2,failed_page_count:1,issues:['図面が変更されたため再照合してください']}}}];
        render(React.createElement(Page)); const card=within((await screen.findByText('図面再確認')).closest('[data-testid=project-card]'));
        for(const label of ['図面未確認 2頁・確認不能 1頁','図面が変更されたため再照合してください','未計算 0件・未確認 0件','型枠面積（小計）','4.00 m²','0.001 m³'])assert(card.getByText(label));
        assert.equal(card.queryByText('✓ 計算済み'),null);
        fs.writeFileSync(path.join(__dirname,'project-coverage-partial-dom.html'),document.documentElement.outerHTML);
    });
    await test('list no-drawing and complete-coverage cases do not invent missing pages', async () => {
        projects=[{id:'complete',name:'照合済み',created_at:'2026-11-09',calculation_status:'calculated',total_formwork_area:0,total_concrete_volume:0,
            completion:{status:'complete',calculated_count:1,excluded_count:0,unconfirmed_count:0,drawing_coverage:{status:'complete',review_state:'current',...fixture.summary,pending_page_count:0,issues:[]}}},
            {id:'no',name:'図面なし',created_at:'2026-11-09',calculation_status:'not_calculated',total_formwork_area:null,total_concrete_volume:null}];
        render(React.createElement(Page));await screen.findByText('照合済み'); assert.equal(screen.queryByLabelText('図面照合の未完了'),null);
        assert(screen.getByText('0.000 m³'));const card=within(screen.getByText('図面なし').closest('[data-testid=project-card]'));assert.equal(card.queryByText('0.000 m³'),null);
    });
    function bottomRow(id, floor, value) { return {member_id:id,member_name:id,member_type:'GIR',floor_id:floor,floor_name:floor,
        bottom_formwork:{version:1,source:'geometry_b',basis:'physical_before_safety_factor',gross_area_m2:value??0,contact_deduction_m2:0,opening_deduction_m2:0,excluded_area_m2:0,net_area_m2:value,status:value===null?'unavailable':'complete',reason_codes:[],calculation_run:'synthetic'}}; }
    function bottomFixture() { return {project_id:'p1',rows:[bottomRow('B1','1F',1.2),bottomRow('B2','2F',0)],
        summary:{known_area_m2:1.2,total_area_m2:null,unavailable_count:0,member_count:2},by_floor:[
            {floor_id:'1F',floor_name:'1F',known_area_m2:1.2,total_area_m2:null,unavailable_count:0,member_count:1},
            {floor_id:'2F',floor_name:'2F',known_area_m2:0,total_area_m2:null,unavailable_count:0,member_count:1}],stale_warning:null,
        drawing_coverage:{status:'partial',review_state:'stale',...fixture.summary,total_page_count:3,pending_page_count:2,failed_page_count:1,unresolved_page_count:3,issues:['図面が変更されたため再照合してください']}}; }
    await test('bottom panel keeps project/floor/filter subtotals for unreviewed drawings even with complete member calculations', async()=>{
        bottomData=bottomFixture();render(React.createElement(Bottom));await screen.findByLabelText('底受けの図面照合未完了');
        assert(screen.getByText('図面未確認 2頁・確認不能 1頁（全3頁）'));assert(screen.getByText('図面が変更されたため再照合してください'));
        assert(screen.getByText(/案件全体の既知分小計/).textContent.includes('1.20 ㎡'));assert(screen.getByText(/絞込の既知分小計/).textContent.includes('1.20 ㎡'));
        assert(screen.getByText(/1F 既知分小計/).textContent.includes('1.20 ㎡'));
        fs.writeFileSync(path.join(__dirname,'bottom-coverage-partial-dom.html'),document.documentElement.outerHTML);
        change('底受けの階で絞込','2F');assert(screen.getByText(/絞込の既知分小計/).textContent.includes('0.00 ㎡'));assert.equal(screen.queryByText(/絞込合計/),null);
        assert(screen.getByLabelText('底受けの図面照合未完了'));
    });
    await test('complete drawing coverage retains bottom total and true zero', async()=>{
        bottomData=bottomFixture();bottomData.rows=[bottomRow('B0','1F',0)];bottomData.summary={known_area_m2:0,total_area_m2:0,unavailable_count:0,member_count:1};
        bottomData.by_floor=[{floor_id:'1F',floor_name:'1F',...bottomData.summary}];bottomData.drawing_coverage.status='complete';bottomData.drawing_coverage.issues=[];
        render(React.createElement(Bottom));await screen.findByRole('button',{name:'B0'});assert.equal(screen.queryByLabelText('底受けの図面照合未完了'),null);
        for(const regex of [/案件全体合計/,/絞込合計/,/1F 合計/])assert(screen.getByText(regex).textContent.includes('0.00 ㎡'));
    });
    await test('bottom without drawing coverage preserves old known/unknown and filtered total behavior', async()=>{
        bottomData=bottomFixture();delete bottomData.drawing_coverage;bottomData.rows.push(bottomRow('B3','2F',null));bottomData.summary.unavailable_count=1;bottomData.summary.member_count=3;
        render(React.createElement(Bottom));await screen.findByRole('button',{name:'B3'});assert.equal(screen.queryByLabelText('底受けの図面照合未完了'),null);
        assert(within(screen.getByRole('button',{name:'B3'}).closest('tr')).getByText('—'));
        assert(screen.getByText(/案件全体の既知分小計/).textContent.includes('未確定 1件'));
        change('底受けの階で絞込','1F');assert(screen.getByText(/絞込合計/).textContent.includes('1.20 ㎡'));
    });
    function calculationFixture(excluded=0,unconfirmed=0){return {project_id:'p1',total_formwork_area:12.5,total_concrete_volume:5.25,by_floor:{},by_type:{},details:[],
        completion:{status:'partial',calculated_count:1,excluded_count:excluded,unconfirmed_count:unconfirmed,drawing_coverage:{status:'partial',review_state:'stale',...fixture.summary,total_page_count:3,pending_page_count:2,failed_page_count:1,unresolved_page_count:3,issues:['図面が変更されたため再照合してください']}}};}
    function showCalculation(result){return render(React.createElement(CalculationModal,{isOpen:true,onClose(){},result,isLoading:false}));}
    await test('calculation modal with page-only incompleteness shows page reasons and review instructions without requiring recalculation',async()=>{
        showCalculation(calculationFixture());const warning=screen.getByLabelText('積算の未完了理由');
        assert(warning.textContent.includes('図面未確認 2頁 / 確認不能 1頁（全3頁）'));assert(warning.textContent.includes('図面が変更されたため再照合してください'));
        assert(warning.textContent.includes('全体確認を完了してください'));assert(!warning.textContent.includes('再計算'));
        assert(screen.getByText('計算済み型枠面積 小計（未完了）'));assert(screen.getByText('12.50'));
        fs.writeFileSync(path.join(__dirname,'calculation-coverage-partial-dom.html'),document.documentElement.outerHTML);
    });
    await test('calculation modal separates member review/recalculation from page review when both remain',async()=>{
        showCalculation(calculationFixture(1,2));const warning=screen.getByLabelText('積算の未完了理由');
        for(const text of ['未計算 1件 / 入力未確認 2件','必要な入力修正・再計算','図面未確認 2頁 / 確認不能 1頁','全体確認を完了してください'])assert(warning.textContent.includes(text));
    });
    await test('calculation modal without drawing coverage retains member guidance without inventing page issues',async()=>{
        const result=calculationFixture(1,0);delete result.completion.drawing_coverage;showCalculation(result);const warning=screen.getByLabelText('積算の未完了理由');
        assert(warning.textContent.includes('必要な入力修正・再計算'));assert(!warning.textContent.includes('図面未確認'));assert(!warning.textContent.includes('全体確認を完了してください'));
    });
    const result={passed:true,check_count:checks.length,checks,mode:'Actual TSX rendered in JSDOM with synthetic API/store stand-ins',limitations:['Not the Vitest runner','No real browser or viewport/layout checks','No real API or database calls']};
    fs.writeFileSync(path.join(__dirname,'frontend-page-coverage-dom-result.json'),JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result,null,2));
})().catch(error=>{console.error(error);process.exitCode=1;});
