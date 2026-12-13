import { describe, expect, it } from 'vitest';
import type { Member } from '@/store/useProjectStore';
import {
    buildRows, canSettleInReview, changesFor, changesForAll, confirmationReview, displayNumber, hasConfirmable, needsEvidenceRegistration, pendingEvidence,
    settleNote, settleReview, topOf, valuesOf,
} from './readingReviewModel';

function member(partial: Record<string, unknown>): Member {
    return { id: 'm1', type: 'FGB', name: 'FG1', floor_id: 'f', pos_x: 0, pos_y: 0, pos_z: 0, ...partial } as unknown as Member;
}
const placed = (direction: string) => ({ ai_extracted: { input_evidence: { placement: { direction } } } });

it('仮配置した腰壁の寸法と天端は、0.1mmの違いも照合できる', () => {
    const wall = member({ type: 'HRW', width: 10.0001, depth: 0.1201, height: 0.3001, pos_z: 0.15005 });
    const { a, b, h, top } = valuesOf(wall);
    expect([a, b, h, top].map(value => displayNumber(value, 'dimension'))).toEqual(['0.1201', '10.0001', '0.3001', '0.3001']);
    expect(settleNote(wall, '照合')).toContain('幅 0.1201・長さ 10.0001・高さ 0.3001・天端 0.3001');
    expect(displayNumber(-3.14159, 'position')).toBe('-3.142');
});

it('同符号の数量が一部でも未計算なら部分合計を見せず、計算済みの0は合計に使う', () => {
    const members = [member({}), member({ id: 'm2' })];
    const some = { m1: { area: 2, volume: 0 } };
    expect(buildRows(members, {}, some)[0]).toMatchObject({ area: null, volume: null });
    expect(buildRows(members, {}, { ...some, m2: { area: 0, volume: 0 } })[0]).toMatchObject({ area: 2, volume: 0 });
});

describe('梁を現場の言葉へ読み替える', () => {
    it('東西方向の梁は width が長さ、depth が幅', () => {
        expect(valuesOf(member({ width: 7.4, depth: 0.6, height: 2.55, ...placed('X') })))
            .toMatchObject({ a: 0.6, b: 7.4, h: 2.55 });
    });
    it('南北方向の梁は depth が長さ、width が幅', () => {
        expect(valuesOf(member({ width: 0.915, depth: 5.6, height: 2.61, ...placed('Y') })))
            .toMatchObject({ a: 0.915, b: 5.6, h: 2.61 });
    });
    it('長さが読めていない梁は長さを空にする（せいを長さに見せない）', () => {
        expect(valuesOf(member({ width: 0.3, depth: 0, height: 0.65, ...placed('X') })))
            .toMatchObject({ a: 0.3, b: null, h: 0.65 });
    });
    it('東西方向の梁の長さを入れると width が長さ、depth が幅になる', () => {
        const beam = member({ width: 0.3, depth: 0, height: 0.65, ...placed('X') });
        expect(changesFor(beam, 'b', 4.25)).toEqual({ width: 4.25, depth: 0.3 });
    });
    it('南北方向の梁の幅を直しても長さは変わらない', () => {
        const beam = member({ width: 0.9, depth: 5.6, height: 2.6, ...placed('Y') });
        expect(changesFor(beam, 'a', 0.915)).toEqual({ width: 0.915, depth: 5.6 });
    });
});

describe('天端', () => {
    it('読めていない天端は 0 に見せない', () => {
        const unread = member({ height: 2.4, ai_extracted: { level_source: 'unresolved' } });
        expect(topOf(unread)).toBeNull();
    });
    it('追加した直後の部材の天端は 0 に見せない', () => {
        expect(topOf(member({ height: 0.35, pos_z: 0 }))).toBeNull();
    });
    it('中心と高さから天端を出す', () => {
        expect(topOf(member({ height: 2.4, pos_z: -1.55 }))).toBeCloseTo(-0.35);
    });
    it('高さを変えても天端を保つ', () => {
        const beam = member({ width: 7.4, depth: 0.6, height: 2.4, pos_z: -1.35, ...placed('X') });
        const changes = changesFor(beam, 'h', 2.55) as { height: number; properties: { input_review: { level_value_m: number } } };
        expect(changes.height).toBe(2.55);
        expect(changes.properties.input_review.level_value_m).toBeCloseTo(-0.15);
    });
    it('天端が無いと確認の記録を作らない', () => {
        const unread = member({ height: 2.4, ai_extracted: { level_source: 'unresolved' } });
        expect(confirmationReview(unread, 'shop')).toBeNull();
    });
});

