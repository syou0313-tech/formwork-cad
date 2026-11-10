import { useEffect, useRef, useState } from 'react';
import { readingReviewApi, type LocalTrialPreparationData, type LocalTrialPreview } from '@/services/api';

const ACTIVE = new Set(['prepared', 'approved', 'running']);
const STATUSES = new Set(['prepared', 'approved', 'running', 'review_ready', 'revoked', 'invalidated', 'unknown', 'failed']);
const LABELS: Record<string, string> = { prepared: '画像準備済み・未承認', approved: '承認済み・実行待ち', running: '実行中', review_ready: '読取結果の確認待ち', revoked: '取消済み', invalidated: '失効済み', unknown: '実行結果が不明', failed: '処理失敗' };
const SHA = /^[a-f0-9]{64}$/;
const ID = /^[a-zA-Z0-9_-]{1,128}$/;
const CLASSIFICATIONS: Record<string, string> = { foundation: '基礎', slab: '床', other: 'その他', unknown: '判定できません' };
type Observation = { text: string; uncertain: boolean };
type Reading = { classification: string; observations: Observation[]; warnings: string[] };
type RegionResult = { index: number; extract: Reading; independent_reread: Reading; classify: Reading; comparison: { mismatch: boolean; uncertain: boolean; requires_review: boolean } };

const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value);
function isReading(value: unknown): value is Reading {
    return object(value) && typeof value.classification === 'string' && Object.hasOwn(CLASSIFICATIONS, value.classification)
        && Array.isArray(value.observations) && value.observations.length <= 1000
        && value.observations.every(item => object(item) && typeof item.text === 'string' && item.text.length <= 8192 && typeof item.uncertain === 'boolean')
        && Array.isArray(value.warnings) && value.warnings.length <= 128 && value.warnings.every(item => typeof item === 'string' && item.length <= 2000);
}
function resultRegions(result: Record<string, unknown> | null, count: number): RegionResult[] | null {
    const regions = result?.regions;
    if (result?.quantity_adoption !== false || !Array.isArray(regions) || regions.length !== count) return null;
    if (!regions.every((item, index) => object(item) && item.index === index
        && isReading(item.extract) && isReading(item.independent_reread) && isReading(item.classify)
        && object(item.comparison) && typeof item.comparison.mismatch === 'boolean'
        && typeof item.comparison.uncertain === 'boolean' && typeof item.comparison.requires_review === 'boolean')) return null;
    return regions as RegionResult[];
}
function ReadingText({ reading, title }: { reading: Reading; title: string }) {
    return <div className="min-w-0 rounded border border-zinc-700 p-2">
        <h6 className="font-medium text-sky-100">{title}</h6>
        <p className="mt-1">分類：{CLASSIFICATIONS[reading.classification]}</p>
        {reading.observations.length ? <ul className="mt-2 space-y-2">{reading.observations.map((item, index) => <li key={index} className="whitespace-pre-wrap break-words">
            <span>{item.text.trim() ? item.text : '文字を判読できませんでした'}</span>
            {item.uncertain && <span className="ml-2 text-amber-200">（不確かな読取）</span>}
        </li>)}</ul> : <p className="mt-2 text-amber-200">読取候補がありません。</p>}
        {reading.warnings.map((warning, index) => <p key={index} className="mt-2 whitespace-pre-wrap break-words text-amber-200">注意：{warning}</p>)}
    </div>;
}
function TrialResults({ result, count }: { result: Record<string, unknown> | null; count: number }) {
    const regions = resultRegions(result, count);
    return <div className="mt-3"><h4 className="font-medium">AIの読取候補</h4>
        <p>原図との照合前です。正式な部材や確定数量には反映していません。</p>
        {!regions ? <p role="alert" className="mt-2 text-amber-200">読取結果の形式を確認できません。原図との照合は保留しています。</p>
            : regions.map(region => <section key={region.index} aria-label={`範囲${region.index + 1}の読取候補`} className="mt-3 border-t border-zinc-700 pt-2">
                <h5 className="font-medium">範囲{region.index + 1}の結果</h5>
                <p className="mt-1">{region.comparison.mismatch ? '2回の読取に相違があります。' : '2回の読取は一致しています。人の確認はまだです。'}</p>
                {region.comparison.uncertain && <p className="text-amber-200">不確かな読取が含まれています。</p>}
                {region.comparison.requires_review && <p className="text-amber-200">注意点を原図と照合してください。</p>}
                <div className="mt-2 grid gap-2 lg:grid-cols-2"><ReadingText title="初回の抽出" reading={region.extract} /><ReadingText title="独立した再読" reading={region.independent_reread} /></div>
                <p className="mt-2">分類工程の候補：{CLASSIFICATIONS[region.classify.classification]}</p>
                {(region.classify.classification !== region.extract.classification || region.classify.classification !== region.independent_reread.classification)
                    && <p className="text-amber-200">分類が一致していません。原図との照合が必要です。</p>}
                {region.classify.observations.some(item => item.uncertain) && <p className="text-amber-200">分類工程にも不確かな読取があります。</p>}
                {region.classify.warnings.map((warning, index) => <p key={index} className="mt-1 whitespace-pre-wrap break-words text-amber-200">分類の注意：{warning}</p>)}
            </section>)}
    </div>;
}

