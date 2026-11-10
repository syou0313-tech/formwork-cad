import { useEffect, useRef, useState } from 'react';
import { readingReviewApi, type ReadingReviewData, type TrialRegion, type LocalTrialPreview } from '@/services/api';
import type { ReadingImageState } from './ReadingDrawing';
import { LOCAL_TRIAL_SIZES, localDrawingReference, type LocalTrialSize } from './localTrialPreparation';
import { TrialRegionSelector } from './TrialRegionSelector';
import { LocalTrialWorkflow } from './LocalTrialWorkflow';

interface LocalTrialPreparationProps {
    projectId: string;
    floorId?: string;
    /** Includes organization, actor, floor and input generation, not just project ID. */
    scopeKey: string;
    data: ReadingReviewData | null;
    imageState: ReadingImageState;
}

/** A local explanation of missing prerequisites, never a server readiness report. */
export function LocalTrialPreparation(props: LocalTrialPreparationProps) {
    const { scopeKey, projectId, data, imageState } = props;
    // A remount discards the local choice even across A -> B -> A. No saved contract
    // or approval is accepted here, and a source reference never selects an ROI.
    const source = data?.drawing;
    const key = JSON.stringify([scopeKey, projectId, props.floorId, source?.id, source?.page, source?.image_url, imageState]);
    return <LocalTrialSizeChoice key={key} {...props} />;
}