describe('保存の内容', () => {
    it('天端を変えても階段の段数などの属性を消さない', () => {
        const stair = member({ type: 'STR', height: 1.75, pos_z: 0.875, properties: { step_count: 10, riser: 175 } });
        const changes = changesFor(stair, 'top', 2.0) as { properties: Record<string, unknown> };
        expect(changes.properties).toMatchObject({ step_count: 10, riser: 175 });
    });
    it('貼り付けで幅と長さを同時に入れても両方残る', () => {
        const beam = member({ width: 7.4, depth: 0.6, height: 2.55, pos_z: -1.275 });
        expect(changesForAll(beam, [['a', 0.5], ['b', 6]])).toMatchObject({ width: 6, depth: 0.5 });
    });
});

describe('同じ符号をまとめる', () => {
    const a = member({ id: 'a', name: 'F1', type: 'FND', width: 2.3, depth: 2.7, height: 2.4, pos_z: -1.55 });
    const b = member({ id: 'b', name: 'F1', type: 'FND', width: 2.3, depth: 2.7, height: 2.4, pos_z: -1.55 });
    const c = member({ id: 'c', name: 'C1', type: 'COL', width: 1, depth: 1 });
    it('1 行にまとめ、問題のある符号を上に出す', () => {
        const rows = buildRows([a, b, c], { c: [{ code: 'MISSING', severity: 'error', message: '高さ', field: 'height' }] });
        expect(rows.map(row => row.name)).toEqual(['C1', 'F1']);
        expect(rows[1].members).toHaveLength(2);
        expect(rows[1].values.a).toBe(2.3);
    });
    it('値が違う項目は混在の印を付けて値を出さない', () => {
        const other = member({ id: 'd', name: 'F1', type: 'FND', width: 4.5, depth: 2.3, height: 2.4, pos_z: -1.55 });
        const [row] = buildRows([a, other], {});
        expect(row.mixed.a).toBe(true);
        expect(row.values.a).toBeNull();
        expect(row.mixed.h).toBe(false);
    });
});

describe('1 件ずつ根拠の登録が要る部材（まとめての確認から外す）', () => {
    const withIssues = (issues: Array<Record<string, unknown>>) =>
        member({ input_status: { evidence_review: { issues } } });

    it('確認で解決する項目（AI が読めなかった寸法・高さ・AI の申し送り）だけなら、外さない', () => {
        expect(needsEvidenceRegistration(withIssues([
            { id: 'a', code: 'depth', resolved: false, state: 'pending', resolution_kind: 'typed_input' },
            { id: 'b', code: '150+600の意味', resolved: false, state: 'pending', resolution_kind: 'typed_input' },
        ]))).toBe(false);
    });
    it('根拠の登録が要る項目が未解決で残っていれば、外す', () => {
        expect(needsEvidenceRegistration(withIssues([
            { id: 'a', code: 'depth', resolved: false, state: 'pending', resolution_kind: 'typed_input' },
            { id: 'c', code: 'tile.input_evidence', resolved: false, state: 'pending', resolution_kind: 'drawing_evidence' },
        ]))).toBe(true);
        // 種類の書かれていない古い応答の項目も、登録が要る方に数える（確認で通ると決めつけない）
        expect(needsEvidenceRegistration(withIssues([{ id: 'd', code: 'x', resolved: false, state: 'stale' }]))).toBe(true);
    });
    it('登録が済んでいても、根拠を登録する項目のある部材は外す（読取確認の確認は入力を書き換えるので、サーバーが断る）', () => {
        expect(needsEvidenceRegistration(withIssues([
            { id: 'c', code: 'tile.input_evidence', resolved: true, state: 'resolved', resolution_kind: 'drawing_evidence' },
        ]))).toBe(true);
    });
    it('項目の無い部材は、外さない', () => {
        expect(needsEvidenceRegistration(member({}))).toBe(false);
    });
});

describe('天端は、記録した高さの基準に合わせて読む（2026-11-12）', () => {
    const recorded = (reference: string | undefined, value: number, extra: Record<string, unknown> = {}) => member({
        height: 0.6, pos_z: 9, properties: { input_review: { level_reference: reference, level_value_m: value, level_datum: 'floor', ...extra } },
    });
    it('天端で記録した値はそのまま天端', () => {
        expect(topOf(recorded('top', -0.05))).toBe(-0.05);
        expect(topOf(recorded(undefined, -0.05))).toBe(-0.05);
    });
    it('下端・中心で記録した値は、高さから天端へ直す（そのまま天端にしない）', () => {
        expect(topOf(recorded('bottom', -0.65))).toBe(-0.05);
        expect(topOf(recorded('center', -0.35))).toBe(-0.05);
    });
    it('基準の分からない記録・階の床以外の起点・高さの無い部材は、天端を決めない', () => {
        expect(topOf(recorded('unknown', 1))).toBeNull();
        expect(topOf(recorded('top', 1, { level_datum: 'absolute' }))).toBeNull();
        expect(topOf(member({ height: 0, pos_z: 0, properties: { input_review: { level_reference: 'bottom', level_value_m: 0, level_datum: 'floor' } } }))).toBeNull();
    });
    it('読取確認の確認は、下端で記録した部材も天端へ直して記録する（中心の高さを変えない）', () => {
        const review = confirmationReview(recorded('bottom', -0.65, { dimensions_checked: false }), 'design');
        expect(review).toMatchObject({ level_reference: 'top', level_value_m: -0.05, level_datum: 'floor', dimensions_checked: true });
    });
});

