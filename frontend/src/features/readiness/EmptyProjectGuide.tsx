/**
 * 部材 0 件の案件の案内（2026-11-24）
 *
 * 部材が無い案件は図面の欄が空で、何をすればよいか分からなかった（基礎伏図 1 枚の案件が止まった）。
 * サイドバーの「次にすること」と同じ 1 手を、図面の欄の真ん中に大きく出す。判定はサーバ（readiness）。
 * サイドバーの案内が取った結果を使い、積算準備は取り直さない。閉じれば手で部材をかき足せる。
 */
'use client';

import React, { useState } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { ContinueStoppedImport } from './ContinueStoppedImport';

const STEPS = [
    '図面を選ぶ（PDF・画像・JWW）',
    '頁の種類を確かめて、読み取りを始める',
    '読取確認で、図面と部材を見比べる',
    '積算して、内訳書を出す',
];
// 次の一手が、上のどの段か（読み取り中は 2 段目）
const STEP_OF: Record<string, number> = {
    store_drawing: 0, import_plan: 1, read_schedule: 1, resume_import: 1, continue_import: 1, import_running: 1,
};

export const EmptyProjectGuide: React.FC = () => {
    const currentProject = useProjectStore(s => s.currentProject);
    const nextStep = useProjectStore(s => s.nextStep);
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const drawMode = useProjectStore(s => s.drawMode);
    const isMeasurementMode = useProjectStore(s => s.isMeasurementMode);
    const openImportWizard = useProjectStore(s => s.openImportWizard);
    const [closedFor, setClosedFor] = useState<string | null>(null);

    if (!currentProject || !nextStep || nextStep.projectId !== currentProject.id || !nextStep.noMembers) return null;
    // 積算準備を取り直すより先に部材が入った時（手でかき足した・取込が終わった直後）は出さない
    if (currentProject.floors?.some(floor => floor.members?.some(member => !member.is_deleted))) return null;
    if (drawMode || isMeasurementMode || closedFor === currentProject.id) return null;

    const { action } = nextStep;
    const importing = !!activeImportTask && activeImportTask.projectId === currentProject.id
        && activeImportTask.status !== 'COMPLETED' && activeImportTask.status !== 'FAILED';
    const waiting = importing || action.target === 'wait';
    const continuing = action.target === 'continue_import' && !!action.task_id;
    if (!waiting && !continuing && action.target !== 'import_wizard') return null;
    const current = importing ? 1 : STEP_OF[action.key] ?? 0;

    return (
        <div className="absolute inset-0 z-10 flex items-center justify-center p-4 pointer-events-none">
            <section
                aria-label="この案件で次にすること"
                className="pointer-events-auto w-full max-w-xl rounded-lg border border-gray-700 bg-gray-900/95 p-5 text-white shadow-2xl"
            >
                <div className="flex items-start gap-3">
                    <div className="flex-1">
                        <h2 className="text-base font-bold">この案件には、まだ部材がありません</h2>
                        <p className="mt-1 text-sm text-gray-300">
                            {waiting
                                ? '図面を読み取っています。進み具合は画面の右下に出ます。終わると部材が入ります。'
                                : action.hint_ja}
                        </p>
                    </div>
                    <button type="button" onClick={() => setClosedFor(currentProject.id)} aria-label="この案内を閉じる"
                        className="text-gray-400 hover:text-white">✕</button>
                </div>
                {!waiting && action.failed_ja && (
                    <p role="status" className="mt-3 rounded border border-amber-600/70 bg-amber-900/20 p-2 text-sm text-amber-200">
                        前の読み取りは、部材が入らないまま終わりました：{action.failed_ja}
                    </p>
                )}
                {!waiting && continuing && (
                    <div className="mt-4">
                        <ContinueStoppedImport projectId={currentProject.id} taskId={action.task_id!} label={action.label_ja} primary
                            drawingId={action.drawing_id} />
                    </div>
                )}
                {!waiting && !continuing && (
                    <button type="button" onClick={() => openImportWizard(action.drawing_id ?? null)}
                        className="mt-4 w-full rounded bg-blue-600 px-4 py-3 text-base font-bold hover:bg-blue-500">
                        {action.label_ja} ▶
                    </button>
                )}
                <ol className="mt-4 grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
                    {STEPS.map((step, index) => (
                        <li key={step} aria-current={index === current ? 'step' : undefined}
                            className={index === current ? 'font-bold text-blue-200'
                                : index < current ? 'text-gray-500' : 'text-gray-300'}>
                            {index < current ? '✓ ' : `${index + 1}. `}{step}
                        </li>
                    ))}
                </ol>
            </section>
        </div>
    );
};
