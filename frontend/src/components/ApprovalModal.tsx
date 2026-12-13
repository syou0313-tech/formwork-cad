/**
 * 承認（確定）と承認取消のモーダル（2026-08-03 段階4 是正）
 *
 * ## 直した欠陥
 * バックエンドは承認済み案件の書込を約25経路まとめて 409 にしたが、
 * 画面は承認状態をほぼ知らなかった（grep 実測で 'approved' を見ているのは
 * Sidebar の承認ボタンのラベルと disabled だけ）。その結果:
 *   (1) 承認取消の UI が存在しない。services/api.ts に revokeApproval が
 *       定義されているのにどのコンポーネントからも呼ばれておらず、
 *       **承認すると画面からは二度と編集可能状態に戻せなかった**
 *   (2) 安全率が `safety_factor: 1.0` 固定で、この成果物の中心である
 *       安全率を画面から指定できなかった
 *   (3) 承認済みであること・その意味（数量が凍結される）が画面に出ない
 *
 * このモーダルは「確定する／確定を解除する」を1画面で扱い、
 * それぞれが数量に何をするのかを日本語で明示する。
 */
'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { projectsApi, type CalculationScope } from '@/services/api';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import { useProjectStore } from '@/store/useProjectStore';
import { useGuardedClose } from '@/hooks/useGuardedClose';
import { DrawingCoverageReview } from './DrawingCoverageReview';

// バックエンド（api/projects.py approve_project）と同じ受け入れ範囲。
// ここで弾けなくても 422 で戻るが、打った瞬間に理由が分かる方がよい
const SAFETY_FACTOR_MIN = 0.5;
const SAFETY_FACTOR_MAX = 2.0;

