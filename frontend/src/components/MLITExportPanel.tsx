'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { downloadProjectReport, type ProjectReport } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

const governmentReports = [
    ['mlit/summary', '数量集計表（総括）', '部材種別の合計'],
    ['mlit/detail', '符号別数量表（詳細）', '部材の寸法と数量'],
    ['mlit/floor', '階別集計表', '階ごとの合計'],
] as const;

function saveFile(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    try {
        a.click();
    } finally {
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
}

/** ヘッダーの「出力」とサイドバーの「官公庁帳票」から開く。承認や積算は実行しない。 */
export function MLITExportPanel({ onClose }: { onClose: () => void }) {
    const { currentProject, calculationResult, isLoading, nextStep, hasPendingSaves,
        lastSaveError, memberConflicts, setQuestionListOpen, openBreakdown } = useProjectStore();
    const [projectId] = useState(currentProject?.id);
    const dialog = useRef<HTMLDialogElement>(null);
    const heading = useId();
    const request = useRef<AbortController | null>(null);
    const [loading, setLoading] = useState<ProjectReport | null>(null);
    const [message, setMessage] = useState('');
    const [error, setError] = useState('');
    const [staleResponse, setStaleResponse] = useState(false);
    const sameProject = !!currentProject && currentProject.id === projectId;
    useEffect(() => {
        if (!sameProject) onClose();
    }, [sameProject, onClose]);
    useEffect(() => {
        const panel = dialog.current;
        panel?.showModal();
        return () => {
            request.current?.abort();
            panel?.close();
        };
    }, [sameProject]);

    if (!sameProject) return null;
    const approved = currentProject.settings?.status === 'approved';
    const stale = !!currentProject.calculation_stale_at || staleResponse;
    const completion = calculationResult?.project_id === currentProject.id ? calculationResult.completion : null;
    const coverage = completion?.drawing_coverage;
    const next = nextStep?.projectId === currentProject.id ? nextStep.action : null;
    const blocked = hasPendingSaves || memberConflicts.length > 0;
    const busy = loading !== null;

    const close = () => {
        request.current?.abort();
        onClose();
    };
    const handleExport = async (report: ProjectReport) => {
        if (request.current || blocked) return;
        const controller = new AbortController();
        request.current = controller;
        setLoading(report);
        setMessage('');
        setError('');
        const isCurrent = () => !controller.signal.aborted
            && useProjectStore.getState().currentProject?.id === currentProject.id;
        try {
            const result = await downloadProjectReport(currentProject.id, report, controller.signal);
            if (!isCurrent()) return;
            // 他の画面で編集された後は、表示中の案件情報よりも新しい警告が届くことがある。
            if (result.stale) setStaleResponse(true);
            saveFile(result.blob, result.filename);
            setMessage(`「${result.filename}」のダウンロードを開始しました。`);
        } catch (e) {
            if (isCurrent()) setError(formatApiError(e, '出力できませんでした。積算結果を確認してください。'));
        } finally {
            request.current = null;
            if (isCurrent()) setLoading(null);
        }
    };

    const reportButton = (report: ProjectReport, name: string, description?: string) => (
        <button key={report} type="button" onClick={() => void handleExport(report)}
            disabled={busy || blocked} aria-label={name}
            className={`rounded-lg border px-3 py-2.5 text-left text-sm font-semibold disabled:opacity-50
                ${report === 'excel' || report === 'audit-report'
                    ? 'border-sky-500 bg-sky-900/60 hover:bg-sky-800'
                    : 'border-gray-600 bg-gray-800 hover:border-sky-400 hover:bg-gray-700'}`}>
            {loading === report ? '出力中…' : name}
            {description && <span className="mt-1 block text-xs font-normal text-gray-300">{description}</span>}
        </button>
    );

    return (
        <dialog ref={dialog} aria-labelledby={heading} onCancel={close}
            className="m-auto w-[min(640px,96vw)] max-w-none rounded-xl border border-gray-700 bg-gray-900 p-0 text-white shadow-2xl backdrop:bg-black/65">
            <div className="flex max-h-[92vh] flex-col">
                <header className="flex shrink-0 items-center gap-3 border-b border-gray-700 px-5 py-3">
                    <h2 id={heading} className="shrink-0 text-lg font-semibold">帳票の出力</h2>
                    <span className="truncate text-sm text-gray-300" title={currentProject.name}>{currentProject.name}</span>
                    <button type="button" onClick={close} className="ml-auto shrink-0 rounded border border-gray-600 px-3 py-1 text-sm hover:bg-gray-700">
                        {busy ? '中止して閉じる' : '閉じる'}
                    </button>
                </header>
                <div className="space-y-4 overflow-y-auto px-5 py-4 text-sm">
                    <section className="space-y-1 rounded-lg bg-gray-800 px-3 py-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <strong>{approved ? '案件は承認済み' : '案件は未承認（下書き）'}</strong>
                            <button type="button" disabled={busy} className="text-sky-300 underline disabled:opacity-50"
                                onClick={() => { onClose(); setQuestionListOpen(true); }}>質問の一覧を開く</button>
                        </div>
                        {approved && currentProject.settings?.safety_factor != null &&
                            <p>承認時の安全率 {String(currentProject.settings.safety_factor)}</p>}
                        {stale && <p className="text-amber-200">要再計算（{currentProject.calculation_stale_reason || '入力の変更または計算の未完了'}）。
                            {approved ? '承認状態と保存した数量を確認してください。' : '最新の数量は「積算実行」の後に出力してください。'}</p>}
                        {completion?.status === 'partial' ? <div className="text-amber-200">
                            <p>数量は未確定。計算済み小計 {completion.calculated_count}件
                                {!!completion.provisional_count && `（うち仮の数量 ${completion.provisional_count}件）`}
                                ／計算対象外 {completion.excluded_count}件／入力未確認 {completion.unconfirmed_count}件</p>
                            {/* サーバーの列挙する理由には、未確認・処理失敗の頁数も含まれる。 */}
                            {coverage?.status === 'partial' && (coverage.issues.length > 0
                                ? coverage.issues.map(issue => <p key={issue}>{issue}</p>)
                                : <p>図面照合の未確認 {coverage.pending_page_count}頁／処理失敗 {coverage.failed_page_count}頁</p>)}
                        </div> : !completion && <p className="text-amber-200">{isLoading ? '積算結果を確認中です。' : '数量の確定状態を取得できていません。'}</p>}
                        {completion?.status === 'complete' && completion.calculated_count === 0 &&
                            <p className="text-amber-200">計算済みの部材がありません。図面の取込と積算結果を確認してください。</p>}
                        {next && next.target !== 'export' && !approved && <p>次にすること　{next.label_ja}</p>}
                        <p className="text-xs leading-relaxed text-gray-300">保存済みの数量を使います。出力しても再計算・承認は行いません。提出前に帳票の未確定表示と注記を確認してください。</p>
                    </section>
                    <div className="grid gap-2 sm:grid-cols-2">
                        {reportButton('excel', '数量表を保存（Excel）', '部材ごとの数量と集計を確認')}
                        {reportButton('audit-report', '計算根拠書を保存（PDF）', '採用値と計算の根拠を確認')}
                    </div>
                    <section className="flex flex-wrap items-center gap-3 border-y border-gray-700 py-3">
                        {reportButton('internal-breakdown', '社内内訳書を保存（Excel）')}
                        <div className="flex-1 text-xs text-gray-300">
                            <button type="button" disabled={busy} className="mb-1 text-sm text-sky-300 underline disabled:opacity-50"
                                onClick={() => { onClose(); openBreakdown(); }}>内訳書で単価を確認</button>
                            <p>単価未設定・0円の行は金額に入りません。</p>
                        </div>
                    </section>
                    <section>
                        <h3 className="font-semibold">官公庁様式（Excel）</h3>
                        <p className="mb-2 mt-1 text-xs text-gray-300">国土交通省の数量表を参考にしています。提出先の指定様式と照合してください。</p>
                        <div className="grid gap-2 sm:grid-cols-3">
                            {governmentReports.map(([id, name, description]) => reportButton(id, name, description))}
                        </div>
                    </section>
                </div>
                {(blocked || lastSaveError || busy || message || error) &&
                    <footer className="max-h-[24vh] shrink-0 overflow-y-auto break-all border-t border-gray-700 px-5 py-3 text-sm" role="status">
                        {blocked && <p className="text-amber-200">{hasPendingSaves ? '保存中です。保存後に出力できます。' : '他の人の変更と重なっています。閉じて保存内容を選んでください。'}</p>}
                        {lastSaveError && <p className="text-amber-200">直前の変更を保存できませんでした。出力には保存済みの値を使います。</p>}
                        {busy && '帳票を作成しています…'}
                        {error && <p className="text-red-300">{error}</p>}
                        {message && <p>{message}{staleResponse && <span className="text-amber-200"> 要再計算のため、提出前に数量の確認が必要です。</span>}</p>}
                    </footer>}
            </div>
        </dialog>
    );
}
