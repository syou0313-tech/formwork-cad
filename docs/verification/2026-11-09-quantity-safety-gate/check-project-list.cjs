// Windows-compatible DOM smoke test of the actual TSX; no API or live browser requests.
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
const { render, screen, cleanup, within } = fromFrontend('@testing-library/react');
let projects = [];
const originalLoad = Module._load;
Module._load = function(name, parent, isMain) {
    if (name === 'next/navigation') return { useRouter: () => ({ push() {} }) };
    if (name === 'next/link') return { __esModule: true, default: ({ children, ...props }) => React.createElement('a', props, children) };
    if (name === '@/services/api') return { projectsApi: { list: async () => ({ data: { projects } }) } };
    if (name === '@/store/useAuthStore') return { useAuthStore: () => ({ user: null, checkAuth() {} }) };
    if (name === '@/constants/errorMessages') return { notifyApiError() { throw new Error('Unexpected API error'); } };
    if (name === '@/constants/terms') return { TERMS: { stale: '要再計算' } };
    if (name === 'sonner') return { toast: {} };
    return originalLoad.call(this, name, parent, isMain);
};
const sourcePath = path.join(root, 'frontend/src/app/projects/page.tsx');
const source = fs.readFileSync(sourcePath, 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
    jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
}, reportDiagnostics: true });
assert.equal(compiled.diagnostics.filter(d => d.category === ts.DiagnosticCategory.Error).length, 0);
const pageModule = new Module(sourcePath, module);
pageModule.filename = sourcePath;
pageModule.paths = Module._nodeModulePaths(path.dirname(sourcePath));
pageModule._compile(compiled.outputText, sourcePath);
const Page = pageModule.exports.default;
(async () => {
    projects = [{ id: 'partial', name: '部分計算', created_at: '2026-11-09', calculation_status: 'partial',
        total_formwork_area: 4, total_concrete_volume: .001,
        completion: { status: 'partial', calculated_count: 1, excluded_count: 1, unconfirmed_count: 2 } }];
    render(React.createElement(Page));
    await screen.findByText('未確定・一部計算');
    for (const label of ['型枠面積（小計）', 'コンクリート（小計）', '未計算 1件・未確認 2件', '0.001 m³']) assert(screen.getByText(label));
    assert.equal(within(screen.getByText('部分計算').closest('[data-testid=project-card]')).queryByText('✓ 計算済み'), null);
    if (process.env.CAD_CAPTURE_DOM) fs.writeFileSync(path.join(__dirname, 'partial-dom.html'), document.documentElement.outerHTML);
    cleanup();
    projects = [{ id: 'zero', name: 'ゼロ保存済み', created_at: '2026-11-09', calculation_status: 'calculated',
        total_formwork_area: 0, total_concrete_volume: 0 }, { id: 'missing', name: '未保存', created_at: '2026-11-09',
        calculation_status: 'not_calculated', total_formwork_area: null, total_concrete_volume: null }];
    render(React.createElement(Page));
    await screen.findByText('ゼロ保存済み');
    assert(screen.getByText('0.00 m²'));
    assert(screen.getByText('0.000 m³'));
    assert(within(screen.getByText('未保存').closest('[data-testid=project-card]')).getByText('未計算'));
    const missingCard = screen.getByText('未保存').closest('a');
    assert(!missingCard.textContent.includes('0.000 m³'));
    if (process.env.CAD_CAPTURE_DOM) fs.writeFileSync(path.join(__dirname, 'zero-dom.html'), document.documentElement.outerHTML);
    cleanup();
    const result = { passed: true, checks: 2, mode: 'actual TSX rendered in JSDOM with API/auth stand-ins',
        limitations: ['Not Vitest runner', 'No browser viewport/layout verification', 'No real API requests'] };
    fs.writeFileSync(path.join(__dirname, 'frontend-dom-result.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result));
})().catch(error => { console.error(error); process.exitCode = 1; });