/** The server remains the authority; this prevents stale/unrelated envelopes driving controls. */
export function matchesTrialPreparation(value: LocalTrialPreparationData, preview: LocalTrialPreview): boolean {
    return !!value && typeof value.id === 'string' && ID.test(value.id)
        && value.project_id === preview.project_id && value.floor_id === preview.floor_id
        && value.preview_digest === preview.preview_digest && value.selection_id === preview.selection_id
        && value.mode === preview.mode && value.drawing_id === preview.drawing_id && value.page === preview.page
        && value.source_sha256 === preview.source_sha256 && JSON.stringify(value.regions) === JSON.stringify(preview.regions)
        && Number.isSafeInteger(value.generation) && value.generation > 0 && SHA.test(value.contract_digest)
        && STATUSES.has(value.status) && Number.isFinite(Date.parse(value.expires_at))
        && value.planned_call_count === preview.regions.length * 3
        && typeof value.api_subtotal_upper_bound_usd === 'string'
        && /^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value.api_subtotal_upper_bound_usd)
        && Number.isFinite(Number(value.api_subtotal_upper_bound_usd)) && Number(value.api_subtotal_upper_bound_usd) > 0
        && value.destination === 'https://api.anthropic.com/v1/messages'
        && Array.isArray(value.models) && value.models.length > 0 && value.models.every(model => typeof model === 'string' && /^[a-zA-Z0-9._-]{1,100}$/.test(model))
        && typeof value.live_enabled === 'boolean' && ['missing', 'approved', 'revoked'].includes(value.approval_status)
        && (value.status !== 'prepared' || value.approval_status === 'missing')
        && (!['approved', 'running', 'review_ready'].includes(value.status) || value.approval_status === 'approved')
        && (value.status !== 'revoked' || value.approval_status !== 'approved')
        && Array.isArray(value.images) && value.images.length === preview.regions.length
        && value.images.every((item, index) => item && item.index === index && SHA.test(item.sha256)
            && Number.isInteger(item.width) && item.width > 0 && item.width <= 1792
            && Number.isInteger(item.height) && item.height > 0 && item.height <= 1792
            && item.image_url === `/api/floors/${preview.floor_id}/local-trial-preparations/${value.id}/images/${index}`)
        && (value.result === null || (typeof value.result === 'object' && !Array.isArray(value.result)));
}

function bestEffortRevoke(floorId: string, value: LocalTrialPreparationData | null) {
    if (value && typeof value.id === 'string' && ID.test(value.id) && Number.isSafeInteger(value.generation) && value.generation > 0 && ACTIVE.has(value.status)) {
        void readingReviewApi.revokeTrial(floorId, value.id, { generation: value.generation }).catch(() => undefined);
    }
}

export function LocalTrialWorkflow({ preview, onPreparedChange }: {
    preview: LocalTrialPreview;
    onPreparedChange: (prepared: boolean) => void;
}) {
    // A new preview must own a new lifecycle, including A -> B -> A selections.
    return <Workflow key={preview.selection_id + preview.preview_digest} preview={preview} onPreparedChange={onPreparedChange} />;
}