describe('天端を直す保存は、照合の印を送らない（2026-11-12）', () => {
    it('印は送らず、ほかの記録はそのまま', () => {
        const checked = member({ height: 0.6, properties: { stairs: 3, input_review: {
            basis: 'design', note: '読取確認', dimensions_checked: true, position_checked: true,
            level_reference: 'top', level_value_m: 0, level_datum: 'floor',
        } } });
        const sent = changesFor(checked, 'top', -0.1).properties as Record<string, unknown>;
        const review = sent.input_review as Record<string, unknown>;
        expect(review).not.toHaveProperty('dimensions_checked');
        expect(review).not.toHaveProperty('position_checked');
        expect(review).toMatchObject({ basis: 'design', note: '読取確認', level_reference: 'top', level_value_m: -0.1 });
        expect(sent.stairs).toBe(3);
    });
});

describe('寸法の候補が食い違う部材を、読取確認の行で確かめる（2026-11-24 W1-e）', () => {
    const conflict = { id: 'c', code: 'dimensions.same_basis_conflict', message: '同じ採用区分に異なる寸法候補があります（高さ 0.75 ／ 高さ 0.8）',
        resolved: false, state: 'pending', resolution_kind: 'drawing_evidence' };
    const beam = (issues: unknown[], extra: Record<string, unknown> = {}) => member({
        width: 0.4, depth: 9, height: 0.75, pos_z: -0.455, source_drawing_id: 'd1', source_page: 1,
        ai_extracted: { level_source: 'read' }, input_status: { is_confirmed: false, evidence_review: { issues } }, ...extra });

    it('候補の食い違いだけの部材は片付けられる。ほかの記録の問題・原図の頁が無い部材は片付けられない', () => {
        expect(canSettleInReview(beam([conflict]))).toBe(true);
        expect(canSettleInReview(beam([conflict, { ...conflict, id: 't', code: 'tile.width' }]))).toBe(false);
        expect(canSettleInReview(beam([conflict], { source_drawing_id: null }))).toBe(false);
        expect(canSettleInReview(beam([]))).toBe(false);
        // 根拠を登録し終えて確認だけが残った部材も、ここで確認まで進められる
        const done = beam([{ ...conflict, resolved: true, state: 'resolved' }]);
        expect([canSettleInReview(done), pendingEvidence(done).length]).toEqual([true, 0]);
        // 失効した根拠は、片付いていない
        expect(pendingEvidence(beam([{ ...conflict, resolved: true, state: 'stale' }])).length).toBe(1);
    });
    it('行に食い違いの中身と直し方を出し、まとめての確認の対象から外す（同じ群の確認できる部材は残す）', () => {
        const [row] = buildRows([beam([conflict])], {});
        expect(row.severity).toBe(1);
        expect(row.flags[0]).toMatchObject({ code: 'EVIDENCE', severity: 'warn' });
        expect(row.flags[0].message).toContain('高さ 0.75 ／ 高さ 0.8');
        expect(row.flags[0].message).toContain('今の値で確かめた');
        expect(hasConfirmable(row)).toBe(false);
        const [group] = buildRows([beam([conflict]), member({ id: 'm2', width: 0.4, depth: 5, height: 0.75 })], {});
        expect(hasConfirmable(group)).toBe(true);
        const [other] = buildRows([beam([{ ...conflict, code: 'tile.width' }])], {});
        expect(other.flags[0].message).toContain('プロパティ欄');
        const [confirmed] = buildRows([beam([conflict], { input_status: { is_confirmed: true, evidence_review: { issues: [conflict] } } })], {});
        expect(confirmed.flags).toEqual([]);
    });
    it('人がプロパティ欄で書いた根拠・基準・高さは書き換えない。書いていなければ読取の文を入れる。ロック中は片付けられない', () => {
        const written = { basis: 'custom', note: '断面図 A で確認', level_reference: 'bottom', level_value_m: -0.83, level_datum: 'floor',
            dimensions_checked: true, position_checked: true };
        expect(settleReview(beam([conflict], { properties: { input_review: written } }), 'design')).toEqual(written);
        expect(settleReview(beam([conflict]), 'design')).toMatchObject({ basis: 'design', level_reference: 'top', level_value_m: -0.08, dimensions_checked: true });
        expect(canSettleInReview(beam([conflict], { is_locked: true }))).toBe(false);
    });
    it('根拠の文に、採った値と食い違いの中身を残す', () => {
        expect(settleNote(beam([conflict]), conflict.message)).toBe(
            '読取確認で図面と見比べ、今の値（幅 0.4・長さ 9・高さ 0.75・天端 -0.08）を採用。' + conflict.message);
    });
});
