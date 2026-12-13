'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { EditableCell } from '@/components/EditableCell';
import { MemberConflictDialog } from '@/components/MemberConflictDialog';
import { notifyApiError } from '@/constants/errorMessages';
import { useCalculation } from '@/hooks/useCalculation';
import { useProjectLoading } from '@/hooks/useProjectLoading';
import { useUndoRedo } from '@/hooks/useUndoRedo';
import { calculationApi, membersApi, readingReviewApi, type BaseSlabCandidate, type ReadingReviewData } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { useAuthStore } from '@/store/useAuthStore';
import type { Member } from '@/store/useProjectStore';
import { SLAB_BOTTOM_TYPES } from '@/constants/calculation';
import { FaceClassesDialog } from '@/features/face-classes/FaceClassesDialog';
import { useFaceClasses } from '@/features/face-classes/useFaceClasses';
import { useReadiness } from '@/features/readiness/ReadinessChips';
import { BASE_SLAB_ACTION_LABEL, GROUND_SLAB_ACTION_LABEL, SLAB_ACTION_LABEL, useBaseSlabActions } from '@/features/readiness/useBaseSlabActions';
import { ReadingDrawing, type DrawingMark, type ReadingImageState } from './ReadingDrawing';
import { MissingDimensionsBand, type DimensionTarget } from './MissingDimensionsBand';
import { LocalTrialPreparation } from './LocalTrialPreparation';
import { TakeoffReview } from './TakeoffReview';
import {
    buildRows, canSettleInReview, changesFor, changesForAll, displayNumber, hasConfirmable, memberRows, type ReviewField, type ReviewFlag, type ReviewQuantities, type ReviewRow,
} from './readingReviewModel';
import { UnplacedSymbolsBand } from './UnplacedSymbolsBand';
import { CLOSED_UNPLACED_UI, shownView, unplacedLists, type UnplacedUi, type UnplacedView } from './unplacedSymbols';
import { useFloorTasks } from './useFloorTasks';
import { OverlapChecks, SourcePicker } from './ReviewChecks';
import { MemberEvidence, type ReviewDetail } from './MemberEvidence';
import { referenceImage, type ReviewTarget } from './reviewTarget';

const TYPE_LABELS: Record<string, string> = {
    FND: '基礎', FGB: '基礎梁', COL: '柱', GIR: '大梁', BEM: '小梁', SLB: '床', WAL: '壁', PIT: 'ピット', STR: '階段',
};
const COLUMN_ORDER: ReviewField[] = ['a', 'b', 'h', 'top', 'x', 'y'];
const SEVERITY_STYLE = ['bg-red-950/50', 'bg-amber-950/40', '', 'opacity-60'];
const STATUS_LABEL = ['要修正', '注意', '確認待ち', '確認済み'];
/** 検査を読み込んでいる間・読めなかった時に、確認のボタンを止める理由 */
export const CHECKS_LOADING = '検査を読み込んでいます…（読み込むまで確認できません）';
export const CHECKS_FAILED = '検査の結果を読めませんでした。画面を読み込み直してから確認してください';
const STATUS_STYLE = ['text-red-300', 'text-amber-300', 'text-sky-300', 'text-emerald-300'];

const numberCellClass = 'px-1 py-0.5 text-right tabular-nums';
// 操作のボタンを隠さないよう、この画面の通知は原図の側に出す
const TOAST_AT = { position: 'bottom-left' } as const;

function membersOfRowId(rowId: string, rows: ReviewRow[]): Member[] {
    for (const row of rows) {
        if (row.id === rowId) return row.members;
        const member = row.members.find(candidate => `m:${candidate.id}` === rowId);
        if (member) return [member];
    }
    return [];
}

type ReviewProps = { projectId: string; initialFloorId?: string | null; initialTarget?: ReviewTarget | null };

export function ReadingReview({ projectId, initialFloorId = null, initialTarget = null }: ReviewProps) {
    const user = useAuthStore(s => s.user);
    // Auth changes invalidate outstanding requests even when project/floor IDs are reused.
    const identity = JSON.stringify([projectId, user?.organization_id ?? null, user?.id ?? null, initialFloorId, initialTarget]);
    return <ReadingReviewScope key={identity} projectId={projectId} identityKey={identity}
        initialFloorId={initialTarget?.floorId ?? initialFloorId} initialTarget={initialTarget} />;
}