function Workflow({ preview, onPreparedChange }: { preview: LocalTrialPreview; onPreparedChange: (prepared: boolean) => void }) {
    const [prepared, setPrepared] = useState<LocalTrialPreparationData | null>(null);
    const [busy, setBusy] = useState('');
    const [error, setError] = useState('');
    const [consent, setConsent] = useState(false);
    const [imageLoads, setImageLoads] = useState<Set<number>>(new Set());
    const [imageFailed, setImageFailed] = useState(false);
    const [syncFailed, setSyncFailed] = useState(false);
    const [now, setNow] = useState(Date.now());
    const current = useRef<LocalTrialPreparationData | null>(null);
    const mounted = useRef(true);
    const pending = useRef(false);
    const cancelPending = useRef(false);
    const pollPending = useRef(false);
    const epoch = useRef(0);
    useEffect(() => {
        mounted.current = true;
        const timer = setInterval(() => setNow(Date.now()), 1000);
        return () => { clearInterval(timer); mounted.current = false; epoch.current += 1; bestEffortRevoke(preview.floor_id, current.current); };
    }, [preview.floor_id]);

    const accept = (value: LocalTrialPreparationData, first = false) => {
        const prior = current.current;
        if (!matchesTrialPreparation(value, preview) || (first && (value.status !== 'prepared' || value.approval_status !== 'missing'))
            || (prior && (value.id !== prior.id || value.contract_digest !== prior.contract_digest || value.generation < prior.generation
                || value.api_subtotal_upper_bound_usd !== prior.api_subtotal_upper_bound_usd || value.expires_at !== prior.expires_at
                || JSON.stringify(value.models) !== JSON.stringify(prior.models) || JSON.stringify(value.images) !== JSON.stringify(prior.images)))) {
            bestEffortRevoke(preview.floor_id, value);
            throw new Error('invalid preparation');
        }
        if (!prior || value.generation !== prior.generation || value.status !== prior.status || !value.live_enabled) setConsent(false);
        current.current = value; setPrepared(value); setSyncFailed(false); onPreparedChange(true);
    };

    useEffect(() => {
        if (!prepared || prepared.status !== 'running') return;
        let canceled = false;
        const timer = setInterval(async () => {
            if (pending.current || cancelPending.current || pollPending.current || !current.current) return;
            const value = current.current;
            const token = epoch.current;
            pollPending.current = true;
            try {
                const result = await readingReviewApi.getTrialPreparation(preview.floor_id, value.id);
                if (!mounted.current) { bestEffortRevoke(preview.floor_id, result); return; }
                if (!canceled && token === epoch.current) accept(result);
            } catch {
                if (!canceled && mounted.current && token === epoch.current) { setSyncFailed(true); setConsent(false); setError('準備データの状態を確認できません。承認・実行を停止しています。'); }
            } finally { pollPending.current = false; }
        }, 5000);
        return () => { canceled = true; clearInterval(timer); };
        // All request ownership comes from this preview; mutable record lives in current.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [prepared?.id, prepared?.status, preview.floor_id]);

    const request = async (kind: 'prepare' | 'approve' | 'execute' | 'revoke' | 'refresh') => {
        if (cancelPending.current || (kind !== 'revoke' && pending.current)) return;
        const record = current.current;
        if (kind !== 'prepare' && !record) return;
        if (kind === 'approve' && (!canApprove || !consent)) return;
        if (kind === 'execute' && !canExecute) return;
        const token = ++epoch.current;
        if (kind === 'revoke') cancelPending.current = true;
        else pending.current = true;
        setBusy(kind); setError('');
        try {
            let result: LocalTrialPreparationData;
            if (kind === 'prepare') {
                const { mode, drawing_id, page, source_sha256, regions, selection_id, preview_digest } = preview;
                result = await readingReviewApi.prepareTrial(preview.floor_id, { mode, drawing_id, page, source_sha256, regions, selection_id, preview_digest });
            } else if (kind === 'approve') {
                result = await readingReviewApi.approveTrial(preview.floor_id, record!.id, { generation: record!.generation, contract_digest: record!.contract_digest, api_subtotal_limit_usd: record!.api_subtotal_upper_bound_usd, consent: true });
            } else if (kind === 'execute') {
                result = await readingReviewApi.executeTrial(preview.floor_id, record!.id, { generation: record!.generation, contract_digest: record!.contract_digest });
            } else if (kind === 'refresh') {
                result = await readingReviewApi.getTrialPreparation(preview.floor_id, record!.id);
            } else {
                result = await readingReviewApi.revokeTrial(preview.floor_id, record!.id, { generation: record!.generation });
            }
            if (!mounted.current || epoch.current !== token) { bestEffortRevoke(preview.floor_id, result); return; }
            accept(result, kind === 'prepare');
            if (kind !== 'prepare') setConsent(false);
        } catch (reason) {
            if (mounted.current && epoch.current === token) {
                setConsent(false);
                if (kind !== 'prepare') setSyncFailed(true);
                const response = (reason as { response?: { status?: number } })?.response;
                setError(kind === 'prepare' ? response?.status === 422
                    ? '指定範囲を保存できませんでした。範囲を狭めて再指定してください。'
                    : '指定範囲を保存できませんでした。原図の版と指定範囲を再検査してください。'
                    : '操作結果を確認できません。自動で再実行しません。最新の状態を確認してください。');
            }
        } finally {
            if (kind === 'revoke') cancelPending.current = false;
            else pending.current = false;
            if (mounted.current && epoch.current === token) setBusy('');
        }
    };
    const expired = !!prepared && Date.parse(prepared.expires_at) <= now;
    const imagesReady = !!prepared && imageLoads.size === prepared.images.length && !imageFailed;
    const permitted = !!prepared && prepared.live_enabled && !expired && !syncFailed && imagesReady && !busy;
    const canApprove = permitted && prepared?.status === 'prepared' && prepared.approval_status === 'missing';
    const canExecute = permitted && prepared?.status === 'approved' && prepared.approval_status === 'approved';

    return <section aria-label="保存した試験準備" className="mt-3 rounded border border-sky-900 p-3">
        <h3 className="font-medium text-sky-100">送る画像と費用を確認</h3>
        {!prepared ? <>
            <p className="mt-1">指定範囲を原本から切り出して保存します。この操作ではAIへ送信しません。</p>
            <button type="button" disabled={!!busy} onClick={() => void request('prepare')} className="mt-2 rounded bg-sky-800 px-3 py-1.5 disabled:opacity-40">{busy ? '範囲を保存中…' : '指定範囲を切り出して保存'}</button>
        </> : <>
            <p role="status" className="mt-1">状態：{LABELS[prepared.status]}</p>
            <div className="mt-2 flex flex-wrap gap-3">{prepared.images.map(item => <figure key={item.index} className="max-w-60">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={item.image_url} alt={`保存した試験画像${item.index + 1}`} className="max-h-48 max-w-full border border-zinc-600"
                    onLoad={() => setImageLoads(value => new Set(value).add(item.index))}
                    onError={() => { setImageFailed(true); setConsent(false); setError('保存画像を表示できません。準備の取消を要求しました。'); bestEffortRevoke(preview.floor_id, current.current); }} />
                <figcaption>範囲{item.index + 1}：{item.width} × {item.height}画素</figcaption>
            </figure>)}</div>
            <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 break-all">
                <dt>送信対象</dt><dd>原図 {prepared.page}頁・指定した{prepared.images.length}箇所の保存画像</dd>
                <dt>送信先</dt><dd>{prepared.destination}（{prepared.models.join(' / ')}）</dd>
                <dt>最大回数</dt><dd>{prepared.planned_call_count}回。抽出・独立再読・分類。自動再試行なし。</dd>
                <dt>費用上限</dt><dd>API小計の保守予約上限：{prepared.api_subtotal_upper_bound_usd}米ドル。実費予想ではありません。税・為替換算・決済費用は別です。</dd>
                <dt>有効期限</dt><dd>{prepared.expires_at}</dd>
            </dl>
            {!prepared.live_enabled && <p className="mt-2 text-amber-200">この環境は送信停止中です。承認・実行はできません。</p>}
            {expired && <p className="mt-2 text-amber-200">有効期限が切れました。対象を再検査して準備し直してください。</p>}
            <label className="mt-3 flex items-start gap-2"><input type="checkbox" checked={consent} disabled={!canApprove} onChange={event => setConsent(event.target.checked)} />
                上記の画像・送信先・最大回数・API小計上限・有効期限を確認し、この条件での外部送信と課金を承認します。</label>
            <div className="mt-2 flex flex-wrap gap-2">
                <button type="button" disabled={!canApprove || !consent} onClick={() => void request('approve')} className="rounded bg-amber-800 px-3 py-1.5 disabled:opacity-40">この条件を承認</button>
                <button type="button" disabled={!canExecute} onClick={() => void request('execute')} className="rounded bg-sky-800 px-3 py-1.5 disabled:opacity-40">承認した試験を実行</button>
                <button type="button" disabled={busy === 'revoke' || !ACTIVE.has(prepared.status)} onClick={() => void request('revoke')} className="rounded border border-zinc-600 px-3 py-1.5 disabled:opacity-40">準備と承認を取り消す</button>
                <button type="button" disabled={!!busy} onClick={() => void request('refresh')} className="rounded border border-zinc-600 px-3 py-1.5 disabled:opacity-40">状態を再確認</button>
            </div>
            <p className="mt-1 text-zinc-400">取消後は次の送信を止めます。既に送信を開始した1回は取り消せません。</p>
            {prepared.status === 'unknown' && <p className="mt-2 text-amber-200">結果と使用額が不明のため再実行できません。予約額は保持されます。</p>}
            {prepared.status === 'review_ready' && <TrialResults result={prepared.result} count={prepared.images.length} />}
            <p className="mt-2 text-zinc-400">選択や原図を変えると準備を取り消します。画面を閉じた際の取消は通信状況に左右されるため、サーバーでも期限と原本の変更を再確認します。</p>
        </>}
        {error && <p role="alert" className="mt-2 text-amber-200">{error}</p>}
    </section>;
}
