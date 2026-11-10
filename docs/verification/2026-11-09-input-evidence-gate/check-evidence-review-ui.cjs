// Actual review-form TSX with synthetic API responses only. No application server or database.
const fs = require('fs'), path = require('path'), Module = require('module'), assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../../..');
const req = Module.createRequire(path.join(root, 'frontend/package.json'));
const ts = req('typescript'), React = req('react'), { JSDOM } = req('jsdom');
const dom = new JSDOM('<html><body></body></html>', { url: 'http://localhost/' });
global.window = dom.window; global.document = dom.window.document;
Object.defineProperty(global, 'navigator', { value: dom.window.navigator, configurable: true });
global.HTMLElement = dom.window.HTMLElement; global.IS_REACT_ACT_ENVIRONMENT = true;
const { render, screen, fireEvent, waitFor, cleanup } = req('@testing-library/react');
let submit, register;
const original = Module._load;
Module._load = function(name, parent, isMain) {
    if (name === '@/store/useProjectStore') return { useProjectStore: () => ({
        currentProject: { id: 'synthetic-project', quantity_basis: 'design' },
        submitMemberReview: (...args) => submit(...args),
        resolveMemberEvidence: (...args) => register(...args),
    }) };
    return original.call(this, name, parent, isMain);
};
const filename = path.join(root, 'frontend/src/components/MemberInputReviewForm.tsx');
const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { fileName: filename, compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
} });
const mod = new Module(filename, module); mod.filename = filename; mod.paths = Module._nodeModulePaths(path.dirname(filename));
mod._compile(compiled.outputText, filename);
const Review = mod.exports.MemberInputReviewForm;
const issues = [
    { id: 'synthetic-depth', code: 'unresolved_field', message: '奥行の読取値と平面Y寸法、隣接する別部材の寸法線との対応が未解決', resolved: false, state: 'pending' },
    { id: 'synthetic-candidate', code: 'candidate_conflict', message: '同じ設計区分に800×1600と750×750の候補があり、対象部材と候補の採否が未解決', resolved: false, state: 'pending' },
];
let saved = { id: 'synthetic-member', name: '合成部材F2', type: 'FND', width: .8, depth: 1.6, height: .45,
    pos_x: 1, pos_y: 2, pos_z: 0, offset_x: 0, offset_y: 0, source_drawing_id: 'synthetic-drawing', source_page: 2,
    properties: { input_review: { basis: 'design', note: '合成基礎伏図2頁の対象部材。実案件ではありません。', level_reference: 'top', level_value_m: 0, level_datum: 'floor', dimensions_checked: false, position_checked: false } },
    input_status: { required_fields: ['width','depth','height'], missing_fields: [], issues: [], confirmation_required: true,
        can_confirm: false, is_confirmed: false, input_fingerprint: 'synthetic-context-1', quantity_blocking: true,
        evidence_review: { context_fingerprint: 'synthetic-context-1', issues, pending_count: 2, quantity_blocking: true } } };