export const ApprovalModal: React.FC<{
    onClose: () => void; fromQuestions?: boolean; pagesOnly?: boolean; focusIssue?: string;
}> = ({ onClose, fromQuestions, pagesOnly, focusIssue }) => {
    const [pages, setPages] = useState({ busy: false, dirty: false });
    const panel = useRef<HTMLDivElement>(null);
    const issueRef = useRef<HTMLDivElement>(null);
    useEffect(() => { panel.current?.focus(); }, []);

    const { currentProject, fetchProject, invalidateCalculation } = useProjectStore();
    const settings = (currentProject?.settings ?? {}) as Record<string, unknown>;
    const isApproved = settings.status === 'approved';

    const [safetyFactor, setSafetyFactor] = useState('1.0');
    const [comment, setComment] = useState('');
    const [busy, setBusy] = useState(false);
    const [scope, setScope] = useState<CalculationScope | null>(null);
    const [scopeError, setScopeError] = useState(false);
    const [scopeReason, setScopeReason] = useState('');
    const [scopeAccepted, setScopeAccepted] = useState(false);
    const close = useGuardedClose(onClose, {
        busy: busy || pages.busy,
        dirty: pages.dirty || !!comment || !!scopeReason || scopeAccepted || safetyFactor !== '1.0',
    });
    const projectId = currentProject?.id;
    const loadScope = useCallback(async () => {
        if (!projectId || isApproved || pagesOnly) return;
        setScope(null);
        setScopeError(false);
        setScopeAccepted(false);
        try {
            setScope(await projectsApi.calculationScope(projectId));
        } catch {
            setScopeError(true);
        }
    }, [projectId, isApproved, pagesOnly]);
    useEffect(() => { void loadScope(); }, [loadScope]);
    const focusIndex = focusIssue ? scope?.issues.findIndex(item => item.code === focusIssue) : undefined;
    useEffect(() => {
        if (issueRef.current) {
            issueRef.current.focus({ preventScroll: true });
            issueRef.current.scrollIntoView?.({ block: 'center' });
        }
    }, [focusIndex]);
    const requiresReview = scope?.summary.requires_scope_review ?? false;
    const canApprove = !!scope?.summary.can_approve && !busy && !pages.busy && !pages.dirty
        && (!requiresReview || (scopeAccepted && scopeReason.trim().length > 0));

    if (!currentProject) return null;

    const handleCoverageSaved = () => {
        const savedProjectId = currentProject.id;
        // 先に旧completeを消す。取得に失敗しても旧合計へ戻さない。
        if (!invalidateCalculation(savedProjectId)) return;
        if (pagesOnly) {
            void fetchProject(savedProjectId, { onlyIfCurrent: true });
            onClose();
            return;
        }
        void loadScope();
        void fetchProject(savedProjectId, { onlyIfCurrent: true });
    };

    const finish = async (message: string) => {
        toast.success(message);
        await fetchProject(currentProject.id, { onlyIfCurrent: true });
        onClose();
    };

    const handleApprove = async () => {
        if (!canApprove || !scope) return;
        const factor = Number(safetyFactor);
        if (!Number.isFinite(factor) || factor < SAFETY_FACTOR_MIN || factor > SAFETY_FACTOR_MAX) {
            toast.error(
                `安全率は ${SAFETY_FACTOR_MIN}〜${SAFETY_FACTOR_MAX} の範囲で指定してください`
                + `（入力: ${safetyFactor}）`
            );
            return;
        }
        setBusy(true);
        try {
            const res = await projectsApi.approve(currentProject.id, {
                safety_factor: factor, comment,
                scope_fingerprint: scope.fingerprint,
                ...(requiresReview ? { scope_review: {
                    fingerprint: scope.fingerprint, reason: scopeReason.trim(),
                } } : {}),
            });
            await finish(
                `承認しました（安全率 ${factor}・凍結 ${res.locked_member_count ?? 0} 部材）`
            );
        } catch (e) {
            notifyApiError(e);
            await loadScope();
        } finally {
            setBusy(false);
        }
    };

    const handleRevoke = async (keepQuantitiesAsIs: boolean) => {
        setBusy(true);
        try {
            const res = await projectsApi.revokeApproval(
                currentProject.id, keepQuantitiesAsIs ? { keep_quantities_as_is: true } : undefined
            );
            await finish(res.message ?? '承認を取り消しました');
        } catch (e) {
            const message = formatApiError(e);
            // 旧承認（元値が残っていない）は据え置き解除しか出口が無い。
            // バックエンドの本文がその手順を名指しするので、そのまま人に見せて選ばせる
            if (message.includes('keep_quantities_as_is')) {
                toast.error(message, { duration: 12000 });
            } else {
                toast.error(message);
            }
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4"
            onClick={close}>
            <div ref={panel} role="dialog" aria-modal="true" tabIndex={-1} aria-label={pagesOnly ? '頁ごとの照合' : '承認の確認'}
                className="bg-gray-900 border border-gray-700 rounded-lg shadow-xl w-full max-w-lg max-h-[90vh] overflow-y-auto outline-none"
                onClick={(e) => e.stopPropagation()}>
                <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b border-gray-700 bg-gray-900 p-4">
                    <h2 className="text-base font-bold text-gray-100">
                        {pagesOnly ? '頁ごとの照合' : isApproved ? '承認（確定）の状態' : 'プロジェクトを承認して確定する'}
                    </h2>
                    <button onClick={close} aria-label={fromQuestions ? '質問の一覧に戻る' : '閉じる'}
                        disabled={busy || pages.busy} className="shrink-0 text-sm text-gray-200 hover:text-white disabled:opacity-50">
                        {fromQuestions ? '質問の一覧に戻る' : '✕'}
                    </button>
                </div>

                <div className="p-4 space-y-4 text-sm text-gray-200">
                    {pagesOnly ? (
                        <DrawingCoverageReview projectId={currentProject.id} onSaved={handleCoverageSaved} onEditState={setPages} />
                    ) : isApproved ? (
                        <>
                            <div className="rounded border border-green-500/40 bg-green-500/10 p-3">
                                <div className="font-bold text-green-300">✅ 承認（確定）済み</div>
                                <ul className="mt-2 space-y-1 text-xs text-gray-300">
                                    <li>安全率: {String(settings.safety_factor ?? '(未記録)')}</li>
                                    <li>承認日時: {String(settings.approved_at ?? '(未記録)')}</li>
                                </ul>
                                <p className="mt-2 text-xs text-gray-300">
                                    確定した数量が黙って動かないよう、部材の追加・変更・削除・
                                    再計算・取込は拒否されます（提出した数字を守るための制限です）。
                                    変更するには先に承認を取り消してください。
                                </p>
                            </div>

                            <button
                                onClick={() => handleRevoke(false)}
                                disabled={busy}
                                className="w-full py-2 px-3 bg-orange-600 hover:bg-orange-500
                                    disabled:bg-gray-600 text-white rounded text-sm font-medium"
                            >
                                {busy ? '処理中...' : '承認を取り消して編集できるようにする'}
                            </button>
                            <p className="text-xs text-gray-400">
                                取り消すと、承認時に退避した**承認直前の値**を代入で書き戻します
                                （割り戻し計算はしません）。人が個別に掛けたロックは残ります。
                            </p>
                        </>
                    ) : (
                        <>
                            <p className="text-xs text-gray-300">
                                確定するのは保存済みの採用数量（標準計算・人手確定値）です。
                                比較表示のNET・差分分析の値は確定対象になりません。
                            </p>
                            {!scope && !scopeError && <p role="status">計算条件を確認しています...</p>}
                            <DrawingCoverageReview projectId={currentProject.id} onSaved={handleCoverageSaved} onEditState={setPages} />
                            {pages.dirty && <p role="status" className="text-amber-200">承認する前に頁の照合を保存してください。</p>}
                            {scopeError && <div role="alert" className="text-amber-300">
                                計算条件を取得できませんでした。
                                <button className="ml-2 underline" onClick={() => void loadScope()}>再読み込み</button>
                            </div>}
                            {scope && <section aria-label="計算対応範囲" className="space-y-2">
                                {scope.issues.length === 0
                                    ? <p className="text-xs text-emerald-300">自動検査で未解決の計算条件は検出されていません。元図面との照合は別途必要です。</p>
                                    : scope.issues.map((issue, index) => (
                                        <div key={`${issue.code}-${issue.member_id}-${index}`}
                                            ref={index === focusIndex ? issueRef : undefined} tabIndex={-1}
                                            className={`rounded border p-2 text-xs ${issue.level === 'blocker'
                                                ? 'border-red-500/50 text-red-200' : 'border-amber-500/50 text-amber-200'}`}>
                                            <p className="font-bold">{issue.level === 'blocker' ? '修正が必要' : '自動計算の対応範囲外・条件確認'}
                                                {issue.member_name && `：${issue.member_name}`}</p>
                                            <p>{issue.message_ja}</p><p className="mt-1">{issue.hint_ja}</p>
                                        </div>
                                    ))}
                                {scope.summary.blockers > 0 && <p role="alert" className="text-xs text-red-300">
                                    未解決の入力・計算があります。修正して再計算した後に確定してください。
                                </p>}
                                {requiresReview && <div className="space-y-2 rounded border border-amber-700 p-3">
                                    <label className="block text-xs" htmlFor="scope-reason">対応範囲外の条件を採用する根拠（必須）</label>
                                    <textarea id="scope-reason" value={scopeReason} maxLength={2000} rows={3}
                                        onChange={e => { setScopeReason(e.target.value); setScopeAccepted(false); }}
                                        placeholder="図面・別途計算書・採用する施工条件などを記入"
                                        className="w-full bg-gray-800 border border-gray-600 rounded p-2 text-sm" />
                                    <label className="flex gap-2 items-start text-xs">
                                        <input type="checkbox" checked={scopeAccepted}
                                            onChange={e => setScopeAccepted(e.target.checked)} />
                                        対象と根拠を確認し、保存済み数量を採用する（この選択で数量は補正されません）
                                    </label>
                                </div>}
                            </section>}
                            <div>
                                <label className="block text-xs text-gray-400 mb-1">
                                    安全率係数（{SAFETY_FACTOR_MIN}〜{SAFETY_FACTOR_MAX}）
                                </label>
                                <input
                                    type="number" step="0.01"
                                    min={SAFETY_FACTOR_MIN} max={SAFETY_FACTOR_MAX}
                                    value={safetyFactor}
                                    onChange={(e) => setSafetyFactor(e.target.value)}
                                    className="w-full bg-gray-800 border border-gray-600 rounded
                                        px-2 py-1.5 text-sm focus:border-green-500 focus:outline-none"
                                />
                                <p className="mt-1 text-xs text-gray-400">
                                    承認時に全部材の保存済み型枠面積へ一律で掛かります。
                                    1.0 は補正なし。取り消すと承認直前の値に戻ります。
                                </p>
                            </div>

                            <div>
                                <label className="block text-xs text-gray-400 mb-1">
                                    承認コメント（任意）
                                </label>
                                <input
                                    type="text" value={comment}
                                    onChange={(e) => setComment(e.target.value)}
                                    placeholder="例: 最終確認完了"
                                    className="w-full bg-gray-800 border border-gray-600 rounded
                                        px-2 py-1.5 text-sm focus:border-green-500 focus:outline-none"
                                />
                            </div>

                            <div className="rounded border border-amber-500/40 bg-amber-500/10 p-3
                                text-xs text-amber-200">
                                承認すると、この案件の部材は<strong>凍結</strong>されます。
                                以後の追加・変更・削除・再計算・図面取込はすべて拒否されます。
                                提出版スナップショットも同時に作成されます。
                            </div>

                            <button
                                onClick={handleApprove}
                                disabled={!canApprove}
                                className="w-full py-2 px-3 bg-green-600 hover:bg-green-500
                                    disabled:bg-gray-600 text-white rounded text-sm font-medium"
                            >
                                {busy ? '処理中...' : '承認して確定する'}
                            </button>
                        </>
                    )}
                </div>
            </div>
        </div>
    );
};
