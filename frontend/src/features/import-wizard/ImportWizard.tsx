/**
 * 図面一括取込ウィザード（WS-F・2026-07-31 import-trust プラン）
 *
 * 3ステップ: ①図面選択 → ②頁の確認と読み取りの開始 → ③進捗
 * - 2026-11-24: 頁の役割と実行の確認を 1 つの画面にまとめた（判定の後に押す所は「読み取りを始める」の 1 つ）。
 *   判定が済んだ図面は、AI を使わずに続きから開ける（窓を閉じても始めからにならない）
 * - 全画面幅モーダル（max-w-6xl）・横並びレイアウト（縦スタック禁止ルール準拠）
 * - AI判定は初期値であって固定でない（人間の修正が常に勝つ）
 * - 2026-11-11: 頁の役割と階を最初から入れておく（図名・階の表記から）。案件に無い階は、
 *   高さの候補つきで一覧にして、その場で作って割り当てられる。決まりは pagePlan.ts
 * - 実行後の追跡は importTaskWatcher（パネルを閉じても継続）
 */
'use client';

import { AiStatusNotice } from '@/components/AiStatusNotice';
import { useAiStatus } from '@/hooks/useAiStatus';
import { useProjectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { readingV2ViewApi } from '@/features/reading-v2/readingV2ViewApi';
import React, { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import {
    type BatchPageRole,
    apiErrorStatus, batchImportApi, drawingsApi, floorsApi, projectsApi, readingV2Api, schedulesApi, spatialCalcApi,
} from '@/services/api';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import {
    DRAWING_FILE_ACCEPT,
    DRAWING_FORMATS_LABEL,
    drawingFileKind,
    drawingFileValidationError,
    dxfEmptyImportMessage,
    dxfImportUnitWarning,
    dxfHeightMissingMessage,
    DXF_REFRESH_FAILED_MESSAGE,
} from '@/lib/drawing-file-formats';
import {
    type Role, FIGURE_ROLES, matchFloor, missingFloors, parseElevation, toRole, unassignedPlanPages,
} from './pagePlan';
import { clearPageEdits, loadPageEdits, readingDollars, readingMinutes, savePageEdits } from './importDraft';
import { DrawingReadingPlanPanel } from './DrawingReadingPlanPanel';
import { isStoredJww, useJwwRegions } from './JwwRegionEditor';
import { ScheduleReviewPanel } from '@/components/ScheduleReviewPanel';

// 頁判定の待ち方。通常は数十秒で終わる
const CLASSIFY_POLL_INTERVAL_MS = 2000;
const CLASSIFY_MAX_STATUS_FAILURES = 10;
// 頁の判定は 1 頁ずつ進む（100 頁を超える図面では 10 分を超える）。待ち時間そのものに上限は置かず、
// 進み具合が変わらなくなった時だけ手動の選択へ切り替える（取込の進捗カードと同じ「5 分間更新なし」）。
const CLASSIFY_STALL_MS = 5 * 60 * 1000;
// この頁数を超える図面では、対象外の頁のカードを最初は畳む
const COLLAPSE_SKIPPED_OVER = 20;

interface PageRow {
    page: number;
    role: Role;
    aiRole: string | null;       // AI 初期判定（修正差分の表示用）
    // 判定の出所。'title_text' は図枠の図名の文字から決めた頁（AI へ画像を送っていない）
    aiSource: string | null;
    title: string | null;
    floorLabel: string | null;
    // 図名に階が 2 つ以上書かれている頁（1 枚に 2 つの伏図・複数の階に共通の伏図）。初期値は最初の階。人が確かめる
    floorLabels: string[];
    // 伏図の注記（2FL=1FL+5,000）からたどれた階の高さの候補（1FL を 0 とした m）。たどれない階は null
    floorElevation: number | null;
    floorElevationNote: string | null;
    confidence: number | null;
    // FLOOR_PLAN のみ。null は「未選択」（図面の階に合う階が案件に無い）。未選択のままでは実行できない
    floorId: string | null;
    // SCHEDULE のみ（段階2-3）: この断面リストが何階の断面か。
    // null = 共通（階を特定しない断面表）。既定を「現在の階」にしない ──
    // 階を特定した断面は他階から引き当てられないため、推測で階を付けると
    // 他階の部材が「断面なし」になって数量の根拠が消える
    scheduleFloorId: string | null;
    // AI が判定できたか。false は「その他と判定した」ではなく「判定できなかった」。
    // レート制限等で落ちた伏図がスキップ既定に紛れると階まるごと数量から消える
    aiOk: boolean;
    aiError: string | null;
    // 人がこの頁の役割か階を変えたか。変えた頁は、後から届いた判定で上書きしない
    touched: boolean;
}

interface WizardState {
    step: 1 | 2 | 3;
    drawingId: string | null;
    pages: PageRow[];
    mode: 'replace' | 'append';
}

type Action =
    | { type: 'SET_DRAWING'; drawingId: string | null }
    | { type: 'SET_PAGES'; pages: PageRow[] }
    | { type: 'PATCH_PAGE'; page: number; patch: Partial<PageRow> }
    | { type: 'SET_MODE'; mode: 'replace' | 'append' }
    | { type: 'GO'; step: WizardState['step'] };

function reducer(state: WizardState, action: Action): WizardState {
    switch (action.type) {
        case 'SET_DRAWING':
            return { ...state, drawingId: action.drawingId, pages: [] };
        case 'SET_PAGES':
            return { ...state, pages: action.pages };
        case 'PATCH_PAGE':
            return {
                ...state,
                pages: state.pages.map(p => p.page === action.page ? { ...p, ...action.patch, touched: true } : p),
            };
        case 'SET_MODE':
            return { ...state, mode: action.mode };
        case 'GO':
            return { ...state, step: action.step };
        default:
            return state;
    }
}

const ROLE_LABEL: Record<string, string> = {
    FLOOR_PLAN: '伏図（部材を拾う）',
    SCHEDULE: '断面リスト（符号表・寸法を読む）',
    COLUMN_KEY: '柱の符号の図（柱芯線図）',
    SECTION: '断面図・軸組図（図ごとに読む）',
    DETAIL: '詳細図（図ごとに読む）',
    SKIP: '対象外',
};
const ROLE_SHORT: Record<string, string> = {
    FLOOR_PLAN: '伏図', SCHEDULE: '符号表', COLUMN_KEY: '柱の符号', SECTION: '断面図', DETAIL: '詳細図',
};

// 伏図の柱・壁が、どの階のものか（案件の設定 plan_vertical_members）。図面の描き方で変わる扱い。
// 既定は「その階の床から上」。一括取込は、柱リストの階と読んだ柱の符号を突き合わせて候補を残すので
// （plan_vertical_members_suggested）、人がまだ選んでいない案件では、その候補を最初から入れて理由を示す
type VerticalChoice = 'above' | 'below';
const VERTICAL_CHOICES: Array<{ value: VerticalChoice; label: string }> = [
    { value: 'above', label: 'その階の床から上に立つ柱・壁' },
    { value: 'below', label: '1 つ下の階の柱・壁（その階の床を支える）' },
];
const verticalLabel = (value: VerticalChoice) => VERTICAL_CHOICES.find(c => c.value === value)!.label;
const isVerticalChoice = (value: unknown): value is VerticalChoice => value === 'above' || value === 'below';
const savedVerticalOf = (settings: Record<string, unknown> | undefined): VerticalChoice | null =>
    isVerticalChoice(settings?.plan_vertical_members) ? settings.plan_vertical_members : null;
const verticalSuggestionOf = (settings: Record<string, unknown> | undefined): { value: VerticalChoice; reason: string } | null => {
    const suggested = settings?.plan_vertical_members_suggested as { value?: unknown; reason?: unknown } | undefined;
    return suggested && isVerticalChoice(suggested.value)
        ? { value: suggested.value, reason: typeof suggested.reason === 'string' ? suggested.reason : '' } : null;
};

export const ImportWizard: React.FC<{
    onClose: () => void;
    /** 続きから始める図面（頁の判定が済んでいれば、頁の確認の画面から開く） */
    initialDrawingId?: string | null;
}> = ({ onClose, initialDrawingId = null }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const { restriction } = useProjectEditRestriction();
    const projectFloors = useMemo(() => currentProject?.floors ?? [], [currentProject?.floors]);
    // 頁の判定は待っている間に終わる。終わった時に「その時点の」頁と階を見るための控え
    // （待ち始めた時の値を使うと、待っている間に人が直した役割や階が判定の結果で消える）
    const latestPages = useRef<PageRow[]>([]);
    const latestFloors = useRef(projectFloors);
    useEffect(() => { latestFloors.current = projectFloors; }, [projectFloors]);
    const aiStatus = useAiStatus();
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const nextStep = useProjectStore(s => s.nextStep);
    const importInProgress = !!activeImportTask
        && activeImportTask.projectId === currentProject?.id
        && activeImportTask.status !== 'COMPLETED'
        && activeImportTask.status !== 'FAILED';
    const [state, dispatch] = useReducer(reducer, {
        step: 1, drawingId: null, pages: [], mode: 'replace',
    });
    useEffect(() => { latestPages.current = state.pages; }, [state.pages]);
    // 開き直し・通信断の間も、既存の取込を追跡し新しい取込を重ねない。
    const visibleStep = importInProgress ? 3 : state.step;

    // ---- 図面一覧（Step1） ----
    type DrawingRow = {
        id: string; filename: string; page_count: number; size_bytes: number; mime?: string;
        /** 頁の判定の結果（済んでいなければ null） */
        page_roles?: unknown[] | null;
    };
    const [drawings, setDrawings] = useState<DrawingRow[]>([]);
    const [uploading, setUploading] = useState(false);
    const [pilotStarting, setPilotStarting] = useState(false);
    const [connectingSaved, setConnectingSaved] = useState(false);
    const [savedError, setSavedError] = useState('');
    const mounted = useRef(false);
    useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
    const [draggingFile, setDraggingFile] = useState(false);
    const [scheduleTotal, setScheduleTotal] = useState<number | null>(null);
    const selectedDrawing = drawings.find(d => d.id === state.drawingId) ?? null;
    const selectedPdf = selectedDrawing?.mime === 'application/pdf'
        || (!selectedDrawing?.mime && /\.pdf$/i.test(selectedDrawing?.filename ?? ''));
    const savedReadOnly = !!restriction || currentProject?.settings?.status === 'approved';
    const selectedRoles = selectedDrawing?.page_roles ?? null;
    const jww = useJwwRegions(currentProject?.id, selectedDrawing && isStoredJww(selectedDrawing)
        ? selectedDrawing.id : null);

    // 開いた時に 1 回だけ: 続きから始める図面（指定が無ければ、1 件だけの図面）を選んでおく
    const opened = useRef(false);
    const openAt = (rows: DrawingRow[]) => {
        if (opened.current) return;
        opened.current = true;
        const target = rows.find(d => d.id === initialDrawingId) ?? (rows.length === 1 ? rows[0] : null);
        if (!target) return;
        dispatch({ type: 'SET_DRAWING', drawingId: target.id });
        if (target.id === initialDrawingId && target.page_roles && !isStoredJww(target)) showSavedRoles(target);
    };

    // 開いた時の一覧の答えが、保管の後の一覧より遅れて届くことがある。最後に頼んだ答えだけを使う
    const refreshRequest = useRef(0);
    const refresh = async () => {
        if (!currentProject) return;
        const request = ++refreshRequest.current;
        try {
            const data = await drawingsApi.list(currentProject.id);
            if (request !== refreshRequest.current) return;
            const rows: DrawingRow[] = data.drawings ?? [];
            setDrawings(rows);
            openAt(rows);
        } catch (e) { notifyApiError(e, { fallback: '保管済み図面の一覧を取得できませんでした' }); }
        try {
            const s = await schedulesApi.list(currentProject.id);
            setScheduleTotal(s.total ?? 0);
        } catch (e) { notifyApiError(e, { fallback: '断面リストの一覧を取得できませんでした' }); }
    };
    useEffect(() => { refresh(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    const handleUpload = async (file: File) => {
        if (importInProgress || connectingSaved) return;
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        const validationError = drawingFileValidationError(file);
        if (validationError) {
            toast.error(validationError);
            return;
        }

        if (drawingFileKind(file.name) === 'dxf') {
            if (!currentFloorId) {
                toast.error('DXFの取込先となる階を選択してください');
                return;
            }
            setUploading(true);
            const toastId = toast.loading(`DXFを取り込み中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
            try {
                const res = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
                const count = Number(res.count ?? 0);
                if (count > 0) {
                    const unitWarning = dxfImportUnitWarning(res);
                    if (unitWarning) toast.warning(unitWarning, { duration: 12000 });
                    const heightMissing = dxfHeightMissingMessage(res);
                    if (heightMissing) toast.warning(heightMissing, { duration: 15000 });
                    const refreshed = await fetchProject(
                        currentProject.id,
                        { onlyIfCurrent: true },
                    );
                    if (!refreshed) {
                        toast.warning(DXF_REFRESH_FAILED_MESSAGE, { id: toastId, duration: 12000 });
                        return;
                    }
                    toast.success(`DXFから${count}部材を追加しました`, { id: toastId });
                    onClose();
                } else {
                    toast.error(dxfEmptyImportMessage(res), { id: toastId });
                }
            } catch (e: any) {
                notifyApiError(e, { id: toastId });
            } finally {
                setUploading(false);
            }
            return;
        }

        setUploading(true);
        const toastId = toast.loading(`図面を保管中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
        try {
            const res = await drawingsApi.upload(currentProject.id, file);
            opened.current = true;
            await refresh();
            // 一覧を取り直せなかった時も、保管した図面は選べる（選んだのに一覧に無いと、判定が始まらず止まる）
            setDrawings(rows => rows.some(row => row.id === res.id) ? rows : [res as DrawingRow, ...rows]);
            dispatch({ type: 'SET_DRAWING', drawingId: res.id });
            toast.success(res.message ?? '図面を保管しました', { id: toastId });
        } catch (e: any) {
            notifyApiError(e, { id: toastId });
        } finally {
            setUploading(false);
        }
    };

    // ---- 頁分類（Step2 遷移時） ----
    // 判定している図面。待っている間に別の図面を選んだら、届いた判定をその図面へ入れない
    const [classifyingId, setClassifyingId] = useState<string | null>(null);
    const classifying = classifyingId !== null && classifyingId === state.drawingId;
    const latestDrawingId = useRef<string | null>(null);
    useEffect(() => { latestDrawingId.current = state.drawingId; }, [state.drawingId]);

    const startClassify = async () => {
        if (jww.editing || jww.selection) return;
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        if (!currentFloorId) {
            toast.error('取込先となる階を選択してください');
            return;
        }
        if (!state.drawingId || !selectedDrawing) {
            toast.error('図面を選択してください');
            return;
        }
        const drawing = selectedDrawing;
        const applyClassification = (aiPages: any[] | null) => {
            if (latestDrawingId.current === drawing.id) applyRoles(drawing, aiPages);
        };
        dispatch({ type: 'GO', step: 2 });
        setClassifyingId(drawing.id);
        try {
            const res = await drawingsApi.classifyPages(currentProject.id, state.drawingId);
            // 過去の判定キャッシュがあれば即時表示し、新判定は完了後に上書き
            if (res.cached_page_roles) applyClassification(res.cached_page_roles);
            if (res.task_id) {
                // 分類タスクを軽量ポーリング（1 頁あたり数秒・完了で頁一覧を更新）
                // 手動選択へ落とせば取込は続けられるので、進まなくなった時は待ち続けない
                let lastChangeAt = Date.now();
                let lastSignature = '';
                let statusFailures = 0;
                for (;;) {
                    await new Promise(r => setTimeout(r, CLASSIFY_POLL_INTERVAL_MS));
                    let task;
                    try {
                        task = await spatialCalcApi.getTaskStatus(res.task_id);
                        statusFailures = 0;
                    } catch (e) {
                        statusFailures += 1;
                        if (apiErrorStatus(e) === 404 || statusFailures >= CLASSIFY_MAX_STATUS_FAILURES) {
                            toast.warning('AI判定の状況を確認できないため、全頁を手動で選択してください');
                            applyClassification(null);
                            break;
                        }
                        continue;  // 一時的な通信断は待つ
                    }
                    if (task.status === 'COMPLETED') {
                        applyClassification(task.result?.pages ?? []);
                        break;
                    }
                    if (task.status === 'FAILED') {
                        toast.warning('AI判定に失敗したため、全頁を手動で選択してください');
                        applyClassification(null);
                        break;
                    }
                    const signature = JSON.stringify([
                        task.status, task.result?.progress, task.result?.message, task.result?.ai_note,
                    ]);
                    if (signature !== lastSignature) {
                        lastSignature = signature;
                        lastChangeAt = Date.now();
                    }
                    if (Date.now() - lastChangeAt > CLASSIFY_STALL_MS) {
                        toast.warning('AI判定が5分間進んでいないため、全頁を手動で選択してください');
                        applyClassification(null);
                        break;
                    }
                }
            }
        } catch (e: any) {
            toast.warning(`AI判定を実行できませんでした（${formatApiError(e)}）。全頁を手動で選択してください`);
            applyClassification(null);
        } finally {
            setClassifyingId(id => (id === drawing.id ? null : id));
        }
    };

    // 判定が済んだ図面を、AI を使わずに開く（前に開いた時の判定の結果と、人の直しの控えから）
    const showSavedRoles = (drawing: DrawingRow) => {
        if (!drawing.page_roles) return;
        applyRoles(drawing, drawing.page_roles as any[]);
        dispatch({ type: 'GO', step: 2 });
    };

    const chooseRegionRole = (role: 'FLOOR_PLAN' | 'SCHEDULE') => {
        if (!selectedDrawing || !jww.selection || jww.editing) return;
        // 全図での判定結果や以前の階を、今回の範囲に引き継がない。
        dispatch({ type: 'SET_PAGES', pages: [{
            page: 1, role, aiRole: null, aiSource: null, title: null, floorLabel: null,
            floorLabels: [], floorElevation: null, floorElevationNote: null, confidence: null,
            floorId: currentFloorId ?? null, scheduleFloorId: null, aiOk: true, aiError: null, touched: true,
        }] });
        dispatch({ type: 'GO', step: 2 });
    };

    const applyRoles = (drawing: DrawingRow, aiPages: any[] | null) => {
        const count = drawing.page_count;
        const edits = loadPageEdits(drawing.id, latestFloors.current);
        const byPage = new Map<number, any>((aiPages ?? []).map(p => [p.page, p]));
        // 伏図が 1 枚だけの図面（基礎伏図 1 枚など）は、これまでどおり今見ている階を初期値にする。
        // 伏図が複数ある図面で階が合わない頁を今見ている階へ入れると、別の階の部材が重なって入る
        const planPageCount = (aiPages ?? []).filter(p => toRole(p?.role) === 'FLOOR_PLAN').length;
        const rows: PageRow[] = Array.from({ length: count }, (_, i) => {
            const p = i + 1;
            const ai = byPage.get(p);
            const prev = latestPages.current.find(r => r.page === p);
            const edit = prev ? undefined : edits.get(p);   // 前に開いた時の人の直し（この画面で直した物が勝つ）
            // 新しい判定が届かなかった時（失敗・停止）は、いま表示している頁をそのまま残す
            // （前回の判定の控えを表示していた場合に、70 頁ぶんの仕分けを白紙に戻さない）
            if (aiPages === null && prev) return prev;
            const kept = prev?.touched ? prev : edit ?? null;   // 人が直した頁だけ、前の値を残す
            const floorLabel: string | null = ai?.floor_label ?? null;
            // 伏図の階: 図面の階の表記（2階・R階）に合う案件の階を最初から入れる。合う階が無い時は未選択
            // （今見ている階へ黙って入れない）。階の表記が無い頁と、伏図が 1 枚だけの図面は、今見ている階を初期値にする
            const matched = matchFloor(floorLabel, latestFloors.current);
            const initialFloorId = matched?.id ?? (floorLabel && planPageCount > 1 ? null : currentFloorId ?? null);
            return {
                page: p,
                // 人間が既に修正済みの行は AI 再判定で上書きしない（人間の修正が常に勝つ）
                role: kept ? kept.role : toRole(ai?.role),
                aiRole: ai?.role ?? null,
                aiSource: ai?.source ?? null,
                title: ai?.title ?? null,
                floorLabel,
                floorLabels: Array.isArray(ai?.floor_labels) ? ai.floor_labels.filter((v: unknown) => typeof v === 'string') : [],
                floorElevation: typeof ai?.floor_elevation === 'number' ? ai.floor_elevation : null,
                floorElevationNote: ai?.floor_elevation_note ?? null,
                confidence: ai?.confidence ?? null,
                aiOk: ai ? ai.ok !== false : true,
                aiError: ai?.error ?? null,
                floorId: kept ? kept.floorId : initialFloorId,
                scheduleFloorId: kept ? kept.scheduleFloorId : null,
                touched: !!kept,
            };
        });
        dispatch({ type: 'SET_PAGES', pages: rows });
    };

    // 人の直しを控える（窓を閉じても、続きを開いた時に戻せるように）
    useEffect(() => {
        if (state.drawingId && !jww.selection) savePageEdits(state.drawingId, state.pages);
    }, [state.drawingId, state.pages, jww.selection]);

    // ---- 実行（Step2 → Step3） ----
    const plan = useMemo(() => ({
        schedules: state.pages.filter(p => p.role === 'SCHEDULE'),
        columnKeys: state.pages.filter(p => p.role === 'COLUMN_KEY'),
        plans: state.pages.filter(p => p.role === 'FLOOR_PLAN'),
        figures: state.pages.filter(p => FIGURE_ROLES.includes(p.role)),
        skips: state.pages.filter(p => p.role === 'SKIP'),
    }), [state.pages]);

    // 案件にまだ無い階（伏図の階の表記から）と、階が決まっていない伏図の頁
    const floorsToCreate = useMemo(
        () => missingFloors(state.pages, projectFloors), [state.pages, projectFloors]);
    const unassigned = useMemo(() => unassignedPlanPages(state.pages), [state.pages]);
    // 「読み取りを始める」で一緒に作る階に入る頁は、決まっていない頁に数えない
    const undecided = useMemo(() => {
        const toCreate = new Set(floorsToCreate.flatMap(floor => floor.pages));
        return unassigned.filter(page => !toCreate.has(page));
    }, [unassigned, floorsToCreate]);
    // 作る階の高さの入力（階の名前 → 文字）。候補がある階は最初から入れておき、人が直した値を優先する
    const [elevationInputs, setElevationInputs] = useState<Record<string, string>>({});
    const [creatingFloors, setCreatingFloors] = useState(false);
    // 頁の多い図面（構造図一式で 70 頁など）は、対象外の頁のカードを畳んで、取り込む頁を先に見せる。
    // 判定できなかった頁と、人が役割を変えた頁は畳まない（見落とすと階まるごと数量から消える）
    const [showSkipped, setShowSkipped] = useState(false);
    const collapsible = state.pages.length > COLLAPSE_SKIPPED_OVER;
    const visiblePages = useMemo(
        () => state.pages.filter(p => !collapsible || showSkipped || p.role !== 'SKIP' || !p.aiOk || p.touched),
        [state.pages, collapsible, showSkipped]);
    const planFloorNames = useMemo(() => plan.plans.map(p =>
        projectFloors.find(f => f.id === p.floorId)?.name ?? (p.floorLabel ? `${p.floorLabel}（未選択）` : '未選択')),
        [plan.plans, projectFloors]);
    const elevationText = (name: string, candidate: number | null) =>
        elevationInputs[name] ?? (candidate != null ? String(candidate) : '');

    const floorTargets = floorsToCreate.map(floor => ({
        ...floor, value: parseElevation(elevationText(floor.name, floor.elevation)),
    }));
    const floorsWithoutHeight = floorTargets.filter(target => target.value == null).map(target => target.name);

    /** 案件に無い階を作って割り当てる。戻り値は 頁 → 作った階。途中で失敗したら null（作れた階までは割り当てる） */
    const createFloors = async (): Promise<Map<number, string> | null> => {
        if (!currentProject) return null;
        const created: { name: string; id: string; pages: number[] }[] = [];
        let failed = false;
        setCreatingFloors(true);
        try {
            for (const target of floorTargets) {
                const floor = await floorsApi.create(currentProject.id, { name: target.name, elevation: target.value! });
                created.push({ name: target.name, id: floor.id, pages: target.pages });
            }
            toast.success(`階を ${created.length} 件作りました（${created.map(c => c.name).join('・')}）`);
        } catch (e) {
            failed = true;
            notifyApiError(e, { fallback: '階を作れませんでした' });
        } finally {
            // 途中で失敗しても、作れた階までは割り当てる（作った階を宙に浮かせない）
            for (const item of created) {
                for (const page of item.pages) {
                    dispatch({ type: 'PATCH_PAGE', page, patch: { floorId: item.id } });
                }
            }
            // 失敗した時も取り直す（応答だけ失われた・ほかの人が先に作った同じ名前の階を、次に開いた時に使えるように）
            if (created.length > 0 || failed) await fetchProject(currentProject.id, { onlyIfCurrent: true });
            setCreatingFloors(false);
        }
        return failed ? null : new Map(created.flatMap(item => item.pages.map(page => [page, item.id] as const)));
    };

    const handleCreateFloors = async () => {
        if (!currentProject || creatingFloors) return;
        if (floorsWithoutHeight.length > 0) {
            toast.error('高さが入っていない階があります。図面で確かめて m で入力してください');
            return;
        }
        await createFloors();
    };

    // AIが判定できなかった頁（「その他と判定した頁」とは別物）
    const unclassified = useMemo(
        () => state.pages.filter(p => !p.aiOk), [state.pages]);

    // 伏図の柱・壁の階。人が選んだ値 → 前回の取込が残した候補 → 既定（その階の床から上）の順で最初の値を入れる。
    // 保存済みの扱いと違う値で実行する時だけ、実行の前に保存する
    const savedVertical = savedVerticalOf(currentProject?.settings);
    const verticalSuggestion = verticalSuggestionOf(currentProject?.settings);
    const initialVertical: VerticalChoice = savedVertical ?? verticalSuggestion?.value ?? 'above';
    const [vertical, setVertical] = useState<VerticalChoice>(initialVertical);
    useEffect(() => { setVertical(initialVertical); }, [currentProject?.id, initialVertical]);
    const verticalFromSuggestion = savedVertical === null && verticalSuggestion !== null
        && vertical === verticalSuggestion.value;

    const startPilot = async () => {
        if (!currentProject || !currentFloorId || !selectedDrawing || importInProgress || pilotStarting || connectingSaved) return;
        setPilotStarting(true);
        try {
            const result = await readingV2Api.start(currentProject.id, selectedDrawing.id, currentFloorId);
            importTaskWatcher.start({
                taskId: result.task_id, projectId: currentProject.id, floorId: currentFloorId, readingV2Pilot: true,
            });
            dispatch({ type: 'GO', step: 3 });
        } catch (error) {
            notifyApiError(error, { fallback: '開発用の読み取りを開始できませんでした' });
        } finally {
            setPilotStarting(false);
        }
    };
    const openPilotQuestions = () => {
        onClose();
        useProjectStore.getState().setQuestionListOpen(true, null, true);
    };
    const connectSavedReading = async () => {
        if (!currentProject?.reading_v2_saved || !selectedDrawing || !selectedPdf || savedReadOnly || uploading
            || connectingSaved || importInProgress || pilotStarting || classifying) return;
        const projectId = currentProject.id;
        setConnectingSaved(true);
        setSavedError('');
        try {
            const connection = await readingV2ViewApi.connect(projectId, selectedDrawing.id);
            if (!mounted.current || useProjectStore.getState().currentProject?.id !== projectId) return;
            if (connection.drawing_id !== selectedDrawing.id || connection.status === 'idle') {
                setSavedError('選んだPDFの読取結果を照合できませんでした。');
                return;
            }
            if (connection.status === 'failed') {
                setSavedError(connection.message || '保存した読取結果を照合できませんでした。');
                return;
            }
            onClose();
            useProjectStore.getState().setQuestionListOpen(true, null);
        } catch (error) {
            if (mounted.current) setSavedError(formatApiError(error, '保存した読取結果を開けませんでした'));
        } finally {
            if (mounted.current) setConnectingSaved(false);
        }
    };

    const handleRun = async () => {
        if (importInProgress || creatingFloors || jww.editing || blockedReason) return;
        if (!currentProject || (!currentFloorId && floorTargets.length === 0)) {
            toast.error('プロジェクトまたは取込先の階が選択されていません');
            return;
        }
        if (!state.drawingId) {
            toast.error('図面を選択してください');
            return;
        }
        if (undecided.length > 0 || floorsWithoutHeight.length > 0) return; // ボタンは理由を出して押せない
        // 案件に無い階は、読み取りと同じ 1 回で作る（画面に出ている名前と高さのまま）。作れなければ読み取りを始めない
        const newFloors = floorTargets.length > 0 ? await createFloors() : new Map<number, string>();
        if (newFloors === null) return;
        const defaultFloorId = currentFloorId ?? [...newFloors.values()][0];
        const toastId = toast.loading('図面の読み取りを始めています…');
        try {
            const entries = [...plan.schedules, ...plan.columnKeys, ...plan.plans, ...plan.figures].map(p => ({
                page: p.page,
                role: p.role as BatchPageRole,
                ...(jww.selection ? { jww_selection: jww.selection } : {}),
                // 符号表頁も階を送る（段階2-3）。実図面の柱リストは同一符号C1が
                // 階ごとに違う断面を持つため、その階の断面として保存する。
                // 未選択（null）は「共通」＝階の断面が無いときのフォールバック。柱の符号の図は階を持たない
                floor_id: p.role === 'FLOOR_PLAN' ? p.floorId ?? newFloors.get(p.page) ?? null : p.role === 'SCHEDULE' ? p.scheduleFloorId : null,
            }));
            // 今の扱い（未設定なら「その階の床から上」）と違う時と、候補と違う値を人が選んだ時に保存する
            // （候補を採らなかったことも残す。次に開いた時に、同じ候補をまた入れないため）。失敗したら取込を始めない
            const differs = vertical !== (savedVertical ?? 'above');
            const declined = savedVertical === null && verticalSuggestion !== null && vertical !== verticalSuggestion.value;
            if (differs || declined) {
                await projectsApi.update(currentProject.id, { settings: { plan_vertical_members: vertical } });
                await fetchProject(currentProject.id, { onlyIfCurrent: true });
            }
            const res = await batchImportApi.start(
                currentProject.id, defaultFloorId, state.drawingId, state.mode, entries);
            importTaskWatcher.start({
                taskId: res.task_id, projectId: currentProject.id,
                floorId: defaultFloorId, toastId,
            });
            if (!jww.selection) clearPageEdits(state.drawingId);
            dispatch({ type: 'GO', step: 3 });
        } catch (e: any) {
            notifyApiError(e, { id: toastId });
        }
    };

    if (!currentProject) return null;
    if (typeof document === 'undefined') return null;
    const floors = projectFloors;

    // 既にある部材（置き換え・追記を選ぶ必要があるか）。部材が 1 つも無い案件では選ばせない
    // （「無い」は積算準備の答えで確かめる。部材の一覧を読み込む前の空と取り違えない）
    const hasMembers = !(nextStep?.projectId === currentProject.id && nextStep.noMembers)
        || floors.some(f => f.members?.some(m => !m.is_deleted));
    const readCount = plan.plans.length + plan.schedules.length + plan.columnKeys.length + plan.figures.length;
    const [minMinutes, maxMinutes] = readingMinutes(
        plan.plans.length, plan.schedules.length, plan.columnKeys.length, plan.figures.length);
    const [minDollars, maxDollars] = readingDollars(
        plan.plans.length, plan.schedules.length, plan.columnKeys.length, plan.figures.length);
    // 押せない理由は 1 つだけ、直す順に出す
    const blockedReason = classifying ? '頁の判定が終わると押せます'
        : jww.selection && (plan.columnKeys.length || plan.figures.length) ? '範囲指定は伏図と断面リストで使えます'
        : creatingFloors ? '階を作っています'
        : undecided.length > 0 ? `階が決まっていない伏図の頁があります（p${undecided.join(', p')}）`
        : floorsWithoutHeight.length > 0 ? `高さが入っていない階があります（${floorsWithoutHeight.join('・')}）。図面で確かめて m で入力してください`
        : readCount === 0 ? '読み取る頁がありません。頁の種類で「伏図」を選んでください'
        : aiStatus.blocked ? 'AI の読み取りは今使えません' : null;

    const stepChip = (n: WizardState['step'], label: string) => (
        <div className={`flex items-center gap-1.5 ${visibleStep === n ? 'text-indigo-300 font-bold' : 'text-gray-500'}`}>
            <span className={`inline-flex items-center justify-center w-5 h-5 rounded-full text-xs
                ${visibleStep > n ? 'bg-emerald-600' : visibleStep === n ? 'bg-indigo-600' : 'bg-gray-700'}`}>
                {visibleStep > n ? '✓' : n}
            </span>
            <span className="text-sm">{label}</span>
        </div>
    );

    // Portal 必須: 本コンポーネントは Sidebar（transition-transform 付き aside）内から
    // 開かれるが、transform を持つ祖先の内側では fixed が viewport 基準にならず、
    // モーダルがサイドバー幅（w-64）に閉じ込められる（2026-07-31 視覚検証ループで実検出）
    return createPortal(
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-6">
            <div className="w-full max-w-6xl max-h-[92vh] bg-gray-900 border border-gray-700 rounded-lg shadow-2xl text-white flex flex-col">
                {/* ヘッダー: タイトル + ステップバー（横並び） */}
                <div className="flex items-center gap-6 px-5 py-3 border-b border-gray-700 shrink-0">
                    <h2 className="text-lg font-bold shrink-0">📚 図面一括取込</h2>
                    <div className="flex items-center gap-4 flex-1">
                        {stepChip(1, '図面を選ぶ')}
                        <div className="h-px w-6 bg-gray-600" />
                        {stepChip(2, '頁を確かめて読み取りを始める')}
                        <div className="h-px w-6 bg-gray-600" />
                        {stepChip(3, '進み具合')}
                    </div>
                    <button onClick={onClose}
                        aria-label="図面一括取込を閉じる"
                        title="閉じる（読み取り中は右下のカードで追えます。始める前なら、案件の画面の「次にすること」から続きを開けます）"
                        className="text-gray-400 hover:text-white text-xl">✕</button>
                </div>

                {/* 本体: 左カラム + メイン領域（スクロールはメイン内のみ） */}
                <div className="flex flex-1 min-h-0">
                    {/* 左カラム（図面を選ぶ時だけ。頁の確認では右に読み取りの内容を出す） */}
                    {visibleStep === 1 && <div className="w-64 shrink-0 border-r border-gray-700 p-4 space-y-3 overflow-y-auto">
                        <div className="text-xs text-gray-400">保管済み図面</div>
                        {drawings.length === 0 && (
                            <div className="text-xs text-gray-500">まだ保管された図面がありません</div>
                        )}
                        {drawings.map(d => (
                            <button key={d.id}
                                disabled={connectingSaved}
                                onClick={() => { setSavedError(''); dispatch({ type: 'SET_DRAWING', drawingId: d.id }); }}
                                className={`w-full text-left px-2 py-1.5 rounded text-xs border
                                    ${state.drawingId === d.id
                                        ? 'border-indigo-500 bg-indigo-900/30 text-indigo-200'
                                        : 'border-gray-700 hover:bg-gray-800 text-gray-300'}`}>
                                📁 {d.filename}
                                <span className="block text-gray-500">
                                    全{d.page_count}頁・{(d.size_bytes / 1024 / 1024).toFixed(1)}MB{d.page_roles ? '・頁の判定済み' : ''}
                                </span>
                            </button>
                        ))}
                        <div
                            onDragEnter={(e) => { e.preventDefault(); if (!uploading) setDraggingFile(true); }}
                            onDragOver={(e) => { e.preventDefault(); if (!uploading) setDraggingFile(true); }}
                            onDragLeave={(e) => {
                                e.preventDefault();
                                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDraggingFile(false);
                            }}
                            onDrop={(e) => {
                                e.preventDefault();
                                setDraggingFile(false);
                                if (!uploading) {
                                    const dropped = e.dataTransfer.files[0];
                                    if (dropped) void handleUpload(dropped);
                                }
                            }}
                            className={`rounded border border-dashed text-center transition-colors
                                ${draggingFile ? 'border-indigo-400 bg-indigo-900/30' : 'border-gray-500'}`}
                        >
                            <label className={`block w-full px-2 py-2 text-xs cursor-pointer
                                ${uploading ? 'text-gray-500' : 'text-gray-300 hover:bg-gray-800'}`}>
                                {uploading ? '取込中…' : '＋ 選択またはドロップ'}
                                <input
                                    type="file"
                                    accept={DRAWING_FILE_ACCEPT}
                                    className="hidden"
                                    disabled={uploading || connectingSaved}
                                    onChange={(e) => {
                                        const selected = e.currentTarget.files?.[0];
                                        e.currentTarget.value = '';
                                        if (selected) void handleUpload(selected);
                                    }}
                                />
                            </label>
                            <div className="px-1 pb-2 text-[10px] leading-tight text-gray-500">
                                {DRAWING_FORMATS_LABEL}<br />
                                DXFは現在の階へ直接取込
                            </div>
                        </div>
                        <div className="pt-2 border-t border-gray-700 text-xs text-gray-400">
                            断面リスト（符号表）の登録:{' '}
                            <span className={scheduleTotal ? 'text-emerald-400' : 'text-gray-300'}>
                                {scheduleTotal ?? '—'} 符号
                            </span>
                            {scheduleTotal === 0 && (
                                <div className="text-gray-400 mt-1">
                                    伏図だけでも始められます。断面リストを後から追加したら、寸法を照合してください。
                                </div>
                            )}
                        </div>
                    </div>}

                    {/* メイン領域 */}
                    <div className="flex-1 min-w-0 p-4 overflow-y-auto">
                        {visibleStep === 1 && (
                            <div className={`min-h-full flex flex-col items-center gap-4 text-center ${jww.editing ? 'justify-start' : 'justify-center'}`}>
                                <AiStatusNotice state={aiStatus} />
                                {!jww.editor && <div className="text-sm text-gray-300">
                                    左の一覧から図面を選ぶか、新しいファイルを選択・ドロップしてください。<br />
                                    <span className="text-gray-500 text-xs">
                                        JWW・PDF・画像は保管後に頁を判定します。DXFは現在選択中の階へ直接取り込みます。
                                        JWWは原本のままAI読取できます。DWGはDXFまたはPDFへ書き出してください。
                                    </span>
                                </div>}
                                {classifying && jww.editor ? <p role="status">頁の判定後に範囲を選べます。</p> : jww.editor}
                                {selectedDrawing && /\.pdf$/i.test(selectedDrawing.filename) && (
                                    <DrawingReadingPlanPanel key={selectedDrawing.id} projectId={currentProject.id} drawingId={selectedDrawing.id} />
                                )}
                                {currentProject.reading_v2_saved && <section aria-label="保存した読取結果" className="space-y-1">
                                    <button type="button" onClick={() => void connectSavedReading()}
                                        disabled={!selectedPdf || savedReadOnly || uploading || connectingSaved || pilotStarting || classifying}
                                        className="rounded border border-sky-500 px-4 py-2 text-sm text-sky-200 hover:bg-sky-900 disabled:opacity-40">
                                        {connectingSaved ? '保存した読取結果を確認中…' : '保存した読取結果を開く'}
                                    </button>
                                    <p className="text-xs text-gray-300">{savedReadOnly ? restriction || '承認済みの案件では接続できません。'
                                        : selectedPdf ? '選んだPDFと原本の指紋が一致する読取結果を照合します。' : '照合するPDFを選んでください。'}</p>
                                    {savedError && <p role="alert" className="text-sm text-red-300">{savedError}</p>}
                                </section>}
                                {currentProject.reading_v2_pilot && (
                                    <button type="button" onClick={() => void startPilot()}
                                        disabled={uploading || pilotStarting || connectingSaved || !currentFloorId
                                            || selectedDrawing?.page_count !== 1 || !/\.pdf$/i.test(selectedDrawing.filename)}
                                        className="rounded border border-sky-500 px-4 py-2 text-sm text-sky-200 hover:bg-sky-900 disabled:opacity-40">
                                        新しい読み取りを試す
                                    </button>
                                )}
                                {jww.editing ? null : jww.selection ? (
                                    <div className="flex flex-wrap justify-center gap-2">
                                        <button type="button" className="rounded bg-indigo-600 px-4 py-2 text-sm font-semibold hover:bg-indigo-500"
                                            onClick={() => chooseRegionRole('FLOOR_PLAN')}>伏図として階を選ぶ</button>
                                        <button type="button" className="rounded border border-indigo-400 px-4 py-2 text-sm font-semibold hover:bg-indigo-900"
                                            onClick={() => chooseRegionRole('SCHEDULE')}>断面リストとして確認へ</button>
                                    </div>
                                ) : selectedDrawing && selectedRoles ? (
                                    <div className="flex items-center gap-4">
                                        <button
                                            disabled={connectingSaved}
                                            onClick={() => showSavedRoles(selectedDrawing)}
                                            className="px-4 py-2 rounded bg-indigo-600 hover:bg-indigo-500 text-sm font-bold">
                                            頁の確認へ進む（判定済み）→
                                        </button>
                                        <button
                                            disabled={aiStatus.blocked || connectingSaved}
                                            onClick={startClassify}
                                            className="px-3 py-1.5 rounded border border-gray-600 text-sm text-gray-300 hover:bg-gray-800 disabled:opacity-40">
                                            頁をもう一度判定する
                                        </button>
                                    </div>
                                ) : (
                                    <button
                                        disabled={!selectedDrawing || uploading || connectingSaved || classifying || aiStatus.blocked}
                                        onClick={startClassify}
                                        className="px-4 py-2 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-sm font-bold">
                                        選択した図面の頁を判定する →
                                    </button>
                                )}
                                {!jww.editing && <div className="w-full text-left">
                                    <ScheduleReviewPanel key={currentProject.id} projectId={currentProject.id} disabled={importInProgress} />
                                </div>}
                            </div>
                        )}

                        {visibleStep === 2 && (
                            <div className="space-y-3">
                                <div className="flex items-center gap-3 text-sm">
                                    <span className="font-bold text-indigo-300">
                                        頁の種類と階を確かめて、右下の「読み取りを始める」を押してください
                                    </span>
                                    {classifying && (
                                        <span className="text-xs text-gray-400 flex items-center gap-1.5">
                                            <span className="animate-spin h-3 w-3 border-2 border-indigo-400 border-t-transparent rounded-full" />
                                            AIが頁の種類を判定中…（判定は初期値です。いつでも修正できます）
                                        </span>
                                    )}
                                </div>
                                {floorsToCreate.length > 0 && (
                                    <div className="rounded border border-amber-500/70 bg-amber-900/10 p-3 text-sm"
                                        aria-label="案件に無い階">
                                        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                                            <span className="font-bold text-amber-300 shrink-0">
                                                この図面の伏図の階が、案件にまだ {floorsToCreate.length} 件ありません
                                            </span>
                                            {floorsToCreate.map(floor => (
                                                <label key={floor.name} className="flex items-center gap-1 text-xs text-gray-200"
                                                    title={floor.note ? `高さの候補の根拠: ${floor.note}` : '図面の注記から高さをたどれませんでした。図面で確かめて入力してください'}>
                                                    <span className="font-bold">{floor.name}</span>
                                                    <span className="text-gray-500">（p{floor.pages.join(', p')}）高さ</span>
                                                    <input
                                                        aria-label={`${floor.name} の高さ（m）`}
                                                        inputMode="decimal"
                                                        value={elevationText(floor.name, floor.elevation)}
                                                        onChange={e => setElevationInputs(prev => ({ ...prev, [floor.name]: e.target.value }))}
                                                        placeholder="未入力"
                                                        className={`w-16 px-1 py-0.5 bg-gray-800 border rounded text-right
                                                            ${parseElevation(elevationText(floor.name, floor.elevation)) == null ? 'border-amber-500' : 'border-gray-600'}`}
                                                    />
                                                    <span className="text-gray-500">m</span>
                                                </label>
                                            ))}
                                            <button
                                                disabled={creatingFloors}
                                                onClick={handleCreateFloors}
                                                className="px-3 py-1 rounded bg-amber-600 hover:bg-amber-500 disabled:opacity-40 text-xs font-bold shrink-0">
                                                {creatingFloors ? '作成中…' : 'この階を作って割り当てる'}
                                            </button>
                                        </div>
                                        <div className="mt-1 text-xs text-gray-400">
                                            高さは 1 階の床を 0 とした m です。伏図の注記（例: 2FL=1FL+5,000）から読めた階は最初から入れてあります。
                                            図面と違う時は直してください。「読み取りを始める」を押すと、この階も一緒に作ります。
                                            作らずに、下の各頁で既にある階を選ぶこともできます。
                                        </div>
                                    </div>
                                )}
                                {state.pages.length > 0 && (
                                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-300" aria-label="頁の内訳">
                                        <span>
                                            伏図 <b className="text-indigo-300">{plan.plans.length}</b> 頁
                                            {planFloorNames.length > 0 && `（${planFloorNames.join('・')}）`}
                                        </span>
                                        <span>断面リスト <b className="text-amber-300">{plan.schedules.length}</b> 頁</span>
                                        <span>柱の符号の図 <b className="text-amber-300">{plan.columnKeys.length}</b> 頁</span>
                                        <span title="部材は作らず、腰壁・立上り・壁の候補と確かめが要る形を残します（数量には人が確かめてから入ります）">
                                            断面図・詳細図 <b className="text-amber-300">{plan.figures.length}</b> 頁
                                        </span>
                                        <span>対象外 <b>{plan.skips.length}</b> 頁</span>
                                        {collapsible && plan.skips.length > 0 && (
                                            <button
                                                onClick={() => setShowSkipped(value => !value)}
                                                className="px-2 py-0.5 rounded border border-gray-600 text-gray-300 hover:bg-gray-800">
                                                {showSkipped ? '対象外の頁を畳む' : '対象外の頁も表示する'}
                                            </button>
                                        )}
                                    </div>
                                )}
                                {jww.selection && <p className="text-sm text-amber-200">
                                    指定した{jww.selection.regions.length}か所だけを読み取ります。工区図の自動読取は行いません。
                                </p>}
                                <div className={jww.selection ? 'max-w-2xl' : 'grid grid-cols-3 xl:grid-cols-4 gap-3'}>
                                    {visiblePages.map(p => (
                                        <div key={p.page}
                                            className={`rounded border p-2 space-y-1.5
                                                ${!p.aiOk ? 'border-red-500' : p.role === 'SKIP' ? 'border-gray-700 opacity-60' : 'border-gray-600'}`}>
                                            {/* eslint-disable-next-line @next/next/no-img-element */}
                                            <img
                                                src={jww.image ?? drawingsApi.thumbnailUrl(currentProject.id, state.drawingId!, p.page)}
                                                alt={`${p.page}頁`}
                                                loading="lazy"
                                                className="w-full border border-gray-700 rounded bg-white"
                                            />
                                            <div className="flex items-center justify-between text-[11px] text-gray-400">
                                                <span>p{p.page}</span>
                                                {!p.aiOk ? (
                                                    // 「判定できなかった」を「その他」と同じ顔で出さない。
                                                    // 伏図が1頁落ちると階まるごと数量から消えるため必ず目に入れる
                                                    <span title={p.aiError ?? 'AIが頁の種類を判定できませんでした'}
                                                        className="text-red-400 font-bold">
                                                        ⚠ 判定できず・要選択
                                                    </span>
                                                ) : p.aiRole && (
                                                    <span title={p.aiSource === 'title_text'
                                                        ? `図名の文字から判定: ${p.aiRole}`
                                                        : `AI判定: ${p.aiRole}${p.confidence != null ? `（確信度${p.confidence.toFixed(1)}）` : ''}`}
                                                        className={(p.confidence ?? 1) < 0.7 ? 'text-amber-400' : 'text-gray-500'}>
                                                        {p.aiSource === 'title_text' ? '図名' : '🤖'}{ROLE_SHORT[p.aiRole] ?? '他'}
                                                    </span>
                                                )}
                                            </div>
                                            {p.title && (
                                                <div className="text-[11px] text-gray-300 truncate" title={p.title}>{p.title}</div>
                                            )}
                                            {p.role === 'FLOOR_PLAN' && p.floorLabels.length > 1 && (
                                                <div className="text-[11px] text-amber-300"
                                                    title="1 枚に複数の階が書かれた図面です。取り込む階を確かめてください">
                                                    図名に階が複数（{p.floorLabels.join('・')}）
                                                </div>
                                            )}
                                            <select
                                                aria-label={`p${p.page} の役割`}
                                                value={p.role}
                                                onChange={e => dispatch({
                                                    type: 'PATCH_PAGE', page: p.page,
                                                    patch: { role: e.target.value as Role },
                                                })}
                                                className="w-full px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded">
                                                <option value="FLOOR_PLAN">{ROLE_LABEL.FLOOR_PLAN}</option>
                                                <option value="SCHEDULE">{ROLE_LABEL.SCHEDULE}</option>
                                                {!jww.selection && <>
                                                    <option value="COLUMN_KEY">{ROLE_LABEL.COLUMN_KEY}</option>
                                                    <option value="SECTION">{ROLE_LABEL.SECTION}</option>
                                                    <option value="DETAIL">{ROLE_LABEL.DETAIL}</option>
                                                </>}
                                                <option value="SKIP">{ROLE_LABEL.SKIP}</option>
                                            </select>
                                            {p.role === 'FLOOR_PLAN' && (
                                                <select
                                                    aria-label={`p${p.page} の階`}
                                                    value={p.floorId ?? ''}
                                                    onChange={e => dispatch({
                                                        type: 'PATCH_PAGE', page: p.page,
                                                        patch: { floorId: e.target.value || null },
                                                    })}
                                                    className={`w-full px-1 py-1 text-xs bg-gray-800 border rounded
                                                        ${p.floorId ? 'border-gray-600' : 'border-amber-500 text-amber-300'}`}>
                                                    {!p.floorId && (
                                                        <option value="">
                                                            階: 未選択{p.floorLabel ? `（図面は ${p.floorLabel}）` : ''}
                                                        </option>
                                                    )}
                                                    {floors.map(f => (
                                                        <option key={f.id} value={f.id}>階: {f.name}</option>
                                                    ))}
                                                </select>
                                            )}
                                            {p.role === 'SCHEDULE' && (
                                                // 断面リストが何階の断面か（柱リストは階ごとに断面が違う）。
                                                // 既定は共通＝全階のフォールバック
                                                <select
                                                    value={p.scheduleFloorId ?? ''}
                                                    title="この断面リストが適用される階（共通＝階の断面が無いときのフォールバック）"
                                                    onChange={e => dispatch({
                                                        type: 'PATCH_PAGE', page: p.page,
                                                        patch: { scheduleFloorId: e.target.value || null },
                                                    })}
                                                    className="w-full px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded">
                                                    <option value="">断面の階: 共通</option>
                                                    {floors.map(f => (
                                                        <option key={f.id} value={f.id}>断面の階: {f.name}</option>
                                                    ))}
                                                </select>
                                            )}
                                        </div>
                                    ))}
                                </div>
                            </div>
                        )}

                        {visibleStep === 3 && (
                            <div className="max-w-3xl space-y-3">
                                {activeImportTask
                                    ? <ImportProgressCard />
                                    : <div className="text-sm text-gray-400">
                                        {currentProject.reading_v2_pilot ? '結果は確認事項で確かめてください。'
                                            : '取込は完了しました（結果はトーストと部材一覧をご確認ください）。'}
                                    </div>}
                                <div className="text-xs text-gray-500">
                                    このウィザードを閉じても取込は続き、進捗は画面右下に表示されます。
                                </div>
                                <div className="flex justify-end gap-2">
                                    {currentProject.reading_v2_pilot && (
                                        <button type="button" onClick={openPilotQuestions}
                                            className="rounded border border-sky-500 px-4 py-1.5 text-sm text-sky-200 hover:bg-sky-900">
                                            確認事項を開く
                                        </button>
                                    )}
                                    <button onClick={onClose}
                                        className="px-4 py-1.5 rounded border border-gray-600 text-sm text-gray-300 hover:bg-gray-800">閉じる</button>
                                </div>
                            </div>
                        )}
                    </div>

                    {/* 右カラム: 読み取りの内容と、始めるボタン（判定の後に押す所はここの 1 つ） */}
                    {visibleStep === 2 && (
                        <aside aria-label="読み取りの内容"
                            className="w-80 shrink-0 border-l border-gray-700 flex flex-col min-h-0">
                            <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3 text-sm">
                                <div className="font-bold text-indigo-300">この内容で読み取ります</div>
                                <AiStatusNotice state={aiStatus} />

                                {/* AIが判定できなかった頁は、対象外へ黙って流さず必ず名指しで見せる。
                                    伏図が1頁落ちるとその階の数量がまるごとゼロになる */}
                                {unclassified.length > 0 && (
                                    <div className="rounded border border-red-500 bg-red-900/20 p-2 text-xs">
                                        <div className="font-bold text-red-300">
                                            ⚠ AIが種類を判定できなかった頁が {unclassified.length} 件あります
                                            （p{unclassified.map(p => p.page).join(', p')}）
                                        </div>
                                        <div className="text-gray-300 mt-1">
                                            この頁が伏図だった場合、その階の数量はゼロのままになります。
                                            左で種類を選ぶか、対象外でよいか確認してください。
                                        </div>
                                        {unclassified[0].aiError && (
                                            <div className="text-gray-400 mt-1">理由: {unclassified[0].aiError}</div>
                                        )}
                                    </div>
                                )}

                                <dl className="space-y-1.5">
                                    {(plan.schedules.length > 0 || plan.columnKeys.length > 0) && (
                                        <div className="rounded border border-amber-600/50 bg-amber-900/10 p-2">
                                            <dt className="font-bold text-amber-300">先に、断面リスト・柱の符号の図</dt>
                                            {plan.schedules.map(p => (
                                                <dd key={p.page} className="text-xs">
                                                    p{p.page} → 断面の階:{' '}
                                                    {floors.find(f => f.id === p.scheduleFloorId)?.name ?? '共通'}
                                                    {p.title ? ` ${p.title}` : ''}
                                                </dd>
                                            ))}
                                            {plan.columnKeys.length > 0 && (
                                                <dd className="text-xs">
                                                    <span className="text-amber-200">柱の符号の図から柱の符号を読取: </span>
                                                    p{plan.columnKeys.map(p => p.page).join(', p')}
                                                </dd>
                                            )}
                                        </div>
                                    )}
                                    <div className="rounded border border-indigo-600/50 bg-indigo-900/10 p-2">
                                        <dt className="font-bold text-indigo-300">伏図から部材を拾う</dt>
                                        {plan.plans.length === 0
                                            ? <dd className="text-xs text-amber-300">なし（部材は入りません）</dd>
                                            : plan.plans.map(p => (
                                                <dd key={p.page} className="text-xs">
                                                    p{p.page} → {floors.find(f => f.id === p.floorId)?.name
                                                        ?? (p.floorLabel ? `${p.floorLabel}（未選択）` : '未選択')}
                                                </dd>
                                            ))}
                                        {plan.plans.length > 0 && plan.schedules.length === 0 && scheduleTotal === 0 && (
                                            <dd className="mt-1 text-xs text-gray-400">
                                                伏図の寸法を候補にします。断面リストを後から登録すると照合できます。
                                            </dd>
                                        )}
                                    </div>
                                    {plan.figures.length > 0 && (
                                        <div className="rounded border border-gray-600 p-2">
                                            <dt className="font-bold text-gray-200">伏図の後に、断面図・詳細図を図ごとに読む</dt>
                                            <dd className="text-xs">
                                                p{plan.figures.map(p => p.page).join(', p')}
                                                <span className="block text-gray-400">
                                                    部材は作りません。腰壁・立上り・壁の候補と、確かめが要る形を見落としの確認に出します
                                                </span>
                                            </dd>
                                        </div>
                                    )}
                                    {plan.skips.length > 0 && (
                                        <div className="text-xs text-gray-400">読まない頁: {plan.skips.length} 頁</div>
                                    )}
                                </dl>

                                {hasMembers && plan.plans.length > 0 && (
                                    <fieldset className="rounded border border-gray-700 p-2 space-y-1.5">
                                        <legend className="px-1 text-xs text-gray-400">今ある部材の扱い（図面・階・頁・範囲ごと）</legend>
                                        <p className="text-xs text-gray-300">別の図や手修正・確認・ロック済みの部材は保持。同じ図を再読すると、どちらの方法でも直前の状態を保存し、未確認の候補を更新します。</p>
                                        <label className="flex items-start gap-2 cursor-pointer">
                                            <input type="radio" className="mt-1" checked={state.mode === 'replace'}
                                                onChange={() => dispatch({ type: 'SET_MODE', mode: 'replace' })} />
                                            <span>置き換え <span className="block text-xs text-gray-400">
                                                初めて読む図でも直前の状態を保存</span></span>
                                        </label>
                                        <label className="flex items-start gap-2 cursor-pointer">
                                            <input type="radio" className="mt-1" checked={state.mode === 'append'}
                                                onChange={() => dispatch({ type: 'SET_MODE', mode: 'append' })} />
                                            <span>追記 <span className="block text-xs text-gray-400">新しい図は追加。再読時だけ自動保存</span></span>
                                        </label>
                                    </fieldset>
                                )}

                                {plan.plans.length > 0 && (
                                    <div className="rounded border border-gray-700 p-2 space-y-1">
                                        <label htmlFor="plan-vertical-members" className="block text-xs text-gray-400">
                                            伏図の柱・壁の階（ふつうはこのまま）
                                        </label>
                                        <select id="plan-vertical-members" aria-label="伏図の柱・壁の階"
                                            value={vertical}
                                            onChange={e => setVertical(e.target.value as VerticalChoice)}
                                            className="w-full rounded border border-gray-600 bg-gray-900 px-2 py-1 text-xs">
                                            {VERTICAL_CHOICES.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
                                        </select>
                                        <div className="text-xs text-gray-400">
                                            {verticalFromSuggestion
                                                ? `前回の取込の結果から「${verticalLabel(vertical)}」を入れてあります`
                                                    + (verticalSuggestion!.reason ? `（${verticalSuggestion!.reason}）` : '')
                                                    + '。図面を確かめて、違う時は選び直してください。'
                                                : vertical === 'below'
                                                    ? '伏図から読んだ柱・壁を、1 つ下の階の部材として登録します。'
                                                    : 'その階の伏図の柱・壁を、その階の部材として登録します。伏図が下の階の柱を描いている図面では「1 つ下の階」を選んでください。'}
                                        </div>
                                    </div>
                                )}
                            </div>

                            <div className="shrink-0 border-t border-gray-700 p-4 space-y-2">
                                {readCount > 0 && (
                                    <p className="text-xs text-gray-300" data-testid="reading-estimate">
                                        {floorTargets.length > 0 && floorsWithoutHeight.length === 0
                                            && `階を ${floorTargets.length} 件（${floorTargets.map(f => f.name).join('・')}）作ってから、`}
                                        AI が図面を読んで部材を入れ、続けて計算します。
                                        かかる時間の目安は <b className="text-white">約 {minMinutes}〜{maxMinutes} 分</b>、
                                        AI の費用の目安は {minDollars}〜{maxDollars} 米ドル。
                                        この窓を閉じても続きます。
                                    </p>
                                )}
                                <button
                                    disabled={blockedReason !== null}
                                    onClick={handleRun}
                                    className="w-full px-4 py-2.5 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-base font-bold">
                                    読み取りを始める ▶
                                </button>
                                {blockedReason && (
                                    <p className="text-xs text-amber-300" role="status">{blockedReason}</p>
                                )}
                                <div className="flex items-center justify-between">
                                    <button onClick={() => dispatch({ type: 'GO', step: 1 })}
                                        className="px-2 py-1 rounded border border-gray-600 text-xs text-gray-300 hover:bg-gray-800">← 図面を選び直す</button>
                                    {!jww.selection && <button disabled={classifying || aiStatus.blocked} onClick={startClassify}
                                        className="px-2 py-1 rounded border border-gray-600 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-40">頁をもう一度判定する</button>}
                                </div>
                            </div>
                        </aside>
                    )}
                </div>
            </div>
        </div>,
        document.body,
    );
};