function LocalTrialSizeChoice({ projectId, floorId, data, imageState }: LocalTrialPreparationProps) {
    const [size, setSize] = useState<LocalTrialSize | null>(null);
    const [regions, setRegions] = useState<TrialRegion[]>([]);
    const [preview, setPreview] = useState<LocalTrialPreview | null>(null);
    const [hasPrepared, setHasPrepared] = useState(false);
    const [checking, setChecking] = useState(false);
    const [error, setError] = useState('');
    const generation = useRef(0);
    const pending = useRef(false);
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; generation.current += 1; };
    }, []);
    const selected = LOCAL_TRIAL_SIZES.find(option => option.id === size);
    const source = localDrawingReference(projectId, imageState === 'loaded' ? data : null);
    const invalidate = () => { generation.current += 1; setPreview(null); setHasPrepared(false); setError(''); };
    const changeRegions = (next: TrialRegion[]) => { invalidate(); setRegions(next); };
    const check = async () => {
        if (!floorId || !size || source.state !== 'reference_only' || !regions.length || pending.current) return;
        const requestGeneration = ++generation.current;
        const request = { mode: size, drawing_id: source.drawingId, page: source.page,
            source_sha256: source.sourceSha256, regions, selection_id: crypto.randomUUID() };
        pending.current = true; setChecking(true); setPreview(null); setHasPrepared(false); setError('');
        try {
            const result = await readingReviewApi.previewTrial(floorId, request);
            if (!mounted.current || generation.current !== requestGeneration) return;
            // Treat the response as untrusted data; a stale or executable envelope is not a preview.
            if (result.profile !== 'local_trial_preview_only' || result.selection_id !== request.selection_id
                || result.project_id !== projectId || result.floor_id !== floorId || result.mode !== size
                || result.drawing_id !== request.drawing_id || result.page !== request.page
                || result.source_sha256 !== request.source_sha256 || JSON.stringify(result.regions) !== JSON.stringify(regions)
                || result.planned_call_count !== regions.length * 3 || result.live_attempts_authorized !== 0
                || result.approval_status !== 'missing' || result.cost_status !== 'unconfirmed'
                || result.snapshot_retained !== false || result.render_geometry_verified !== false
                || !/^[a-f0-9]{64}$/.test(result.preview_digest)) throw new Error('invalid preview');
            setPreview(result);
        } catch {
            if (mounted.current && generation.current === requestGeneration)
                setError('対象を検査できませんでした。原図の版やアクセス権が変わった可能性があります。画面を更新して指定し直してください。');
        } finally {
            pending.current = false;
            if (mounted.current) setChecking(false);
        }
    };
    return <section className="max-h-[55vh] shrink-0 overflow-auto border-b border-amber-900/60 bg-amber-950/20 px-3 py-2 text-xs"
        aria-label="AI局所試験の準備情報">
        <div className="flex flex-wrap items-baseline justify-between gap-1">
            <h2 className="font-medium text-amber-100">AIで試す範囲を選ぶ</h2>
            <p className="text-amber-200">{hasPrepared ? '保存画像・費用・承認状態は下の準備情報で確認してください' : '実送信不可・実承認未取得・費用上限未検証'}</p>
        </div>
        <fieldset className="mt-2">
            <legend className="sr-only">局所試験の大きさ</legend>
            <div className="grid grid-cols-3 gap-2">
                {LOCAL_TRIAL_SIZES.map(option => <label key={option.id}
                    className={`cursor-pointer rounded border px-2 py-1.5 ${size === option.id ? 'border-sky-400 bg-sky-950/50 text-sky-100' : 'border-zinc-700 text-zinc-300'}`}>
                    <span className="flex items-center gap-2">
                        <input type="radio" name="local-trial-size" value={option.id}
                            checked={size === option.id} onChange={() => { invalidate(); setSize(option.id); setRegions([]); }}
                            aria-label={`${option.label} ${option.description}`}
                            className="accent-sky-400" />
                        <span className="text-sm font-semibold">{option.label}</span>
                        <span>{option.description}</span>
                    </span>
                    <span className="mt-1 block pl-5 text-zinc-400">最大{option.maxRegions}箇所・最大{option.maxCalls}回</span>
                </label>)}
            </div>
        </fieldset>
        <div className="mt-2 space-y-1 text-zinc-300" aria-label="選択内容の確認" aria-live="polite">
            <p>{selected ? `選択：${selected.label} ／ 対象範囲の目安：最大${selected.maxRegions}箇所（局所領域）` : '選択：未選択。小・中・大から試す範囲の目安を選べます。'}</p>
            <p>{hasPrepared ? '保存した対象は下の画像で確認してください。範囲を変えると保存した準備を取り消します。' : regions.length && source.state === 'reference_only'
                ? `対象候補：表示中の原図 ${source.page}頁・${regions.length}箇所。指定範囲は送信対象として未確定です。`
                : '実際の対象：未指定。図面・頁・位置はまだ決まっていません。表示中の図面や以前の対象は自動で採用しません。'}</p>
            <p>工程：各箇所を抽出 → 候補を見せずに独立して再読 → 分類。どのサイズも同じ3工程です。</p>
            {!hasPrepared && <p>{selected ? `最大呼び出し：${selected.maxCalls}回（${selected.maxRegions}箇所 × 3工程）。自動再試行・追加呼び出しなし。実契約の上限は未取得です。` : '最大呼び出し：未選択（小3回・中6回・大12回）。実契約の上限は未取得です。'}</p>}
            {!hasPrepared && <p className="text-amber-200">費用：未確定。料金・入力上限の根拠が未検証のため、実費予想や保証済み上限は表示できません。送信：不可。</p>}
            <p>画質は全サイズで維持する方針です。サイズは読む箇所数の違いで、精度の保証ではありません。大も全図面の完了ではありません。</p>
            <p>{hasPrepared ? '外部送信と費用の承認・実行は、下の準備情報から操作します。' : '選択はこの画面内の目安だけで、実対象の確定・送信契約・外部送信や課金の承認にはなりません。'}</p>
        </div>
        {floorId && selected && source.state === 'reference_only' && data?.drawing && <details className="mt-2" open>
            <summary className="cursor-pointer font-medium text-sky-200">原図上で試す場所を指定</summary>
            <TrialRegionSelector key={size} imageUrl={data.drawing.image_url} regions={regions} maxRegions={selected.maxRegions}
                onChange={changeRegions} onUnavailable={() => changeRegions([])} />
            <div className="mt-2 flex flex-wrap items-center gap-2">
                <button type="button" disabled={!regions.length || checking} onClick={() => void check()}
                    className="rounded bg-sky-800 px-3 py-1.5 disabled:opacity-40">{checking ? '対象を検査中…' : '対象と原図の版を検査'}</button>
                <p>原図の所属・版と指定範囲を検査します。AIには送信しません。</p>
            </div>
            {error && <p role="alert" className="mt-2 text-amber-200">{error}</p>}
            {preview && !hasPrepared && <p role="status" className="mt-2 text-sky-200">検査時点の原図と対象候補は一致しました。{regions.length}箇所・3工程で計{preview.planned_call_count}回の計画です。切り出し・画質は未検証、費用未確定、送信不可です。</p>}
            {preview && <LocalTrialWorkflow preview={preview} onPreparedChange={setHasPrepared} />}
        </details>}
        <details className="mt-2 text-zinc-400">
            <summary className="cursor-pointer">未確認の条件・現在の図面参照</summary>
            <div className="mt-2 max-h-48 space-y-2 overflow-auto">
                <p>対象検査は原図の所属・版と指定範囲だけを照合します。画像の保存、明示的な承認、実行はそれぞれ別の操作です。既存のAI取込機能を停止するものではありません。</p>
                {!hasPrepared && <p>画像の保存前は実行状況を照会していません。</p>}
                {!hasPrepared && <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1">
                    <dt>局所試験の実送信</dt><dd>準備前・利用不可</dd>
                    <dt>送信条件</dt><dd>未取得。画像を保存した後に、範囲・モデル・最大回数・費用・期限を確認できます。</dd>
                    <dt>実承認</dt><dd>未取得。部材の「確認」と外部送信・課金の承認は別です。</dd>
                    <dt>費用上限</dt><dd>根拠未検証。金額を0や保証済み上限として扱いません。</dd>
                    <dt>送信前の確認</dt><dd>保存した画像と条件を確認し、外部送信と費用を承認してから実行します。</dd>
                </dl>}
                {source.state === 'reference_only' ? <div className="space-y-1 break-all" aria-label="現在の図面参照">
                    <p>読取応答の図面ID：{source.drawingId} ／ {source.page}頁</p>
                    <p>参照SHA-256：{source.sourceSha256}</p>
                    <p>画像の読込成功・原本の最新性・正式版・送信対象への採用を保証する情報ではありません。</p>
                </div> : <p role="status" className="text-amber-200">
                    {imageState === 'failed'
                        ? '原図の読込に失敗しました。以前の図面参照や契約情報は利用できません。'
                        : imageState === 'loading'
                        ? '原図を読込中です。以前の図面参照や契約情報は利用できません。'
                        : source.state === 'unavailable'
                        ? '現在の図面参照は未取得です。以前の図面参照や契約情報は利用できません。'
                        : '図面参照のID・頁・内容指紋を結び付けられません。旧版や不完全な参照を準備根拠に使いません。'}
                </p>}
                <p>案件・階・利用者・組織・入力・図面や画像の状態が変わると選択を解除します。表示後の原本差替を常時監視する機能ではありません。合成試験の成功は実行許可ではありません。</p>
            </div>
        </details>
    </section>;
}