function ReadingReviewScope({ projectId, identityKey, initialFloorId, initialTarget }: ReviewProps & { identityKey: string }) {
    const { isProjectReady } = useProjectLoading({ projectId, scopeKey: identityKey, initialFloorId });
    useUndoRedo();
    const project = useProjectStore(s => s.currentProject);
    const floorId = useProjectStore(s => s.currentFloorId);
    const setCurrentFloor = useProjectStore(s => s.setCurrentFloor);
    const setFloorMembers = useProjectStore(s => s.setFloorMembers);
    const updateMembersBatch = useProjectStore(s => s.updateMembersBatch);
    const confirmReadings = useProjectStore(s => s.confirmReadings);
    const settleReading = useProjectStore(s => s.settleReading);
    const softDeleteMember = useProjectStore(s => s.softDeleteMember);
    const { isCalculating, calculationProgress, handleCalculate } = useCalculation({ projectId });

    const floor = isProjectReady && project?.id === projectId ? project.floors.find(candidate => candidate.id === floorId) : undefined;
    const members = useMemo(() => (floor?.members ?? []) as Member[], [floor?.members]);
    const floorLoaded = !!floor;
    // null は「原図の指定なし」。通常の階切替（選択を解除して既定の原図へ）と区別する。
    const [sourceChoice, setSourceChoice] = useState<{ floorId: string; id: string | null } | null>(null);
    const choice = sourceChoice?.floorId === floorId ? sourceChoice?.id : undefined;
    const manualOnly = choice === null && members.some(member => !member.is_deleted);
    const sourceId = choice ?? undefined;
    const [reviewResult, setReviewResult] = useState<{ scope: string; data: ReadingReviewData } | null>(null);
    const [selectedKey, setSelectedKey] = useState<string | null>(null);
    const [expanded, setExpanded] = useState<Set<string>>(new Set());
    const [wideDrawing, setWideDrawing] = useState(false);
    const [busy, setBusy] = useState(false);
    const latestRequest = useRef(0);

    // 値を変えるたびに検査をやり直す。打鍵の連続で何度も走らせない
    // Source, review and placement changes also invalidate checks, not only dimensions.
    const signature = useMemo(() => JSON.stringify(members), [members]);
    const scope = JSON.stringify([projectId, floorId, signature]);
    // 階の数量と、取込元ごとに違う原図・拾い漏れの照合を分ける。
    const reviewScope = `${scope}|${JSON.stringify(sourceId)}`;
    const result = reviewResult?.scope === reviewScope ? reviewResult.data : null;
    // 手入力でも階の検査結果と出所別の所属は利用する。既定原図やその候補は表示しない。
    const data = useMemo(() => manualOnly && result ? {
        ...result, source_id: null, drawing: null, overlay: null, page_member_ids: [],
        missing_symbols: [], dismissed_symbols: [], local_trial_available: false,
    } : result, [manualOnly, result]);
    // 部材は変えずに検査だけを読み直す合図（部材になっていない符号を対象外にした・戻した後）
    const [reviewReload, setReviewReload] = useState(0);
    const reloadReview = useCallback(() => setReviewReload(count => count + 1), []);
    const reviewKey = `${reviewReload}|${reviewScope}`;
    // 読み込みが終わった（成功でも失敗でも）合図。これが今の合図と違う間は、読み直しの途中
    const [settledReview, setSettledReview] = useState<string | null>(null);
    // 読取確認の要求が走っている間（待ち時間を含む）。最後に始めた要求が終わるまで真
    const [reviewPending, setReviewPending] = useState(false);
    // 最後に読めた結果（階ごと）。部材になっていない符号の帯は、読み直しの間もこれを出したままにする
    const [lastReview, setLastReview] = useState<{
        floorId: string; scope: string; sourceId?: string; data: ReadingReviewData;
    } | null>(null);
    const reviewedScope = useRef<string | null>(null);
    const requestedSource = useRef<string | undefined>(undefined);
    useEffect(() => {
        const request = ++latestRequest.current;
        // 部材が変わっていない読み直しは、前の結果を出したまま、待たずに読む（原図の拡大と位置を保つ）
        const sameInputs = reviewedScope.current === reviewScope;
        const switchingSource = requestedSource.current !== sourceId;
        requestedSource.current = sourceId;
        reviewedScope.current = reviewScope;
        if (!sameInputs) setReviewResult(null);
        // この階の部材が別階に移っていても、元の図面は確認できる。
        if (!floorId || !floorLoaded) {
            setReviewPending(false);
            return;
        }
        setReviewPending(true);
        const timer = setTimeout(() => {
            const response = sourceId ? readingReviewApi.get(floorId, sourceId) : readingReviewApi.get(floorId);
            response.then(result => {
                if (latestRequest.current !== request) return;
                // 別の原図に対する応答で対象外や追加を操作させない。
                const expected = result.sources?.find(item => item.id === result.source_id);
                if ((sourceId && result.source_id !== sourceId) || ((result.source_id || result.sources?.length) && !expected)
                    || (result.drawing && expected && (expected.drawing_id !== result.drawing.id || expected.page !== result.drawing.page))) {
                    throw new Error('選んだ取込元と照合結果が一致しません');
                }
                setReviewResult({ scope: reviewScope, data: result });
                setLastReview({ floorId, scope, sourceId, data: result });
                setSettledReview(reviewKey);
                setReviewPending(false);
            }).catch(error => {
                if (latestRequest.current !== request) return;
                setReviewResult(null);
                setLastReview(null);
                setSettledReview(reviewKey);
                setReviewPending(false);
                notifyApiError(error, { fallback: '検査の結果を読めませんでした' });
            });
        }, sameInputs || switchingSource ? 0 : 400);
        return () => { clearTimeout(timer); latestRequest.current += 1; };
    }, [floorId, floorLoaded, scope, reviewScope, sourceId, reviewReload, reviewKey]);
    // 読み直しの途中か。2 つの見方を合わせる:
    //   - 合図の比較: 部材の内容が変わった直後の最初の描画（まだ要求を始めていない）でも、読み直し中と分かる
    //   - 要求が走っているか: 部材の内容が、前に読み終えた時と同じ内容へ戻った時（保存を断られて表示を元へ戻した時など）は
    //     合図が一致するが、結果は消してあって読み直しの最中。合図だけで決めると、その間だけ帯が外れて、中の入力が消える
    const reviewLoading = floorLoaded && (settledReview !== reviewKey || reviewPending);

    // 部材になっていない符号の帯（2026-11-11）。開閉・選んでいる表示・原図で目立たせる位置は、原図の印を決めるのでここで持つ
    const [unplacedUi, setUnplacedUi] = useState<UnplacedUi>(CLOSED_UNPLACED_UI);
    // 読み直しの間（部材を足した直後など）も、直前の一覧を出したままにする（帯が消えて下の表が上下に動かないように）。
    // その間の操作は帯が止める。読めなかった時・階を変えた時は出さない
    const previous = reviewLoading && lastReview?.floorId === floorId ? lastReview : null;
    const unplacedData = manualOnly ? null : data ?? (previous?.sourceId === sourceId ? previous?.data : null);
    const floorReview = data ?? (previous?.scope === scope ? previous.data : null);
    const sources = floorReview?.sources;
    const source = data?.sources?.find(item => item.id === data.source_id);
    const sourceNumbers = useMemo(() => new Map(sources?.map((item, i) => [item.id, i + 1])), [sources]);
    const memberSource = useMemo(() => {
        const result = new Map<string, string>();
        for (const item of sources ?? []) for (const id of item.member_ids) result.set(id, item.id);
        return result;
    }, [sources]);
    const manualMembers = useMemo(() => sources
        ? members.filter(member => !member.is_deleted && !memberSource.has(member.id)) : [],
    [members, memberSource, sources]);
    // 原図の上の印は、今選んでいる表示の項目だけ（閉じている間は「決めるもの」）
    const drawingLabelKind = shownView(unplacedUi);
    const drawingLabels = useMemo(() => unplacedLists(data)[drawingLabelKind], [data, drawingLabelKind]);
    // 帯の処理（足す・対象外にする・戻す）が走っている階。帯は、階を変えて戻る・読取確認を読めなかった・
    // 3 つとも 0 になった、で作り直されるので、処理中の印を帯の中に持つと、前の処理が終わる前に外れて、
    // 作り直された帯から同じ符号をもう一度足せてしまう（同じ位置に部材が二重）。階ごとにここで持つ
    const unplacedTasks = useFloorTasks();
    // 帯の「区分を足す…」で開く、型枠の区分と範囲の画面。帯の中で出すと、帯が外れた時（読取確認を読めなかった・
    // 3 つとも 0 になった）に、開いている画面と保存していない編集が一緒に消える。ここで出す
    const [classesDialogOpen, setClassesDialogOpen] = useState(false);
    const openClassesDialog = useCallback(() => setClassesDialogOpen(true), []);
    // 画面を開いている間だけ、区分の一覧の共有に加わる（閉じた時に、帯の選択肢を読み直すため）
    const sharedFaceClasses = useFaceClasses(classesDialogOpen ? projectId : null);

    useEffect(() => {
        setSelectedKey(null);
        setSourceChoice(choice => choice?.floorId === floorId ? choice : null);
        setExpanded(new Set());
        setUnplacedUi(CLOSED_UNPLACED_UI);
    }, [floorId]);

    const flags = useMemo<Record<string, ReviewFlag[]>>(() => floorReview?.flags ?? {}, [floorReview]);

    // 底盤の可能性（2026-11-11）。候補は積算準備が出し、人が図面で確かめて選ぶ（自動では変えない）。
    // 積算準備を読むのは、案件が読み込めてから。指定の後はストアの合図で取り直す
    const readinessProjectId = isProjectReady && project?.id === projectId ? projectId : null;
    const { items: readinessItems } = useReadiness(readinessProjectId);
    // 「AI で試す範囲を選ぶ」は、使えるようにした環境（サーバの設定）だけに出す。使えない環境の画面に開発中の文言を出さない
    const [trialAvailable, setTrialAvailable] = useState(false);
    useEffect(() => { if (data) setTrialAvailable(data.local_trial_available === true); }, [data]);
    const baseSlabCandidates = useMemo<BaseSlabCandidate[]>(
        () => readinessItems.find(item => item.key === 'base_slab_candidates')?.members ?? [], [readinessItems]);
    const allFloorBaseSlabs = useMemo(
        () => baseSlabCandidates.filter(candidate => candidate.floor_id === floorId), [baseSlabCandidates, floorId]);
    const baseSlabById = useMemo(() => new Map(allFloorBaseSlabs.map(candidate => [candidate.id, candidate])), [allFloorBaseSlabs]);
    const { markAsBaseSlab, markAsSlab, markAsGroundSlab, busy: markingBaseSlab, approved } = useBaseSlabActions();
    /** その行で底盤か床板かを選べる部材（候補か、土間の底面を数えている警告の部材で、まだ人が選んでいないもの）。
     *  人が「計上しない」「計上する」のどちらかを選んだ部材は、積算準備の取り直しを待たずに外す */
    const baseSlabTargetsOf = useCallback((row: ReviewRow) => row.members.filter(member =>
        SLAB_BOTTOM_TYPES.has(member.type) && (member.bottom_face_policy ?? null) === null
        && !member.is_locked && !member.is_deleted
        && (baseSlabById.has(member.id) || (flags[member.id] ?? []).some(flag => flag.code === 'ON_GROUND'))),
    [baseSlabById, flags]);
    const markMembersAsBaseSlab = useCallback((targets: Member[]) => {
        if (!floorId || targets.length === 0) return;
        void markAsBaseSlab(targets.map(member => ({ floorId, memberId: member.id })));
    }, [floorId, markAsBaseSlab]);
    /** 床板と確かめた部材に「計上する」を付ける（底盤の候補・土間の警告から外す。数量は自動と同じ） */
    const markMembersAsSlab = useCallback((targets: Member[]) => {
        if (!floorId || targets.length === 0) return;
        void markAsSlab(targets.map(member => ({ floorId, memberId: member.id })));
    }, [floorId, markAsSlab]);
    /** 土間と確かめた部材に「計上しない」を付ける（底盤ではないので順序は床板のまま・2026-11-12） */
    const markMembersAsGroundSlab = useCallback((targets: Member[]) => {
        if (!floorId || targets.length === 0) return;
        void markAsGroundSlab(targets.map(member => ({ floorId, memberId: member.id })));
    }, [floorId, markAsGroundSlab]);
    const [quantityResult, setQuantityResult] = useState<{
        scope: string; values: ReviewQuantities; details: Map<string, ReviewDetail>;
    } | null>(null);
    const quantities = useMemo(() => quantityResult?.scope === scope ? quantityResult.values : {}, [quantityResult, scope]);
    const floorRows = useMemo(() => buildRows(members, flags, quantities), [members, flags, quantities]);
    const rows = useMemo(() => manualOnly ? buildRows(manualMembers, flags, quantities) : floorRows,
        [manualOnly, manualMembers, flags, quantities, floorRows]);
    // 符号の親行は全員が同じ取込元にあるときだけ操作できる。階全体で判定し、手入力に絞っても維持する。
    const mixedIds = useMemo(() => new Set(floorRows.flatMap(row => row.members.some(member =>
        memberSource.get(member.id) !== memberSource.get(row.members[0].id)) ? row.members.map(m => m.id) : [])),
    [floorRows, memberSource]);
    const pageIds = useMemo(() => new Set(data?.page_member_ids), [data]);
    const inScope = useCallback((targets: Member[]) => targets.length > 0
        && (targets.length === 1 || !mixedIds.has(targets[0].id))
        && (!sources?.length || targets.every(member => manualOnly ? !memberSource.has(member.id)
            : memberSource.get(member.id) === data?.source_id && pageIds.has(member.id))),
    [sources, manualOnly, mixedIds, memberSource, pageIds, data]);
    const bulkIds = useMemo(() => new Set(rows.flatMap(row => !manualOnly && inScope(row.members)
        && !mixedIds.has(row.members[0].id) ? row.members.map(member => member.id) : [])),
    [rows, inScope, manualOnly, mixedIds]);
    const floorBaseSlabs = data ? allFloorBaseSlabs.filter(candidate => bulkIds.has(candidate.id)) : [];
    // 「他の符号にも入れる」の通知は表より長く残る。押した時点でも同じ部材が対象か確認する。
    const currentBulkIds = useRef<Set<string> | null>(null);
    useEffect(() => {
        currentBulkIds.current = data ? bulkIds : null;
        return () => { currentBulkIds.current = null; };
    }, [data, bulkIds]);
    const [refreshing, setRefreshing] = useState(false);
    const mounted = useRef(true);
    const quantityRequest = useRef(0);
    const activeScope = useRef(scope);
    const scopeGeneration = useRef(0);
    useEffect(() => {
        mounted.current = true;
        activeScope.current = scope;
        setRefreshing(false);
        return () => { mounted.current = false; quantityRequest.current += 1; scopeGeneration.current += 1; };
    }, [scope]);
    const loadQuantities = useCallback(() => {
        const request = ++quantityRequest.current;
        setQuantityResult(null);
        if (!isProjectReady) return Promise.resolve();
        return calculationApi.get(projectId).then(result => {
            if (!mounted.current || quantityRequest.current !== request || activeScope.current !== scope) return;
            const next: ReviewQuantities = {};
            const details = (result.data?.details ?? []) as ReviewDetail[];
            for (const detail of details) {
                if (detail.calculation_status === 'calculated') {
                    next[detail.id] = { area: detail.formwork_area, volume: detail.concrete_volume };
                }
            }
            setQuantityResult({ scope, values: next, details: new Map(details.map(item => [item.id, item])) });
        }).catch(error => {
            if (mounted.current && quantityRequest.current === request && activeScope.current === scope) {
                setQuantityResult(null);
                notifyApiError(error, { fallback: '数量を読めませんでした' });
            }
        });
    }, [projectId, scope, isProjectReady]);
    useEffect(() => { void loadQuantities(); }, [loadQuantities]);
    const counts = useMemo(() => {
        const result = [0, 0, 0, 0];
        for (const row of rows) result[row.severity] += 1;
        return result;
    }, [rows]);

    const selected = useMemo(() => (selectedKey ? membersOfRowId(selectedKey, rows) : []), [selectedKey, rows]);
    const selectedIds = useMemo(() => new Set(selected.map(member => member.id)), [selected]);
    const individual = selected.length === 1 ? selected[0] : null;
    // 質問の参照図を開く対象は、選択解除・別行の選択でも変わらない。原図の登録がある部材は取込元を優先する。
    const referenceMemberId = initialTarget && initialTarget.floorId === floorId && (initialTarget.reference || initialTarget.invalidReference)
        && !memberSource.has(initialTarget.memberId) ? initialTarget.memberId : null;
    const manualTarget = manualOnly && data && referenceMemberId && individual?.id === referenceMemberId;
    const reference = manualTarget && !initialTarget.invalidReference ? initialTarget.reference : null;
    // 同じ検査結果でも、選択を切り替えてから届いた前の参照図の読込結果は使わない。
    const drawingSource = useMemo(() => ({ data, reference }), [data, reference]);
    const [drawingDisplay, setDrawingDisplay] = useState<{ source: typeof drawingSource; state: ReadingImageState } | null>(null);
    const imageState = drawingDisplay?.source === drawingSource ? drawingDisplay.state : data?.drawing || reference ? 'loading' : 'unavailable';
    const onImageStateChange = useCallback((state: ReadingImageState) => setDrawingDisplay({ source: drawingSource, state }), [drawingSource]);
    // 参照図は対象の1部材にだけ対応する。親行や一括操作で他の部材と一緒に確認しない。
    const referencePending = useCallback((targets: Member[]) => !!referenceMemberId
        && targets.some(member => member.id === referenceMemberId && !member.input_status?.is_confirmed)
        && (targets.length !== 1 || !reference || imageState !== 'loaded'), [referenceMemberId, reference, imageState]);
    // 同じ符号が複数原図にまたがる時は、個別に選ぶまで表示中の原図を保つ。
    useEffect(() => {
        if (!data?.sources?.length || !selected.length) return;
        const id = memberSource.get(selected[0].id) ?? null;
        if (id === data.source_id || selected.some(member => (memberSource.get(member.id) ?? null) !== id)) return;
        setUnplacedUi(CLOSED_UNPLACED_UI);
        setSourceChoice({ floorId, id });
    }, [data, floorId, memberSource, selected]);

    const marks = useMemo<DrawingMark[]>(() => {
        const severityOf = new Map<string, number>();
        for (const row of rows) for (const member of row.members) severityOf.set(member.id, row.severity);
        // 別の図面から取り込んだ部材は、この図面の座標に描けない
        const onPage = new Set(data?.page_member_ids ?? []);
        return members.filter(member => !member.is_deleted && onPage.has(member.id)).map(member => ({
            id: member.id, name: member.name, member, severity: severityOf.get(member.id) ?? 2,
            selected: selectedIds.has(member.id),
        }));
    }, [members, rows, selectedIds, data?.page_member_ids]);

    const updateData = useCallback((rowId: string, columnId: string, raw: unknown) => {
        const field = columnId as ReviewField;
        const signed = field === 'top' || field === 'x' || field === 'y';
        const text = String(raw ?? '').trim();
        const value = Number(text);
        if (!COLUMN_ORDER.includes(field) || text === '' || !Number.isFinite(value) || (!signed && value <= 0)) {
            toast.error(signed ? '数値で入力してください' : '寸法は正の数値で入力してください', TOAST_AT);
            return { ok: false };
        }
        const targets = membersOfRowId(rowId, rows);
        if (!data || !inScope(targets)) return { ok: false };
        void updateMembersBatch(targets.map(member => ({
            memberId: member.id, updates: changesFor(member, field, value),
        })), { label: '読取の修正' });
        // 同じ種類で同じ欄が空いている符号へ、もう 1 回の操作で入れられるようにする（柱の高さなど）
        if (field === 'h' || field === 'top') {
            const kind = targets[0]?.type;
            const owner = rowId.startsWith('g:') ? rowId : null;
            const others = rows.filter(row => bulkIds.has(row.members[0].id) && row.type === kind && row.id !== owner && row.values[field] === null
                && !row.mixed[field] && !row.confirmed && !row.members.some(member => targets.includes(member)));
            if (others.length > 0) {
                toast(`他の${TYPE_LABELS[kind] ?? ''} ${others.length} 符号にも ${value} を入れますか`, {
                    ...TOAST_AT,
                    duration: 12000,
                    action: {
                        label: '入れる',
                        onClick: () => {
                            const targets = others.flatMap(row => row.members);
                            if (!targets.every(member => currentBulkIds.current?.has(member.id))) {
                                toast.warning('確認中の部材が変わったため、他の符号には入力していません。', TOAST_AT);
                                return;
                            }
                            void updateMembersBatch(targets.map(member => ({
                                memberId: member.id, updates: changesFor(member, field, value),
                            })), { label: '読取の修正' });
                        },
                    },
                });
            }
        }
        return { ok: true };
    }, [rows, data, inScope, bulkIds, updateMembersBatch]);

    const onPasteMatrix = useCallback((anchor: { rowId: string; columnId: string }, matrix: string[][]) => {
        const flat: string[] = [];
        document.querySelectorAll<HTMLElement>('[data-review-row]').forEach(el => flat.push(el.dataset.reviewRow ?? ''));
        const startRow = flat.indexOf(anchor.rowId);
        const startColumn = COLUMN_ORDER.indexOf(anchor.columnId as ReviewField);
        if (startRow < 0 || startColumn < 0) return;
        const edits: { memberId: string; updates: Record<string, unknown> }[] = [];
        let refused = 0;
        matrix.forEach((line, rowOffset) => {
            const rowId = flat[startRow + rowOffset];
            if (!rowId) return;
            const targets = membersOfRowId(rowId, rows);
            const group = rows.find(row => row.id === rowId);
            if (!data || !inScope(targets) || targets.every(member => member.input_status?.is_confirmed)) {
                refused += line.length;
                return;
            }
            const fields: Array<[ReviewField, number]> = [];
            line.forEach((cell, columnOffset) => {
                const field = COLUMN_ORDER[startColumn + columnOffset];
                const value = Number(cell);
                if (!field || cell === '') return;
                const signed = field === 'top' || field === 'x' || field === 'y';
                // 値の違う部材をまとめた欄と、不正な値には書かない
                if (!Number.isFinite(value) || (!signed && value <= 0) || group?.mixed[field]) {
                    refused += 1;
                    return;
                }
                fields.push([field, value]);
            });
            if (fields.length === 0) return;
            for (const member of targets) edits.push({ memberId: member.id, updates: changesForAll(member, fields) });
        });
        if (refused > 0) toast.warning(`${refused} 個の値は貼り付けていません（別の取込元、確認済み、複数の値の欄、不正な値）`, TOAST_AT);
        if (edits.length > 0) void updateMembersBatch(edits, { label: '読取の貼り付け' });
    }, [rows, data, inScope, updateMembersBatch]);

    const confirmRows = useCallback(async (targets: ReviewRow[]) => {
        if (!data || reviewLoading || !targets.every(row => inScope(row.members))
            || referencePending(targets.flatMap(row => row.members))) return;
        const ids = targets.flatMap(row => row.members.filter(member => !member.input_status?.is_confirmed)
            .map(member => member.id));
        if (ids.length === 0) return;
        setBusy(true);
        try {
            const result = await confirmReadings(ids);
            if (result.confirmed > 0) toast.success(`${result.confirmed} 部材を確認しました`, TOAST_AT);
            if (result.skipped > 0) toast.warning(`${result.skipped} 部材は天端や寸法が無いので確認していません`, TOAST_AT);
            if (result.needsEvidence > 0) {
                toast.warning(`${result.needsEvidence} 部材は、原図の根拠を登録する項目があるので、ここでは確認していません。部材のプロパティ欄で根拠を登録して、そこで確認してください`, TOAST_AT);
            }
        } finally {
            setBusy(false);
        }
    }, [data, reviewLoading, inScope, confirmReadings, referencePending]);

    const settleRow = useCallback(async (member: ReviewRow['members'][number]) => {
        if (referencePending([member])) return;
        setBusy(true);
        try {
            if (await settleReading(member.id)) toast.success(`${member.name} を今の値で確かめました`, TOAST_AT);
            else toast.warning(`${member.name} はまだ確かめ終わっていません。寸法と天端が入っているか、ほかの知らせが出ていないかを見てください`, TOAST_AT);
        } finally {
            setBusy(false);
        }
    }, [settleReading, referencePending]);

    // 表の部材を選ぶ・部材になっていない符号を選ぶ。原図が寄せる先は 1 つなので、片方を選んだらもう片方の選択を外す
    const selectMemberRow = useCallback((rowId: string) => {
        setSelectedKey(rowId);
        setUnplacedUi(current => (current.focus.length === 0 ? current : { ...current, focus: [] }));
    }, []);
    // 階を移った後、その階の行で該当部材だけを選ぶ。同じ符号の寸法が揃っている行も一緒に編集しない。
    const [dimensionTarget, setDimensionTarget] = useState<DimensionTarget | null>(initialTarget);
    const chooseMember = (memberId: string) => setDimensionTarget({ floorId, memberId });
    const [compareTarget, setCompareTarget] = useState<{ floorId: string; sourceId: string | null } | null>(null);
    const chooseSource = (nextFloorId: string, nextSourceId?: string | null, compare = false) => {
        setCompareTarget(compare ? { floorId: nextFloorId, sourceId: nextSourceId } : null);
        setDimensionTarget(null);
        setSelectedKey(null);
        setUnplacedUi(CLOSED_UNPLACED_UI);
        setSourceChoice(nextSourceId !== undefined ? { floorId: nextFloorId, id: nextSourceId } : null);
        if (floorId !== nextFloorId) setCurrentFloor(nextFloorId);
    };
    const selectedRow = useRef<HTMLTableRowElement>(null);
    useEffect(() => {
        if (!dimensionTarget || dimensionTarget.floorId !== floorId) return;
        // 元の案件・階の応答が揃う前に別部材へ移らない。出所のない壁は手入力の一覧で開く。
        if (dimensionTarget.memberId === initialTarget?.memberId) {
            if (!data || !members.some(m => m.id === dimensionTarget.memberId && !m.is_deleted)) return;
            if (!manualOnly && !memberSource.has(dimensionTarget.memberId)) {
                setSourceChoice({ floorId, id: null });
                return;
            }
        }
        if (manualOnly) {
            if (!data && reviewLoading) return;
            const id = memberSource.get(dimensionTarget.memberId);
            if (id) {
                setSelectedKey(null);
                setSourceChoice({ floorId, id });
                return;
            }
        }
        const owner = rows.find(row => row.members.some(member => member.id === dimensionTarget.memberId));
        if (owner) {
            if (owner.isGroup) setExpanded(current => new Set(current).add(owner.id));
            selectMemberRow(`m:${dimensionTarget.memberId}`);
        }
        setDimensionTarget(null);
    }, [dimensionTarget, floorId, rows, selectMemberRow, manualOnly, data, reviewLoading, memberSource, initialTarget, members]);
    const targetMissing = initialTarget && dimensionTarget?.memberId === initialTarget.memberId
        && (floorId !== initialTarget.floorId || !members.some(m => m.id === initialTarget.memberId && !m.is_deleted));
    const linkedWall = reference && individual && ['HRW', 'WAL'].includes(individual.type) ? individual : null;
    const wallAxis = linkedWall?.width > 0 && linkedWall.depth > 0 && linkedWall.width !== linkedWall.depth
        ? linkedWall.width > linkedWall.depth ? '東西' : '南北' : null;
    useEffect(() => {
        if (selectedKey) selectedRow.current?.scrollIntoView?.({ block: 'nearest' });
    }, [selectedKey, data]);
    const focusUnplaced = useCallback((keys: string[]) => {
        setUnplacedUi(current => ({ ...current, focus: keys }));
        if (keys.length > 0) setSelectedKey(null);
    }, []);
    const openUnplaced = useCallback((open: boolean) => setUnplacedUi(current => ({ ...current, open, focus: [] })), []);
    const viewUnplaced = useCallback((view: UnplacedView) => setUnplacedUi(current => ({ ...current, view, focus: [] })), []);

    // 進捗の完了の知らせは、体積の書き込みより先に届くことがある。走行中の処理が無くなるまで待って読み直す
    const reloadAfterTasks = useCallback(async () => {
        const generation = scopeGeneration.current;
        quantityRequest.current += 1;
        setQuantityResult(null);
        setRefreshing(true);
        try {
            for (let attempt = 0; attempt < 300 && mounted.current && activeScope.current === scope && scopeGeneration.current === generation; attempt += 1) {
                await new Promise(resolve => setTimeout(resolve, 1000));
                if (!mounted.current || (activeScope.current !== scope || scopeGeneration.current !== generation)) return;
                const active = await calculationApi.listActiveTasks(projectId);
                if (!mounted.current || (activeScope.current !== scope || scopeGeneration.current !== generation)) return;
                if (active.total === 0) { await loadQuantities(); return; }
            }
            throw new Error('数量更新の待機が終了しませんでした');
        } catch (error) {
            if (mounted.current && activeScope.current === scope && scopeGeneration.current === generation) {
                setQuantityResult(null);
                notifyApiError(error, { fallback: '数量を読み直せませんでした' });
            }
        } finally {
            if (mounted.current && activeScope.current === scope && scopeGeneration.current === generation) setRefreshing(false);
        }
    }, [projectId, scope, loadQuantities]);

    // 積算が終わったら部材ごとの数量を読み直す
    const wasCalculating = useRef(false);
    useEffect(() => {
        const generation = scopeGeneration.current;
        if (wasCalculating.current && !isCalculating && floorId) {
            membersApi.list(floorId).then(res => {
                if (mounted.current && activeScope.current === scope && scopeGeneration.current === generation) setFloorMembers(floorId, res.data.members);
            })
                .catch(error => { if (mounted.current && activeScope.current === scope && scopeGeneration.current === generation) notifyApiError(error, { fallback: '部材を読み直せませんでした' }); });
            void reloadAfterTasks();
        }
        wasCalculating.current = isCalculating;
    }, [isCalculating, floorId, scope, setFloorMembers, loadQuantities, reloadAfterTasks]);

    // 検査（読取確認の知らせ）を読めている間だけ、確認できる（2026-11-12）。読み込みの途中・読めなかった時は、
    // 知らせの無い行が「確認待ち」に見える。そのまま押すと、要修正・注意の知らせを見ないまま確認してしまう
    const checksState: 'none' | 'loading' | 'failed' | 'shown' = !floorLoaded ? 'none'
        : reviewLoading ? 'loading' : data === null ? 'failed' : 'shown';
    const checksBlockConfirm = checksState === 'loading' || checksState === 'failed';
    const checksTitle = checksState === 'failed' ? CHECKS_FAILED : CHECKS_LOADING;
    // 押しても確認できない行（根拠の登録が要る部材だけが残る行）は、まとめての確認に数えない
    const overlapIds = useMemo(() => new Set(floorReview?.overlaps?.flatMap(group => group.member_ids)), [floorReview]);
    // 計算根拠が読めた印は同じ階・数量取得・取込元の範囲だけ。確認済み・採用の印には使わない。
    const details = quantityResult?.scope === scope ? quantityResult.details : undefined;
    const [viewed, setViewed] = useState(new Map<ReviewDetail, string>());
    const refreshingQuantities = isCalculating || refreshing;
    const stale = !!project?.calculation_stale_at;
    useEffect(() => { setViewed(new Map()); }, [details, refreshingQuantities, stale]);
    const selectedDetail = details?.get(individual?.id);
    const onReadEvidence = useCallback((shown: boolean) => {
        if (!selectedDetail || !overlapIds.has(selectedDetail.id)) return;
        const origin = shown && imageState === 'loaded' && !stale && !refreshingQuantities
            && data?.overlay && pageIds.has(selectedDetail.id) ? data.source_id : null;
        setViewed(previous => {
            if ((previous.get(selectedDetail) ?? null) === origin) return previous;
            const next = new Map(previous);
            if (origin) next.set(selectedDetail, origin);
            else next.delete(selectedDetail);
            return next;
        });
    }, [selectedDetail, overlapIds, imageState, stale, refreshingQuantities, data, pageIds]);
    useEffect(() => {
        if (imageState === 'failed' || (data && !data.drawing)) onReadEvidence(false);
    }, [imageState, data, onReadEvidence]);
    const hasOverlap = (row: ReviewRow) => row.members.some(member => overlapIds.has(member.id))
        || row.flags.some(flag => flag.code === 'POSSIBLE_DUPLICATE');
    const bulkRows = data?.check_note || data?.missing_summary?.checked === false ? [] :
        rows.filter(row => bulkIds.has(row.members[0].id) && hasConfirmable(row) && !hasOverlap(row)
            && !row.members.some(member => member.id === referenceMemberId && !member.input_status?.is_confirmed));
    const cleanRows = bulkRows.filter(row => row.severity === 2);
    const warnRows = bulkRows.filter(row => row.severity === 1);
    const totalArea = floorRows.reduce((total, row) => total + (row.area ?? 0), 0);
    const totalVolume = floorRows.reduce((total, row) => total + (row.volume ?? 0), 0);

    const renderCell = (row: ReviewRow, field: ReviewField, editable: boolean) => {
        if (row.mixed[field]) {
            return <button type="button" className="w-full text-right text-xs text-zinc-400 underline decoration-dotted"
                onClick={() => setExpanded(current => new Set(current).add(row.id))} title="部材ごとに分けて見る">複数</button>;
        }
        const format = field === 'x' || field === 'y' ? 'position' : 'dimension';
        return <EditableCell value={displayNumber(row.values[field], format)} row={{ id: row.id }} column={{ id: field }}
            updateData={updateData} onPasteMatrix={onPasteMatrix} editable={editable} type="number" placeholder="未入力" />;
    };

    const renderRow = (row: ReviewRow, child = false) => {
        const open = expanded.has(row.id);
        const reason = row.flags.filter(flag => flag.severity !== 'info');
        const notes = row.flags.filter(flag => flag.severity === 'info');
        const isSelected = selectedKey === row.id || (!row.isGroup && individual?.id === row.members[0].id);
        const mixedSources = row.isGroup && mixedIds.has(row.members[0].id);
        const allowed = inScope(row.members);
        const otherSource = sourceNumbers.get(memberSource.get(row.members[0].id));
        const canEdit = !!data && allowed && !approved;
        const needsReference = referencePending(row.members);
        const toSettle = row.members.filter(member => !member.input_status?.is_confirmed && canSettleInReview(member)).length;
        const baseSlabTargets = canEdit ? baseSlabTargetsOf(row) : [];
        const baseSlabReasons = Array.from(new Set(row.members.flatMap(member => baseSlabById.get(member.id)?.reasons ?? [])));
        const toggleGroup = (event: React.MouseEvent) => {
            event.stopPropagation();
            setExpanded(current => {
                const next = new Set(current);
                if (next.has(row.id)) next.delete(row.id); else next.add(row.id);
                return next;
            });
        };
        return <React.Fragment key={row.id}>
            <tr data-review-row={row.id} aria-selected={isSelected} ref={isSelected ? selectedRow : undefined}
                className={`scroll-mt-10 border-b border-zinc-800 align-top ${SEVERITY_STYLE[row.severity]} ${isSelected ? 'outline outline-1 outline-sky-500' : ''}`}
                onClick={() => selectMemberRow(row.id)}>
                <td className={`px-1 py-0.5 text-xs whitespace-nowrap ${STATUS_STYLE[row.severity]}`}>{STATUS_LABEL[row.severity]}</td>
                <td className="px-1 py-0.5 whitespace-nowrap text-sm">
                    {row.isGroup && <button type="button" aria-expanded={open} aria-label={`${row.name} を部材ごとに分ける`}
                        className="mr-1 w-4 text-zinc-400" onClick={toggleGroup}>{open ? '▾' : '▸'}</button>}
                    <button type="button" aria-pressed={isSelected} aria-label={`${row.name} の${row.isGroup ? '位置' : '原図と数量の根拠'}を表示`}
                        className={`underline decoration-zinc-500 decoration-dotted underline-offset-2 hover:text-sky-200 ${child ? 'pl-5 text-zinc-300' : 'font-semibold'}`}>
                        {row.name || '符号なし'}
                    </button>
                    {row.isGroup && <span className="ml-1 text-xs text-zinc-400">×{row.members.length}</span>}
                    {!child && <span className="ml-1 text-xs text-zinc-500">{TYPE_LABELS[row.type] ?? row.type}</span>}
                    {canEdit && row.shape === 'line' && !row.isGroup && !row.confirmed && <button type="button"
                        aria-label={`${row.name} の向きを変える`} title="東西と南北を入れ替えます"
                        className="ml-1 text-xs text-sky-200 hover:text-sky-300 disabled:opacity-40"
                        disabled={busy || row.members[0].is_locked || refreshingQuantities}
                        onClick={event => {
                            event.stopPropagation();
                            const member = row.members[0];
                            void updateMembersBatch([{ memberId: member.id, updates: { width: member.depth ?? 0, depth: member.width ?? 0 } }],
                                { label: '向きの修正' });
                        }}>{linkedWall && isSelected ? '⇄ 向き変更' : '⇄'}</button>}
                </td>
                {COLUMN_ORDER.map(field => <td key={field} data-ss-cell className={numberCellClass}>
                    {renderCell(row, field, canEdit && !row.confirmed)}
                </td>)}
                <td className={`${numberCellClass} text-zinc-300`}>{row.area === null ? '' : row.area.toFixed(2)}</td>
                <td className={`${numberCellClass} text-zinc-300`}>{row.volume === null ? '' : row.volume.toFixed(3)}</td>
                <td className="max-w-0 px-1 py-0.5 text-xs leading-snug">
                    {reason.length > 0 && <p className={isSelected ? 'text-amber-100' : 'truncate text-amber-100'}
                        title={reason.map(flag => flag.message).join('、')}>
                        {reason.map((flag, index) => <span key={flag.code + flag.message}
                            className={flag.severity === 'error' ? 'text-red-300' : 'text-amber-200'}>{index > 0 ? '、' : ''}{flag.message}</span>)}
                    </p>}
                    {baseSlabTargets.length > 0 && <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5" data-testid="base-slab-row-action">
                        {baseSlabReasons.length > 0 && <span className="text-amber-200">底盤の可能性：{baseSlabReasons.join('。')}</span>}
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : '図面で地面に直接打つ床板か確かめてから選んでください'}
                            aria-label={`${row.name} を${BASE_SLAB_ACTION_LABEL}`}
                            className="rounded bg-amber-800 px-2 py-0.5 text-amber-50 hover:bg-amber-700 disabled:opacity-40"
                            onClick={event => { event.stopPropagation(); markMembersAsBaseSlab(baseSlabTargets); }}>
                            {BASE_SLAB_ACTION_LABEL}
                        </button>
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : '図面で床板（地面に打たないもの）と確かめた時に選んでください'}
                            aria-label={`${row.name} を${SLAB_ACTION_LABEL}`}
                            className="rounded border border-zinc-600 px-2 py-0.5 text-zinc-100 hover:bg-zinc-700 disabled:opacity-40"
                            onClick={event => { event.stopPropagation(); markMembersAsSlab(baseSlabTargets); }}>
                            {SLAB_ACTION_LABEL}
                        </button>
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : '図面で土間（底盤ではない地面の上の床）と確かめた時に選んでください'}
                            aria-label={`${row.name} を${GROUND_SLAB_ACTION_LABEL}`}
                            className="rounded border border-zinc-600 px-2 py-0.5 text-zinc-100 hover:bg-zinc-700 disabled:opacity-40"
                            onClick={event => { event.stopPropagation(); markMembersAsGroundSlab(baseSlabTargets); }}>
                            {GROUND_SLAB_ACTION_LABEL}
                        </button>
                    </div>}
                    <p className={isSelected ? 'break-all text-zinc-300' : 'truncate text-zinc-400'} title={row.sourceText}>{row.sourceText}</p>
                    {isSelected && notes.map(flag => <p key={flag.message} className="text-zinc-400">{flag.message}</p>)}
                </td>
                <td className="px-1 py-0.5 whitespace-nowrap text-right">
                    {mixedSources && <button type="button" aria-expanded={open}
                        className="rounded border border-sky-700 px-2 py-0.5 text-xs text-sky-200"
                        onClick={toggleGroup}>{open ? '部材を閉じる' : '取込元別に確認'}</button>}
                    {!mixedSources && !allowed && data && <button type="button"
                        className="text-xs text-sky-200 underline">
                        {otherSource ? `取込元 ${otherSource} を開く` : '原図の指定なしを開く'}
                    </button>}
                    {allowed && needsReference && !manualTarget && (!row.isGroup || !open) &&
                        <button type="button" className="mr-1 rounded border border-sky-700 px-2 py-0.5 text-xs text-sky-200"
                            disabled={busy || checksBlockConfirm}
                            onClick={event => { event.stopPropagation(); chooseMember(referenceMemberId); }}>参照図を開く</button>}
                    {allowed && !row.isGroup && !row.confirmed && canSettleInReview(row.members[0]) && <button type="button"
                        disabled={busy || checksBlockConfirm || needsReference || approved || row.severity === 0}
                        aria-label={`${row.name} を今の値で確かめた`}
                        title={row.severity === 0 ? '足りない値を入れると確かめられます' : '図面と見比べて、今の値でよければ押します。採った値と食い違いの中身を根拠に残します'}
                        className="rounded bg-amber-700 px-2 py-0.5 text-xs disabled:opacity-30"
                        onClick={event => { event.stopPropagation(); void settleRow(row.members[0]); }}>今の値で確かめた</button>}
                    {allowed && row.isGroup && !open && toSettle > 0 && <button type="button"
                        aria-label={`${row.name} を開いて確かめる`} title="寸法の候補が食い違う部材を、1 つずつ確かめます"
                        className="mr-1 rounded border border-amber-600 px-2 py-0.5 text-xs text-amber-200"
                        onClick={event => { event.stopPropagation(); setExpanded(current => new Set(current).add(row.id)); }}>
                        開いて確かめる（{toSettle}）
                    </button>}
                    {allowed && row.isGroup && hasOverlap(row) && !open && <button type="button"
                        className="rounded border border-amber-700 px-2 py-0.5 text-xs text-amber-200"
                        onClick={event => { event.stopPropagation(); setExpanded(current => new Set(current).add(row.id)); }}>
                        個別に比較
                    </button>}
                    {allowed && !row.confirmed && hasConfirmable(row) && !(row.isGroup && hasOverlap(row)) && <button type="button" disabled={busy || checksBlockConfirm || needsReference || approved || row.severity === 0}
                        title={checksBlockConfirm ? checksTitle : needsReference ? '対象の部材を選び、参照図を表示して個別に確認してください' : row.severity === 0 ? '足りない値を入れると確認できます' : '図面と合っていれば確認します'}
                        className="rounded bg-emerald-800 px-2 py-0.5 text-xs disabled:opacity-30"
                        onClick={event => { event.stopPropagation(); void confirmRows([row]); }}>確認</button>}
                    {child && canEdit && <button type="button" aria-label={`${row.name} を削除`} className="ml-1 text-xs text-zinc-400 hover:text-red-300 disabled:opacity-40"
                        disabled={busy || checksBlockConfirm || row.members[0].is_locked || refreshingQuantities}
                        onClick={event => {
                            event.stopPropagation();
                            if (hasOverlap(row) && !window.confirm(`${row.name}（${otherSource ? '取込元 ' + otherSource : '原図の指定なし'}）は二重計上の候補です。残す部材と照合しましたか？\nこの1部材をゴミ箱に移すと数量が変わるため再積算が必要です。`)) return;
                            softDeleteMember(row.members[0].id);
                        }}>削除</button>}
                </td>
            </tr>
            {open && row.isGroup && memberRows(row, flags, quantities).map(detail => renderRow(detail, true))}
        </React.Fragment>;
    };

    if (!isProjectReady || !project || project.id !== projectId) return <main className="flex h-screen items-center justify-center text-zinc-400">読み込んでいます…</main>;

    return <main className="flex h-screen flex-col bg-zinc-950 text-zinc-100" aria-label="読取確認画面">
        <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-zinc-800 px-3 py-1.5">
            <Link href={`/projects/${projectId}`} className="text-sm text-sky-300 underline">← 案件へ戻る</Link>
            <h1 className="text-sm font-semibold">読取確認 <span className="font-normal text-zinc-400">{project.name}</span></h1>
            {project.floors.length > 1 && <label className="text-xs text-zinc-400">階
                <select aria-label="階" className="ml-1 rounded bg-zinc-800 px-1 py-0.5 text-zinc-100" value={floorId ?? ''}
                    onChange={event => chooseSource(event.target.value)}>
                    {project.floors.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
                </select>
            </label>}
            <TakeoffReview projectId={projectId} onSelect={chooseSource} onCompare={(id, origin) => chooseSource(id, origin, true)}
                disabled={isCalculating || busy || refreshing || unplacedTasks.busyFloors.size > 0} />
            <span className="text-xs text-zinc-400" role="status">
                {manualOnly && !reference && '原図の指定なし　'}
                <span className="text-red-300">要修正 {counts[0]}</span> ／ <span className="text-amber-300">注意 {counts[1]}</span>
                {' ／ '}<span className="text-sky-300">確認待ち {counts[2]}</span> ／ <span className="text-emerald-300">確認済み {counts[3]}</span>
            </span>
            {checksBlockConfirm && <span className={`text-xs ${checksState === 'failed' ? 'text-amber-300' : 'text-zinc-400'}`} role="status">
                {checksTitle}
                {checksState === 'failed' && <button type="button" className="ml-2 underline"
                    onClick={() => { chooseSource(floorId); reloadReview(); }}>
                    最初の取込元で読み直す
                </button>}
            </span>}
            <span className="text-xs text-zinc-400 tabular-nums">
                この階全体　<span>{isCalculating || refreshing ? '数量を更新しています…' : floorRows.length === 0 || floorRows.some(row => row.area === null || row.volume === null) ? '数量は未取得・未確定です' : `型枠 ${totalArea.toFixed(2)}㎡ ／ コンクリート ${totalVolume.toFixed(3)}m³`}</span>
            </span>
            {project.calculation_stale_at && <span className="text-xs text-amber-200">数量は変更前の保存値です。再積算してください。</span>}
            <span className="ml-auto flex items-center gap-2">
                <button type="button" disabled={busy || checksBlockConfirm || approved || cleanRows.length === 0} onClick={() => void confirmRows(cleanRows)}
                    title={checksBlockConfirm ? checksTitle : undefined}
                    className="rounded bg-emerald-700 px-3 py-1 text-sm disabled:opacity-30">問題のない {cleanRows.length} 符号を確認</button>
                <button type="button" disabled={busy || checksBlockConfirm || approved || warnRows.length === 0} onClick={() => void confirmRows(warnRows)}
                    title={checksBlockConfirm ? checksTitle : undefined}
                    className="rounded bg-amber-800 px-2 py-1 text-sm disabled:opacity-30">注意の {warnRows.length} 符号も確認</button>
                <button type="button" disabled={isCalculating} onClick={() => void handleCalculate()}
                    className="rounded bg-sky-700 px-3 py-1 text-sm disabled:opacity-50">
                    {isCalculating ? `積算中 ${calculationProgress?.percent ?? 0}%` : '積算を実行'}
                </button>
                <button type="button" onClick={() => setWideDrawing(value => !value)}
                    className="rounded bg-zinc-800 px-2 py-1 text-xs whitespace-nowrap">{wideDrawing ? '表を広く' : '図面を広く'}</button>
            </span>
        </header>
        {targetMissing && <p role="alert" className="bg-amber-950 px-3 py-2 text-sm text-amber-200">
            指定された階・部材が見つかりません。案件に戻り、登録状況を確かめてください。
        </p>}
        <MissingDimensionsBand floors={project.floors} busy={busy} onChoose={target => {
            setDimensionTarget(target);
            if (target.floorId !== floorId) setCurrentFloor(target.floorId);
        }} />
        {!manualOnly && trialAvailable && <LocalTrialPreparation projectId={projectId} floorId={floorId ?? undefined} scopeKey={JSON.stringify([identityKey, reviewScope])} data={data} imageState={imageState} />}
        <div className="flex min-h-0 flex-1">
            <section aria-label="原図" className={`${wideDrawing ? 'w-[64%]' : 'w-[40%]'} flex shrink-0 flex-col border-r border-zinc-800`}>
                {sources?.length > 0 && <SourcePicker sources={sources} sourceId={manualOnly ? null : sourceId ?? floorReview.source_id}
                    manualCount={manualMembers.length} referenceOnly={!!reference}
                    busy={unplacedTasks.busyFloors.has(floorId)} onChange={id => chooseSource(floorId, id)} />}
                {manualTarget && initialTarget.invalidReference && <p role="alert" className="bg-amber-950 px-3 py-2 text-sm text-amber-200">
                    参照する原図を特定できません。質問に戻り、図面を選び直してください。
                </p>}
                {reference && <div className="border-b border-sky-700 bg-sky-950/60 px-3 py-2 text-sm">
                    <strong className="text-sky-200">質問の参照図　{reference.page}頁</strong>
                    <p>部材に原図は未登録です。参照図には部材の位置を重ねていません。</p>
                    {!reference.digest && <p className="text-amber-200">質問時と同じ版か未確認です。</p>}
                </div>}
                <div className="min-h-0 flex-1">
                    <ReadingDrawing key={data?.source_id} onImageStateChange={onImageStateChange}
                        imageUrl={reference ? referenceImage(projectId, reference) : data?.drawing?.image_url ?? null} referenceOnly={!!reference}
                        overlay={data?.overlay ?? null} marks={marks}
                        regions={source?.regions} unavailableText={manualOnly ? '原図の指定なし。表の符号を選ぶと、数量の根拠を確認できます。' : reviewLoading ? '原図を確認しています…'
                            : checksState === 'failed' ? '原図を取得できませんでした' : source ? 'この取込元の原図は表示できません' : undefined}
                        missing={drawingLabels} missingKind={drawingLabelKind} focusedMissing={unplacedUi.focus}
                        onSelectMember={chooseMember} />
                </div>
                {individual && data && <MemberEvidence key={individual.id} projectId={projectId} member={individual}
                    onPage={manualOnly ? null : !!data.overlay && data.page_member_ids.includes(individual.id)}
                    onClose={() => setSelectedKey(null)} stale={stale} detail={selectedDetail}
                    referenceOnly={!!reference} onRead={onReadEvidence} updating={refreshingQuantities} />}
                {selected.length > 1 && data && <div className="shrink-0 bg-zinc-900 px-3 py-2 text-xs">
                    {selected[0].name}　{selected.length} 部材
                    {manualOnly ? '（原図の指定なし）' : `のうち表示中の原図に対応する部材は ${data.overlay ? marks.filter(m => m.selected).length : 0} 件です。`}
                    <button type="button" className="ml-1 text-sky-200 underline" onClick={() => chooseMember(selected[0].id)}>
                        先頭の部材から根拠を見る
                    </button>
                </div>}
            </section>
            <section aria-label="部材の表" className="flex min-w-0 flex-1 flex-col">
                {floorReview && <OverlapChecks key={floorId} review={floorReview} members={members} selectedId={individual?.id}
                    sourceFilter={compareTarget?.floorId === floorId ? compareTarget : null}
                    details={details} grids={floor?.grids} viewed={viewed} updating={refreshingQuantities} stale={stale}
                    onSelect={chooseMember} busy={unplacedTasks.busyFloors.has(floorId) || busy || reviewLoading} />}
                {/* 図面に符号があるのに部材になっていない符号。既定は閉じた 1 行で、開いても右の欄の 4 割まで（下の表を隠さない） */}
                {floorId && unplacedData && <UnplacedSymbolsBand key={JSON.stringify([floorId, unplacedData.source_id])}
                    projectId={projectId} floorId={floorId} onSelectMember={chooseMember}
                    data={unplacedData} reloading={reviewLoading} approved={approved} members={members}
                    busy={unplacedTasks.busyFloors.has(floorId)} run={work => void unplacedTasks.run(floorId, work)}
                    ui={unplacedUi} onOpen={openUnplaced} onView={viewUnplaced} onFocus={focusUnplaced} onReload={reloadReview}
                    onOpenClasses={openClassesDialog} />}
                {linkedWall ? <div className="border-b border-sky-800 bg-sky-950/40 px-3 py-2 text-sm">
                    <strong className="text-sky-200">{linkedWall.name}　長さの向きは{wallAxis ? `${wallAxis}方向` : '未特定'}</strong>
                    <p>幅は壁厚、長さは長辺、東西・南北は壁の中心位置です。表の単位はmです。</p>
                    {!approved && !linkedWall.is_locked && !linkedWall.input_status?.is_confirmed &&
                        <p>選択行の「⇄ 向き変更」で長辺を切り替えます。数値はセルを選んで入力し、照合後に「確認」を押してください。</p>}
                    {linkedWall.input_status?.is_confirmed && stale && <p>確認済みです。「積算を実行」で数量を更新してください。</p>}
                </div> : data && (manualOnly || !!sources?.length) && <p className="border-b border-zinc-800 px-2 py-1.5 text-xs text-zinc-300">
                    {manualOnly ? '表は原図を指定していない部材だけです。符号を選んで数量の根拠を確認してください。'
                        : '表はこの階全体です。選択中の取込元だけを確認・編集できます。別の取込元は符号を選ぶと開きます。'}
                    {mixedIds.size > 0 && !manualOnly && ' 複数の取込元にまたがる符号は部材ごとに確認してください。'}
                </p>}
                {floorBaseSlabs.length > 0 && <div className="max-h-28 shrink-0 overflow-auto border-b border-zinc-800 bg-amber-950/30 px-2 py-1 text-xs" role="region" aria-label="底盤の可能性がある床板">
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="font-semibold text-amber-200">
                            底盤（地面に直接打つ床板）の可能性があります：{Array.from(new Set(floorBaseSlabs.map(candidate => candidate.name))).join('・')}
                        </span>
                        <span className="text-zinc-300">今は底面の型枠を数えています。図面で確かめてから選んでください。</span>
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : undefined}
                            className="rounded bg-amber-800 px-2 py-0.5 text-amber-50 hover:bg-amber-700 disabled:opacity-40"
                            onClick={() => void markAsBaseSlab(floorBaseSlabs.map(candidate => ({ floorId: candidate.floor_id, memberId: candidate.id })))}>
                            {floorBaseSlabs.length > 1 ? `${floorBaseSlabs.length} 件とも${BASE_SLAB_ACTION_LABEL}` : BASE_SLAB_ACTION_LABEL}
                        </button>
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : undefined}
                            className="rounded border border-zinc-600 px-2 py-0.5 text-zinc-100 hover:bg-zinc-700 disabled:opacity-40"
                            onClick={() => void markAsSlab(floorBaseSlabs.map(candidate => ({ floorId: candidate.floor_id, memberId: candidate.id })))}>
                            {floorBaseSlabs.length > 1 ? `${floorBaseSlabs.length} 件とも${SLAB_ACTION_LABEL}` : SLAB_ACTION_LABEL}
                        </button>
                        <button type="button" disabled={markingBaseSlab || approved}
                            title={approved ? '承認（確定）済みの案件は変更できません' : undefined}
                            className="rounded border border-zinc-600 px-2 py-0.5 text-zinc-100 hover:bg-zinc-700 disabled:opacity-40"
                            onClick={() => void markAsGroundSlab(floorBaseSlabs.map(candidate => ({ floorId: candidate.floor_id, memberId: candidate.id })))}>
                            {floorBaseSlabs.length > 1 ? `${floorBaseSlabs.length} 件とも${GROUND_SLAB_ACTION_LABEL}` : GROUND_SLAB_ACTION_LABEL}
                        </button>
                    </p>
                    {baseSlabCandidates.length > allFloorBaseSlabs.length && <p className="pt-0.5 text-zinc-400">
                        ほかの階にも {baseSlabCandidates.length - allFloorBaseSlabs.length} 件あります（階を切り替えると出ます）
                    </p>}
                </div>}
                <div className="min-h-0 flex-1 overflow-auto">
                    <table className="w-full border-collapse text-sm">
                        <thead className="sticky top-0 z-10 bg-zinc-900 text-xs text-zinc-300">
                            <tr>
                                <th className="px-1 py-1 text-left font-medium">状態</th>
                                <th className="px-1 py-1 text-left font-medium">符号</th>
                                <th className="w-14 px-1 py-1 text-right font-medium" title="梁と壁は断面の幅、それ以外は東西の寸法">幅(m)</th>
                                <th className="w-14 px-1 py-1 text-right font-medium" title="梁と壁は長さ、それ以外は南北の寸法">長さ(m)</th>
                                <th className="w-16 px-1 py-1 text-right font-medium" title="梁はせい、床は厚さ、それ以外は高さ">高さ(m)</th>
                                <th className="w-16 px-1 py-1 text-right font-medium" title="基準レベルからの天端">天端(m)</th>
                                <th className="w-14 px-1 py-1 text-right font-medium" title="基準の柱からの東西の位置（部材の中心）">東西(m)</th>
                                <th className="w-14 px-1 py-1 text-right font-medium" title="基準の柱からの南北の位置（部材の中心）">南北(m)</th>
                                <th className="w-14 px-1 py-1 text-right font-medium">型枠(㎡)</th>
                                <th className="w-14 px-1 py-1 text-right font-medium">体積(m³)</th>
                                <th className="px-1 py-1 text-left font-medium">理由と図面の文字</th>
                                <th className="px-1 py-1" aria-label="操作" />
                            </tr>
                        </thead>
                        <tbody>{rows.map(row => renderRow(row))}</tbody>
                    </table>
                    {members.length === 0 && <p className="p-4 text-sm text-zinc-400">この階に部材がありません。
                        {sources?.length ? 'ほかの階へ移した部材は移動先の階で確認できます。' : '図面を取り込むと、ここで確認できます。'}
                    </p>}
                </div>
            </section>
        </div>
        <MemberConflictDialog />
        {/* 帯の「区分を足す…」で開く画面。帯が外れても、開いている画面と保存していない編集を残す */}
        {classesDialogOpen && <FaceClassesDialog
            // 案件が変わったら作り直す（前の案件の編集を持ち越さない）
            key={projectId}
            projectId={projectId}
            approved={approved}
            onClose={() => {
                setClassesDialogOpen(false);
                // 画面で足した・消した区分を、帯の「足す」の選択肢に出す
                sharedFaceClasses.reload();
            }}
        />}
    </main>;
}
