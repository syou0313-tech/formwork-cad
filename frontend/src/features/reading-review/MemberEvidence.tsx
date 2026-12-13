import { useEffect, useState } from 'react';
import { memberTypeLabel } from '@/constants/memberTypes';
import { calculationDetailApi, type MemberReasonHistory } from '@/services/api';
import type { Member } from '@/store/useProjectStore';
import { displayNumber, evidenceOf, valuesOf } from './readingReviewModel';

export interface ReviewDetail {
    id: string;
    formwork_area: number;
    concrete_volume: number;
    calculation_status?: 'calculated' | 'provisional' | 'excluded';
    area_source?: string;
    provisional_reasons?: string[];
    calculation_errors?: string[];
    quantity_notes?: string[];
}

const AREA_SOURCE: Record<string, string> = {
    geometry_b: '部材の形と面の接触から計算',
    estimation_a: '積算式で計算',
    locked: '手動で固定',
};

// 失敗時の出力欄には0が保存される場合がある。単位が確定する計算結果だけを表示する。
function savedValue(reason: MemberReasonHistory['reasons'][number]) {
    if (!Number.isFinite(reason.output_value)) return '';
    if (reason.calculation_type === 'geometry_volume_before_openings') return `　${reason.output_value.toFixed(3)}m³`;
    if (['formwork', 'formwork_b', 'opening_deduction'].includes(reason.calculation_type)) {
        return `　${reason.output_value.toFixed(2)}㎡`;
    }
    return '';
}

function ReasonHistory({ projectId, memberId, onRead }: { projectId: string; memberId: string; onRead?: (shown: boolean) => void }) {
    const [record, setRecord] = useState<MemberReasonHistory | null>(null);
    const [failed, setFailed] = useState(false);
    const [retry, setRetry] = useState(0);
    useEffect(() => {
        let active = true;
        calculationDetailApi.memberReasons(projectId, memberId).then(result => {
            if (!active) return;
            if (!Array.isArray(result.reasons) || result.reasons.some(row => row.member_id !== memberId)) {
                setFailed(true);
                return;
            }
            setRecord(result);
        }).catch(() => { if (active) setFailed(true); });
        return () => { active = false; };
    }, [projectId, memberId, retry]);
    useEffect(() => {
        onRead?.(!failed && !!record?.reasons.length);
    }, [onRead, failed, record]);
    if (failed) return <p role="alert" className="text-amber-200">根拠を取得できませんでした。
        <button type="button" className="underline" onClick={() => { setFailed(false); setRetry(retry + 1); }}>読み直す</button>
    </p>;
    if (!record) return <p role="status">根拠を読み込んでいます…</p>;
    if (!record.reasons.length) return <p className="text-amber-200">この部材の計算根拠は保存されていません。</p>;
    return <>
        <p className="text-zinc-300">保存済みの計算過程です。途中の値や別の計算方法の結果も含みます。</p>
        {(record.truncated || record.reasons.length < record.total) && <p className="text-amber-200">
            全{record.total}件のうち新しい{record.reasons.length}件を表示しています。
        </p>}
        {record.reasons.map(reason => <article className="border-t border-zinc-700 py-1.5" key={reason.id}>
            <h3 className="flex flex-wrap items-center justify-between gap-x-2 font-semibold">
                {reason.type_label}{savedValue(reason)}
                <span className="font-normal text-zinc-400">{reason.created_at
                    ? new Date(reason.created_at).toLocaleString('ja-JP') : '日時の記録なし'}</span>
            </h3>
            {reason.rule_applied && <p className="mt-1 text-sky-200">{reason.rule_applied}</p>}
            <p className="whitespace-pre-wrap">{reason.reasoning || '説明の記録なし'}</p>
        </article>)}
    </>;
}

/** 表が同じ符号でまとまっていても、根拠は指定した1部材だけを取得する。 */
export function MemberEvidence({ projectId, member, detail, onPage, onClose, stale, updating, onRead, referenceOnly }: {
    projectId: string; member: Member; detail?: ReviewDetail; onPage: boolean | null; onClose: () => void;
    stale: boolean; updating: boolean; referenceOnly?: boolean; onRead?: (shown: boolean) => void;
}) {
    const [open, setOpen] = useState(false);
    const source = evidenceOf(member).source_text;
    const values = valuesOf(member);
    const status = detail?.calculation_status;
    const hasQuantity = (status === 'calculated' || status === 'provisional')
        && Number.isFinite(detail.formwork_area) && Number.isFinite(detail.concrete_volume);
    return <section className="max-h-[40%] shrink-0 space-y-1.5 overflow-auto break-words border-t border-zinc-700 bg-zinc-900 px-3 py-2 text-xs leading-relaxed"
        aria-label="選んだ部材の根拠">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="font-semibold text-sky-200">{member.name || '符号なし'}　{memberTypeLabel(member.type)}</h2>
            <span>東西 {displayNumber(values.x)}m ／ 南北 {displayNumber(values.y)}m</span>
            <button type="button" className="ml-auto text-zinc-300 underline" onClick={onClose}>選択を解除</button>
        </div>
        {!onPage && !referenceOnly && <p className="text-amber-200">{onPage === null
            ? 'この部材には原図の指定がありません。' : 'この部材の位置は表示中の原図に対応付けられません。'}</p>}
        {typeof source === 'string' && source.trim() && <p>図面の文字　{source}</p>}
        {stale && <p className="text-amber-200">前回の積算後に変更があります。数量と根拠は再積算して確認してください。</p>}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {updating ? <span>数量を更新しています…</span> : hasQuantity ? <span className="tabular-nums">
                {stale && <strong className="mr-1 text-amber-200">変更前</strong>}
                {status === 'provisional' ? <strong className="mr-1 text-amber-200">仮の数量</strong>
                    : <strong className="mr-1 text-sky-200">採用数量</strong>}
                型枠 {detail.formwork_area.toFixed(2)}㎡ ／ 体積 {detail.concrete_volume.toFixed(3)}m³
            </span> : <span className="text-amber-200">{status === 'excluded' ? '積算に含めていません' : '数量を確認できません'}</span>}
            <button type="button" className="rounded border border-sky-700 px-2 py-1 text-sky-200 hover:bg-sky-950 disabled:opacity-50"
                disabled={updating} aria-expanded={open} onClick={() => setOpen(!open)}>
                {open ? '計算根拠を閉じる' : '計算根拠を見る'}
            </button>
        </div>
        {hasQuantity && !updating && <p className="text-zinc-300">型枠の算出方法　{AREA_SOURCE[detail.area_source] || '不明'}</p>}
        {member.type === 'HRW' && hasQuantity && !updating && detail.area_source === 'geometry_b' &&
            <p className="text-amber-100">入力時の両面の面積は参考値です。積算では小口や接触面の扱いで面積が変わります。</p>}
        {!updating && [...detail?.calculation_errors ?? [], ...detail?.provisional_reasons ?? [], ...detail?.quantity_notes ?? []]
            .map((note, i) => <p key={i} className="text-amber-200">{note}</p>)}
        {open && !updating && <ReasonHistory memberId={member.id} projectId={projectId} onRead={onRead} />}
    </section>;
}
