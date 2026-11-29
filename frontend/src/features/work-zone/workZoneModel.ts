/**
 * 工区（施工の範囲）の画面の決まり（板 T-K0・決定 24・2026-11-29）。DOM に触れない関数だけ（試験で固定する）。
 *
 * 問いの文・選んだ範囲の呼び名はサーバー（services/work_zones.py の question_texts）が作る。ここは入力の下書きと、
 * 送る形・送る前の検査（サーバーと同じ決まり）・工区の呼び名だけ。
 */
import type { WorkZoneAxis, WorkZoneBody, WorkZoneReport, WorkZoneSpec } from '@/services/api';

export const SELECT_BOTH = 'both';
export const STRADDLE_PRORATE = 'prorate_length';
/** サーバーの STRADDLE_LABELS と同じ文（境をまたぐ部材の扱いは今は 1 つだけ） */
export const STRADDLE_OPTIONS: Array<{ value: string; label: string }> = [
    { value: STRADDLE_PRORATE, label: '境で切って、境に直交する長さで分ける（境の線の上の柱・梁は半分ずつ）' },
];

export interface WorkZoneDraft {
    axis: WorkZoneAxis;
    grid: string;
    firstName: string;
    firstToward: string;
    secondName: string;
    secondToward: string;
    selected: string;
    straddle: string;
}

export const EMPTY_DRAFT: WorkZoneDraft = {
    axis: 'X', grid: '', firstName: 'A', firstToward: '', secondName: 'B', secondToward: '',
    selected: SELECT_BOTH, straddle: STRADDLE_PRORATE,
};

function isSpec(spec: WorkZoneReport['spec']): spec is WorkZoneSpec {
    const s = spec as Partial<WorkZoneSpec> | null;
    return !!s && (s.axis === 'X' || s.axis === 'Y') && typeof s.grid === 'string'
        && Array.isArray(s.zones) && s.zones.length === 2;
}

/** 読んだ決めごとから下書きを作る（決めごとが無い・読めない時は空の下書き） */
export function draftFromReport(report: WorkZoneReport | null): WorkZoneDraft {
    if (!report || !isSpec(report.spec)) return { ...EMPTY_DRAFT };
    // 文字でない値（読みが書いた崩れた値など）は空にする（描画中の検査で落とさない）
    const text = (v: unknown) => (typeof v === 'string' ? v : '');
    const [first, second] = report.spec.zones as Array<Partial<Record<'name' | 'toward', unknown>> | null>;
    return {
        axis: report.spec.axis, grid: text(report.spec.grid),
        firstName: text(first?.name), firstToward: text(first?.toward),
        secondName: text(second?.name), secondToward: text(second?.toward),
        selected: text(report.spec.selected) || SELECT_BOTH, straddle: text(report.spec.straddle) || STRADDLE_PRORATE,
    };
}

/** 画面の工区の呼び名（サーバーの zone_label と同じ: 「A」→「A 工区」） */
export function zoneLabel(name: string): string {
    return name.includes('工区') ? name : `${name} 工区`;
}

/** 送る前の検査（サーバーの parse_spec と同じ決まり。理由の文を返す。空なら送ってよい） */
export function draftErrors(draft: WorkZoneDraft): string[] {
    const errors: string[] = [];
    const t = (v: string) => v.trim();
    const bad = (v: string) => !t(v) || /\s/.test(t(v)) || t(v).length > 40;
    if (bad(draft.grid)) errors.push('境の通り芯の名前を入れてください');
    if ([draft.firstName, draft.firstToward, draft.secondName, draft.secondToward].some(bad)) {
        errors.push('工区の名前と、その側にある通り芯の名前を入れてください（空白なし）');
    }
    if (t(draft.firstName) && t(draft.firstName) === t(draft.secondName)) errors.push('工区の名前が重なっています');
    if ([t(draft.firstName), t(draft.secondName)].includes(SELECT_BOTH)) errors.push('工区の名前が重なっています');
    const towards = [t(draft.firstToward), t(draft.secondToward)];
    if (towards[0] && (towards[0] === towards[1] || towards.includes(t(draft.grid)))) {
        errors.push('工区の側の通り芯は、境と違う 2 本にします');
    }
    if (draft.selected !== SELECT_BOTH && ![t(draft.firstName), t(draft.secondName)].includes(draft.selected)) {
        errors.push('拾う工区を選んでください');
    }
    return Array.from(new Set(errors));
}

export function bodyFromDraft(draft: WorkZoneDraft, reason: string): WorkZoneBody {
    const t = (v: string) => v.trim();
    return {
        axis: draft.axis, grid: t(draft.grid),
        zones: [{ name: t(draft.firstName), toward: t(draft.firstToward) },
            { name: t(draft.secondName), toward: t(draft.secondToward) }],
        selected: draft.selected, straddle: draft.straddle, reason,
    };
}

/** 拾う工区の選択肢（1 つ目・2 つ目・両方） */
export function selectOptions(draft: WorkZoneDraft): Array<{ value: string; label: string }> {
    const t = (v: string) => v.trim();
    const zones = [[t(draft.firstName), t(draft.firstToward)], [t(draft.secondName), t(draft.secondToward)]]
        .filter(([name]) => name);
    return [
        ...zones.map(([name, toward]) => ({
            value: name, label: `${zoneLabel(name)}だけ${toward && draft.grid ? `（${t(draft.grid)} より ${toward} 側）` : ''}`,
        })),
        { value: SELECT_BOTH, label: `両方（${zones.map(([name]) => zoneLabel(name)).join('・')}）` },
    ];
}

/** 面積の表示（0.01㎡・null は「—」で 0 にしない） */
export function areaText(value: number | null | undefined): string {
    if (value == null) return '—';
    return `${value.toLocaleString('ja-JP', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}㎡`;
}