const drawings = [{ id: 'synthetic-drawing', filename: '合成_基礎伏図_部材・寸法線対応を確認するための検証用.pdf', page_count: 3 }];
const change = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const button = name => screen.getByRole('button', { name });
const snapshots = [];
function snapshot(name) {
    const source = document.querySelector('[aria-label="採用入力と原図確認"]');
    const clone = source.cloneNode(true);
    [...source.querySelectorAll('input,textarea,select')].forEach((control, index) => {
        const target = clone.querySelectorAll('input,textarea,select')[index];
        if (control.tagName === 'TEXTAREA') target.textContent = control.value;
        else if (control.tagName === 'SELECT') [...target.options].forEach((option, i) => option.toggleAttribute('selected', control.options[i].selected));
        else { target.setAttribute('value', control.value); target.toggleAttribute('checked', control.checked); }
    });
    fs.writeFileSync(path.join(__dirname, 'evidence-' + name + '-dom.html'), clone.outerHTML + '\n');
    snapshots.push(name);
}
(async () => {
    submit = async (_id, updates, options) => {
        assert.equal(options.confirm, false);
        saved = { ...saved, ...updates, input_status: { ...saved.input_status, input_fingerprint: 'synthetic-context-2',
            evidence_review: { ...saved.input_status.evidence_review, context_fingerprint: 'synthetic-context-2' } } };
        return saved;
    };
    register = async (_id, entries, context) => {
        assert.equal(context, saved.input_status.evidence_review.context_fingerprint);
        const next = saved.input_status.evidence_review.issues.map(issue => {
            const record = entries.find(entry => entry.issue_id === issue.id);
            return record ? { ...issue, resolved: true, state: 'resolved', resolution: { ...record, user_id: 'synthetic-reviewer', registered_at: '2026-11-09' } } : issue;
        });
        saved = { ...saved, input_status: { ...saved.input_status, evidence_review: { ...saved.input_status.evidence_review,
            issues: next, pending_count: next.filter(issue => !issue.resolved).length, quantity_blocking: next.some(issue => !issue.resolved) } } };
        return saved;
    };
    const view = render(React.createElement(Review, { member: saved, drawings }));
    change('幅（X寸法） (m)', '.9');
    assert(button('照合して確認済みにする').disabled);
    snapshot('dirty');
    fireEvent.click(button('入力を保存'));
    await screen.findByText('入力を保存しました。確認済みにはしていません。');
    assert(!screen.getByLabelText('項目 1 の根拠').disabled);
    snapshot('saved');
    change('項目 1 の根拠', '合成図面2頁の対象部材の寸法線と通り芯を確認。X方向900、Y方向1600を採用し、隣接する柱の750は対象外とした。');
    fireEvent.click(button('項目 1 の根拠を登録'));
    await screen.findByText(/前回登録の根拠:/);
    assert(button('照合して確認済みにする').disabled);
    snapshot('partial');
    change('項目 2 の根拠', '800×1600は修正前の候補、750×750は隣接柱の候補。保存した900×1600を対象部材の寸法線との対応に基づき採用する。');
    fireEvent.click(button('項目 2 の根拠を登録'));
    await waitFor(() => assert(!button('照合して確認済みにする').disabled));
    snapshot('resolved');
    saved = { ...saved, width: 1, input_status: { ...saved.input_status, input_fingerprint: 'synthetic-context-3',
        evidence_review: { ...saved.input_status.evidence_review, context_fingerprint: 'synthetic-context-3',
            pending_count: 2, quantity_blocking: true, issues: saved.input_status.evidence_review.issues.map(issue => ({ ...issue, resolved: false, state: 'stale' })) } } };
    view.rerender(React.createElement(Review, { member: saved, drawings }));
    assert(button('照合して確認済みにする').disabled);
    snapshot('stale');
    register = async () => null; // Store returns null after an actual 409 or registration failure; separate Vitest verifies the store path.
    change('項目 1 の根拠', '旧入力の根拠では確定しない。競合時の表示を検証する合成説明。');
    fireEvent.click(button('項目 1 の根拠を登録'));
    await screen.findByText(/根拠の登録を確認できませんでした/);
    assert(button('照合して確認済みにする').disabled);
    snapshot('conflict');
    cleanup();

    let typedChecks = 0;
    for (const code of ['level.reference', 'variable_height', 'dimensions.basis']) {
        const typed = { ...saved, source_drawing_id: null, source_page: null, input_status: {
            ...saved.input_status, evidence_review: { ...saved.input_status.evidence_review,
                issues: [{ id: 'typed', code, message: '専用入力で確認', resolved: false, state: 'pending', resolution_kind: 'typed_input' }],
                pending_count: 1,
            },
        } };
        let calls = 0;
        submit = async (_id, updates, options) => {
            assert.equal(options.confirm, true); calls++;
            return { ...typed, ...updates, input_status: { ...typed.input_status, is_confirmed: true } };
        };
        render(React.createElement(Review, { member: typed, drawings: [] }));
        assert.equal(screen.queryByLabelText('保存済み入力の項目別根拠'), null);
        change('階基準からの標高 (m)', '-.35');
        change('形状の補足', '合成の専用形状入力で検証済み。');
        screen.getAllByRole('checkbox').forEach(box => fireEvent.click(box));
        assert(!button('照合して確認済みにする').disabled);
        fireEvent.click(button('照合して確認済みにする'));
        await screen.findByText(/原図との照合を確認済みとして保存しました/);
        assert.equal(calls, 1); typedChecks++; cleanup();
    }
    const mixed = { ...saved, input_status: { ...saved.input_status, evidence_review: {
        ...saved.input_status.evidence_review, pending_count: 2,
        issues: [issues[0], { id: 'typed-level', code: 'level.reference', message: '専用入力で標高を確認', resolved: false, state: 'pending', resolution_kind: 'typed_input' }],
    } } };
    render(React.createElement(Review, { member: mixed, drawings }));
    assert(screen.getByLabelText('項目 1 の根拠'));
    assert.equal(screen.queryByLabelText('項目 2 の根拠'), null);
    assert(button('照合して確認済みにする').disabled);
    typedChecks++; cleanup();

    const result = { passed: true, snapshots, typed_input_checks: typedChecks, mode: 'Actual React TSX + JSDOM; synthetic responses only', limitations: [
        '409 response-to-store behavior is covered separately by Vitest; this harness uses its null result.',
        'No live application, customer drawing, network or database.',
    ] };
    fs.writeFileSync(path.join(__dirname, 'frontend-evidence-review-dom.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result));
})().catch(error => { console.error(error); process.exitCode = 1; });
