/**
 * プロジェクト状態管理ストア
 * Zustandを使用
 */
import { canSettleInReview, confirmationReview, needsEvidenceRegistration, pendingEvidence, settleNote, settleReview } from '@/features/reading-review/readingReviewModel';
import { create } from 'zustand';
import type { QuestionFilter } from '@/features/question-list/questionListModel';
import { membersApi, calculationApi, projectsApi, type NextAction, type QuestionRow } from '@/services/api';
import { toast } from 'sonner';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import { memberFieldLabel } from '@/constants/memberFieldLabels';
import type { MemberInputStatus, CalculationCompletion, MemberEvidenceResolution } from '@/types/inputReview';
import { isInputConfirmed } from '@/utils/memberInputStatus';
import {
    applyChanges, expectedFor, GEOMETRY_FIELDS, historyValues, memberDiff, sendableChanges,
    type MemberChanges,
} from './memberChanges';
import { createMemberSaveQueue, type SaveHint, type SaveResult, type SentPayload } from './memberSaveQueue';

export type FormworkType = 'NORMAL' | 'EXPOSED';
export type LocationType = 'FOUNDATION' | 'ABOVE_GROUND' | 'EQUIPMENT_FOUNDATION';

export interface Member {
    id: string;
    type: string;
    name: string;
    width?: number;
    height?: number;
    depth?: number;
    pos_x: number;
    pos_y: number;
    pos_z: number;
    formwork_area?: number;
    formwork_area_sfcgal?: number; // Strict 3D Calculation Result
    effective_area?: number; // formwork - opening deductions
    isDirty?: boolean; // True if geometry changed since last calculation
    confidence?: number;        // 旧フィールド（互換用）
    confidence_score?: number;  // backend API のフィールド名（S1-1 で整合性確保）
    is_confirmed?: boolean;
    input_status?: MemberInputStatus;
    is_locked?: boolean; // Verified Lock
    is_deleted?: boolean; // Soft Delete
    integrity_status?: string; // 'VALID' | 'WARNING' | 'INVALID' | 'IGNORED'
    integrity_message?: string | null;
    geometry?: string; // WKT Geometry for 3D/Fallback
    // Phase 3: Anchor System
    is_anchor?: boolean;
    relative_x?: number;
    relative_y?: number;
    pickup_order?: number; // 拾い順（スプレッドシート # 列で使用）
    // Parametric Positioning (Grid + Offset)
    grid_id_x?: string | null;
    grid_id_y?: string | null;
    offset_x?: number;
    offset_y?: number;
    offset_z?: number;
    rebar_size?: string; // e.g. "D10", "D25"
    // Phase 9: Human-in-the-Loop
    needs_review?: boolean; // 人間によるレビューが必要
    review_reason?: string; // レビューが必要な理由
    properties?: Record<string, unknown>; // Flexible container for specialized attributes (Stairs, etc.)
    // 型枠区分（檀社長社内フォーマット用・S1-G）
    formwork_type?: FormworkType;       // 普通(NORMAL) / 打放(EXPOSED)
    location_type?: LocationType;       // 基礎(FOUNDATION) / 地上(ABOVE_GROUND) / 設備基礎(EQUIPMENT_FOUNDATION)
    // 底面型枠の指定。'exclude'=底面を計上しない（土間など地面に打つ床）／'include'=計上する（基礎梁）／
    // 'base'=底盤（床板だけ。底面を計上せず、区分の順序で基礎として先に計る・2026-11-12）／
    // null・未設定=自動（基礎梁は計上しない、それ以外は計上する）
    bottom_face_policy?: BottomFacePolicy | null;
    // 面ごとの型枠の区分（2026-11-11）。案件の区分の一覧のコード。null・未設定＝指定なし
    // （側面は仕上げ・決まり・既定の順、底面は決まり・側面と同じの順で決まる）。
    // 面積は変えない。内訳のどの行へ入れるかだけを決めるので、要再計算にも入力確認の取り消しにもならない
    side_class?: string | null;
    bottom_class?: string | null;
    // 図面出所（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
    // 手入力・DXF取込の部材は未設定＝図面まで辿れない
    source_drawing_id?: string | null;
    source_page?: number | null;
    /** 図面ページに対する [x_min, y_min, x_max, y_max]（0.0-1.0 正規化） */
    source_bbox?: number[] | null;
    /** 取込時点のAI読取値（width/depth/height は m・confidence・schedule_symbol） */
    ai_extracted?: Record<string, unknown> | null;
}

export interface Opening {
    id: string;
    member_id: string;
    type: string;
    name?: string;
    // S9: 円形開口（マンホール等）。shape='circle' のとき diameter が実寸で
    // width=height=diameter（描画互換）・area=π/4·d²（控除面積の SSoT）
    shape?: 'rect' | 'circle' | null;
    diameter?: number | null;
    width: number;
    height: number;
    offset_x: number;
    offset_z: number;
    area?: number;
    is_deducted?: boolean;
    placement_warning?: string | null;
    edge_area?: number;
    geometry_2d?: string;
}

export interface Grid {
    id: string;
    axis_type: string;
    label: string;
    coordinate: number;
}

export interface Floor {
    id: string;
    name: string;
    elevation: number;
    // 階高（m）＝支保工が受け持つ高さ。未入力は null（2026-08-03 段階3-2）。
    // 内訳書の階高区分の単価を引くのに使う。null のままだと「階高未設定」として
    // 警告され、階高区分の単価は当たらない（推測で埋めない）
    story_height?: number | null;
    members: Member[];
    grids: Grid[];
}

export interface CalculationResultDiff {
    formwork_area: number;
    concrete_volume?: number;
    description: string;
}

export interface CalculationResult {
    completion?: CalculationCompletion;
    project_id: string;
    total_formwork_area: number;
    total_concrete_volume: number;
    by_floor: Record<string, { formwork: number; concrete: number }>;
    by_type: Record<string, { formwork: number; concrete: number }>;
    details: Record<string, unknown>[];
    diff?: {
        formwork_area: number;
        description: string;
    };
    mode?: string;
    standard?: CalculationResult;
    net?: CalculationResult;
    difference?: CalculationResultDiff;
}

export interface Project {
    id: string;
    name: string;
    description?: string;
    floors: Floor[];
    settings?: Record<string, unknown>;
    reading_v2_pilot?: boolean;
    reading_v2_saved?: boolean;
    // 要再計算（2026-08-03 段階4-6）。null/未定義なら保存値と入力が一致している。
    // 判定はサーバが持つ（画面で合計を比べて判断しない＝物差しを2本にしない）
    calculation_stale_at?: string | null;
    calculation_stale_reason?: string | null;
    // 拾いの基準（2026-08-10 P0）。design=設計図（構造寸法）＝組向け／shop=施工図＝職人向け
    quantity_basis?: 'design' | 'shop';
    related_project_id?: string | null;
}

// 読取確認との往復にだけ使う。永続化せず、案件変更時に開閉状態とともに破棄する。
export interface QuestionVisit {
    row: QuestionRow;
    filter: QuestionFilter;
    inWorkspace?: boolean;
    reviewKey?: string;
}

export interface WatchReview {
    key: string;
    drawingId?: string;
    page?: number;
    source?: string | null;
    memberId?: string;
    filter: 'all' | 'unresolved' | 'unknown';
}

interface ProjectState {
    // State
    currentProject: Project | null;
    currentFloorId: string | null;
    selectedMemberIds: string[];
    viewMode: '2d' | '3d';
    // 表（部材一覧・内訳書）を画面の主役にするか（2026-08-12 UX検査）。
    // 既定は false＝従来どおり図面と表を上下で同時に見る。
    // true では図面を隠して表を全面に出す。実案件は 49〜785 部材あり、
    // 画面下部の帯（28〜35%）で3〜4行ずつ見る形は検算の作業に耐えない
    isTableFocused: boolean;
    isMeasurementMode: boolean; // 計測モードフラグ
    drawMode: string | null; // 作図モード（部材型 or null・2026-07-29 フェーズ2-5）
    isLoading: boolean;
    error: string | null;

    // Actions
    setProject: (project: Project | null) => void;
    setCurrentFloor: (floorId: string | null) => void;
    selectMember: (memberId: string) => void;
    setSelection: (memberIds: string[]) => void;
    deselectMember: (memberId: string) => void;
    clearSelection: () => void;
    toggleViewMode: () => void;
    setViewMode: (mode: '2d' | '3d') => void;
    setTableFocused: (focused: boolean) => void;
    setMeasurementMode: (enabled: boolean) => void;
    setDrawMode: (type: string | null) => void;
    setLoading: (loading: boolean) => void;
    setError: (error: string | null) => void;

    // Calculation Mode
    calculationMode: 'standard' | 'net' | 'diff';
    calculationResult: CalculationResult | null;
    setCalculationMode: (mode: 'standard' | 'net' | 'diff') => void;
    fetchCalculation: (projectId?: string) => Promise<void>;
    /** 図面照合保存後の数量表示と進行中の古い読取だけを失効する。永続値は変えない。 */
    invalidateCalculation: (projectId: string) => boolean;
    /** 再取得できたかを返す。更新API成功後の表示同期失敗を成功扱いしないために使う。 */
    fetchProject: (
        projectId: string,
        options?: { onlyIfCurrent?: boolean },
    ) => Promise<boolean>;

    // AI Preview State
    isAiPreviewMode: boolean;
    aiBackgroundImage: string | null;
    aiAnalysisResult: unknown[] | null;
    setAiPreviewMode: (enabled: boolean, image?: string, result?: unknown[]) => void;
    setFloorMembers: (floorId: string, members: Member[]) => void;

    // Safety Actions
    toggleLock: (memberId: string) => void;
    /** 保存できれば true。理由の通知と画面の巻き戻しはストアが行う */
    updateMember: (memberId: string, updates: Partial<Member>) => Promise<boolean>;
    /** 複数部材を 1 回の要求で保存する。全部か無か。取り消しは 1 段 */
    updateMembersBatch: (items: MemberBatchEdit[], options?: { label?: string }) => Promise<MemberBatchResult>;
    confirmMemberInput: (memberId: string, updates?: Partial<Member>) => Promise<boolean>;
    /**
     * 入力確認フォームの保存。フォームが見せていた値と入力の指紋で照合する。
     * フォームが見ていない他の人の値を、確認なしで上書きしたり確認済みにしたりしない。
     * 保存できた時だけサーバーの部材を返す。
     */
    submitMemberReview: (memberId: string, updates: Partial<Member>, options: { confirm: boolean; seen?: MemberReviewSeen }) => Promise<Member | null>;
    resolveMemberEvidence: (memberId: string, resolutions: MemberEvidenceResolution[], expectedFingerprint: string) => Promise<Member | null>;
    /** 案件の「要再計算」状態だけを取り直す（部材は差し替えない） */
    refreshProjectStatus: () => Promise<void>;
    /** 全件保存できれば true（対象なし・ロックの除外は失敗に数えない）。理由はストアが通知する */
    updateMembersBy: (filter: Partial<Member>, updates: Partial<Member>) => Promise<boolean>;
    softDeleteMember: (memberId: string) => void;
    restoreMember: (memberId: string) => void;

    // Visibility Control
    hiddenTypes: string[];
    toggleMemberTypeVisibility: (type: string) => void;
    showAllMemberTypes: () => void;

    // Global View
    showAllFloors: boolean;
    toggleShowAllFloors: () => void;

    // S1-1: AI Vision 確信度レビュー（SpreadsheetPanel と AIVisionImportPanel 間で共有）
    isAiReviewMode: boolean;
    confidenceThreshold: number;
    setAiReviewMode: (enabled: boolean) => void;
    setConfidenceThreshold: (threshold: number) => void;
    bulkConfirmMembers: (memberIds: string[]) => Promise<{ confirmed: number; failed: number; skipped: number }>;
    /** 読取確認の画面から、AI の原文を根拠にまとめて確認する。全部か無か */
    confirmReadings: (memberIds: string[]) => Promise<{ confirmed: number; skipped: number; needsEvidence: number }>;
    /** 寸法の候補が食い違う部材を 1 つ、今の値で確かめる（採用の記録 → 項目ごとの根拠の登録 → 確認）。確認まで済めば true */
    settleReading: (memberId: string) => Promise<boolean>;

    // 保存の状態
    /** 未送信または応答待ちの部材の保存がある */
    hasPendingSaves: boolean;
    /** 直前の保存の失敗の理由。次の保存が成功するまで残す */
    lastSaveError: string | null;
    /** 他の人の変更と重なって止まった保存。利用者が選ぶまで残す */
    memberConflicts: MemberConflictGroup[];
    resolveMemberConflict: (groupId: number, choice: MemberConflictChoice) => Promise<void>;

    // 取り消し（1 操作 1 段。保存が成功した時だけ積む。再読込で消える）
    historyPast: MemberHistoryEntry[];
    historyFuture: MemberHistoryEntry[];
    historyBusy: boolean;
    undoMemberEdit: () => Promise<void>;
    redoMemberEdit: () => Promise<void>;
    /** 物理削除した部材を履歴から外す */
    dropMemberHistory: (memberIds: string[]) => void;

    // WS-C（2026-07-30）: 実行中のAI取込タスク。パネルを閉じても・リロードしても
    // importTaskWatcher が追跡を続けるため、UI state でなく store に置く（undo対象外）
    activeImportTask: ActiveImportTask | null;
    setActiveImportTask: (task: ActiveImportTask | null) => void;

    // 積算の設定の画面（2026-11-11）。ヘッダーの「その他」・積算準備・次の一手のどこからでも開く
    calculationSettingsOpen: boolean;
    setCalculationSettingsOpen: (open: boolean) => void;
    // 見落としの疑いの画面（2026-11-12・計画の追記 9）。積算準備・次の一手から開く
    watchOpen: boolean;
    /** 質問から開いた時と読取確認から戻った時の照合先。閉じた時・案件を切り替えた時に消す。 */
    watchTargetKey: string | null;
    watchReview: WatchReview | null;
    rememberWatchReview: (projectId: string, review: WatchReview) => void;
    setWatchOpen: (open: boolean, targetKey?: string | null) => void;
    // 壁の質問の画面（C4・2026-11-21）。ヘッダーの「その他」と見落としの疑い（壁の答えの項目）から開く
    wallQuestionsOpen: boolean;
    setWallQuestionsOpen: (open: boolean) => void;
    // 質問の一覧（C4・2026-11-22）。ヘッダーの「その他」から開き、行から今ある画面へ移る
    questionListOpen: boolean;
    questionVisit: QuestionVisit | null;
    questionListStartsWithPilot: boolean;
    setQuestionListOpen: (open: boolean, visit?: QuestionVisit | null, startsWithPilot?: boolean) => void;
    // 工区（施工の範囲）の画面（板 T-K0・2026-11-29）。質問の一覧の最初の問いとヘッダーの「その他」から開く
    workZoneOpen: boolean;
    setWorkZoneOpen: (open: boolean) => void;
    // 図面一括取込の画面（2026-11-24）。サイドバー・次の一手・部材 0 件の案内から開く。drawingId はその図面の続きから
    importWizardOpen: boolean;
    importWizardDrawingId: string | null;
    openImportWizard: (drawingId?: string | null) => void;
    closeImportWizard: () => void;
    /** 次の一手（サイドバーの案内が取った結果）。部材 0 件の案内が同じ物を使う（積算準備を取り直さない） */
    nextStep: NextStep | null;
    setNextStep: (step: NextStep | null) => void;
    /** 積算準備を取り直す合図。値の変化だけに意味がある（チップと次の一手の両方が取り直す） */
    readinessRevision: number;
    /** 案内から内訳書の表を開く合図（増えるたびに開く） */
    breakdownRequest: number;
    openBreakdown: () => void;
    bumpReadiness: () => void;
    /** サーバーが部材を変えた後（見張りの「直す」など）に、その階の部材と案件の状態を読み直す */
    reloadFloorMembers: (floorIds: string[]) => Promise<void>;
    /**
     * 底面型枠の扱いを、階ごとに 1 回の一括変更で書く（底盤の提案の 1 クリック）。
     * 書けた階の部材を読み直し、要再計算の印と積算準備を取り直す。失敗の理由はストアが通知する
     */
    applyBottomFacePolicy: (
        targets: BottomFacePolicyTarget[], policy: BottomFacePolicy | null,
    ) => Promise<BottomFacePolicyResult>;
}

export interface NextStep {
    projectId: string;
    action: NextAction;
    /** 積算準備が「部材がありません」と答えた（読み込み中の空の一覧と取り違えない） */
    noMembers: boolean;
}

export type BottomFacePolicy = 'exclude' | 'include' | 'base';

export interface BottomFacePolicyTarget {
    floorId: string;
    memberId: string;
}

export interface BottomFacePolicyResult {
    /** サーバーが書き換えた部材の数 */
    updated: number;
    /** ロック中などでサーバーが飛ばした部材の数 */
    skipped: number;
    /** 要求が失敗した階の部材の数（書いていない） */
    failed: number;
}

export interface MemberBatchEdit {
    memberId: string;
    updates: Partial<Member> | Record<string, unknown>;
}

export interface MemberBatchResult {
    ok: boolean;
    /** 実際に変わる部材の数（今の値と同じ部材は数えない） */
    updated: number;
    /** ロック中・削除済みなどで対象から外した数 */
    skipped: number;
    /** 他の人の変更と重なり、確認画面で選ぶのを待っている */
    conflict?: boolean;
}

export interface MemberConflictRow {
    memberId: string;
    memberName: string;
    field: string;
    propertyKey: string | null;
    expected: unknown;
    current: unknown;
    requested: unknown;
    /** サーバーの判定で今の値が未入力（保存値 0 を「0」と見せない） */
    currentMissing?: boolean;
}

export interface MemberConflictItem {
    memberId: string;
    memberName: string;
    changes: MemberChanges;
}

export interface MemberConflictGroup {
    id: number;
    label: string;
    /** 止まった要求の全部（1 行でも重なると全部止まるので、選んだ後に全部を送り直す） */
    items: MemberConflictItem[];
    conflicts: MemberConflictRow[];
    /** 入力確認は上書きで進めない（他の人の変更を見て確認し直す） */
    allowOverwrite: boolean;
}

export type MemberConflictChoice = 'overwrite' | 'keep-others' | 'discard';

export interface MemberHistoryItem {
    memberId: string;
    memberName: string;
    before: MemberChanges;
    after: MemberChanges;
}

export interface MemberHistoryEntry {
    seq: number;
    projectId: string;
    floorId: string;
    items: MemberHistoryItem[];
}

export interface ActiveImportTask {
    readingV2Pilot?: boolean;
    taskId: string;
    projectId: string;
    floorId: string | null;
    startedAt: number;              // epoch ms（経過時間表示用）
    status: string;                 // PENDING | RUNNING | COMPLETED | FAILED
    statusUnavailable?: boolean;    // 監視の通信断。サーバ側の処理失敗とは区別する
    lastResult: {
        progress?: number;
        phase?: string;
        message?: string;
        status?: string;            // success | warning | rejected | failed | cancelled
        warnings?: Array<{ code: string; message: string; page?: number }>;
        errors?: Array<{ code: string; message: string }>;
        // 伏図の柱・壁の階の候補（一括取込・2026-11-11）。候補が無い時は null。部材は動かしていない
        plan_vertical_members?: { value?: string; reason?: string } | null;
        // WS-E（一括取込）で使用
        current_page?: number;
        total_pages?: number;
        pages?: Array<{ page: number; role: string; status: string;
                        members_created?: number; saved?: number;
                        /** 費用の上限で止めた頁 */
                        stop_reason?: string }>;
        // 429待機・モデル切替の実況（2026-08-06 S5・TaskProgressReporter.note）
        ai_note?: string;
    } | null;
    stalledSince: number | null;    // 5分間更新なしの検知時刻（null=正常）
}


const HISTORY_LIMIT = 50;
const BATCH_LIMIT = 1000;
const GEOMETRY_REFRESH_MS = 2500;

// サーバーが受ける 1 回の一括の上限を超えると全部か無かにできない
const BATCH_TOO_LARGE = `一度に保存できるのは ${BATCH_LIMIT} 件までです。対象を分けてください。`;

/** ロックや要確認の印だけの変更は、案件の要再計算の状態を読み直さない */
const NON_QUANTITY_FIELDS = new Set(['is_locked', 'needs_review', 'review_reason']);

interface ConflictDetails {
    conflicts: Array<{
        member_id: string; member_name?: string; field: string; property_key?: string | null;
        expected?: unknown; current?: unknown; requested?: unknown;
    }>;
    members: Member[];
}

/** 入力確認フォームが見せていた値。保存の「見ていた値」と入力確認の前提に使う */
export interface MemberReviewSeen {
    values?: Record<string, unknown>;
    properties?: Record<string, unknown>;
    inputFingerprint?: string | null;
}

/** 読取確認の行が見せている採用の記録と入力の指紋 */
function reviewSeenOf(member: Member): MemberReviewSeen {
    return { properties: { input_review: member.properties?.input_review ?? null },
        inputFingerprint: member.input_status?.input_fingerprint ?? null };
}

/** フォームが見せていた値があれば、基準の代わりにそれを見ていた値として送る */
function reviewExpected(baseline: Member, changes: MemberChanges, seen?: MemberReviewSeen): MemberChanges {
    const expected = expectedFor(baseline, changes);
    if (!seen) return expected;
    for (const field of Object.keys(expected)) {
        if (field === 'properties') {
            const props = expected.properties as Record<string, unknown>;
            for (const key of Object.keys(props)) {
                if (seen.properties && key in seen.properties) props[key] = seen.properties[key] ?? null;
            }
        } else if (seen.values && field in seen.values) {
            expected[field] = seen.values[field] ?? null;
        }
    }
    return expected;
}

function memberConflictOf(error: unknown): ConflictDetails | null {
    const response = (error as { response?: { status?: number; data?: { error?: { code?: string; details?: Partial<ConflictDetails> } } } } | null)?.response;
    const body = response?.data?.error;
    if (response?.status !== 409 || body?.code !== 'MEMBER_CHANGE_CONFLICT') return null;
    return { conflicts: body.details?.conflicts ?? [], members: body.details?.members ?? [] };
}

function historyMessage(entry: MemberHistoryEntry, done: string): string {
    if (entry.items.length > 1) return `${entry.items.length} 件を${done}`;
    const [item] = entry.items;
    const fields = Object.keys(item.before);
    if (fields.length === 1) {
        const propertyKeys = fields[0] === 'properties' ? Object.keys(item.before.properties as object) : [];
        if (fields[0] !== 'properties' || propertyKeys.length === 1) {
            return `${item.memberName} の${memberFieldLabel(fields[0], propertyKeys[0])}を${done}`;
        }
    }
    return `${item.memberName} を${done}`;
}

/** 階の中の部材をまとめて書き換える。変わらない階と部材は同じ参照のまま返す（785 部材で再描画を増やさない） */
function replaceMembers(project: Project, updaters: Map<string, (member: Member) => Member>): Project {
    let changed = false;
    const floors = project.floors.map(floor => {
        if (!floor.members?.some(m => updaters.has(m.id))) return floor;
        changed = true;
        return { ...floor, members: floor.members.map(m => updaters.get(m.id)?.(m) ?? m) };
    });
    return changed ? { ...project, floors } : project;
}

export const useProjectStore = create<ProjectState>()((set, get) => {
    // 取得の応答が、取得を始めた後に確定した保存を古い値で戻さないように、確定の順番を控える
    const savedEpochs = new Map<string, number>();
    let saveEpoch = 0;
    let calculationReadGeneration = 0;
    let historySeq = 0;
    let conflictSeq = 0;
    let statusInFlight = false;
    let statusAgain = false;
    const geometryTimers = new Map<string, ReturnType<typeof setTimeout>>();
    const evidenceInFlight = new Set<string>();

    const locate = (memberId: string): { member: Member; floorId: string } | null => {
        for (const floor of get().currentProject?.floors ?? []) {
            const member = floor.members?.find(m => m.id === memberId);
            if (member) return { member, floorId: floor.id };
        }
        return null;
    };

    const patchDisplay = (updaters: Map<string, (member: Member) => Member>) => {
        if (updaters.size === 0) return;
        set(s => {
            if (!s.currentProject) return s;
            const next = replaceMembers(s.currentProject, updaters);
            return next === s.currentProject ? s : { currentProject: next };
        });
    };

    const showOptimistic = (items: Array<{ memberId: string; changes: MemberChanges }>) => {
        patchDisplay(new Map(items.map(({ memberId, changes }) => [memberId, (m: Member) => {
            const shapeChanged = Object.keys(changes).some(key => GEOMETRY_FIELDS.has(key));
            return { ...applyChanges(m, changes), isDirty: shapeChanged ? true : m.isDirty };
        }])));
    };

    /** サーバーの確定値を反映する。未送信の変更は上に重ねるので、入力中の値は消えない */
    const applyServerMembers = (members: Member[]) => {
        saveEpoch += 1;
        const updaters = new Map<string, (member: Member) => Member>();
        for (const server of members) {
            if (!server?.id) continue;
            savedEpochs.set(server.id, saveEpoch);
            updaters.set(server.id, (m: Member) => queue.overlay(server.id, { ...m, ...server }));
        }
        patchDisplay(updaters);
    };

    /** 拒否された値を表示に残さない。続きの編集が残っていれば、その分は重ねたまま */
    const revertToBaseline = (memberIds: string[]) => {
        patchDisplay(new Map(memberIds.map(id => [id, (m: Member) => {
            const baseline = queue.baselineOf(id);
            return baseline ? queue.overlay(id, { ...m, ...baseline }) : m;
        }])));
    };

    const scheduleGeometryRefresh = (memberId: string) => {
        const running = geometryTimers.get(memberId);
        if (running) clearTimeout(running);
        geometryTimers.set(memberId, setTimeout(async () => {
            geometryTimers.delete(memberId);
            // 入力の続きがある間は読まない。応答で打ち始めた値を戻さないため
            if (queue.isPending(memberId)) {
                scheduleGeometryRefresh(memberId);
                return;
            }
            const startedAt = saveEpoch;
            try {
                const fresh = (await membersApi.get(memberId))?.data as Member | undefined;
                if (!fresh?.id || (savedEpochs.get(memberId) ?? 0) > startedAt) return;
                patchDisplay(new Map([[memberId, (m: Member) => queue.overlay(memberId, { ...m, ...fresh, isDirty: false })]]));
            } catch {
                // 再取得の失敗は致命的でない（次の積算か再読込で揃う）
            }
        }, GEOMETRY_REFRESH_MS));
    };

    const afterSaved = (changesList: MemberChanges[]) => {
        if (get().lastSaveError) set({ lastSaveError: null });
        // 要再計算の印はサーバーが立てる。面積の「変更前の値」の表示はこれを読む
        if (changesList.some(changes => Object.keys(changes).some(key => !NON_QUANTITY_FIELDS.has(key)))) {
            void get().refreshProjectStatus();
        }
    };

    /**
     * 保存の失敗の共通処理。項目の競合は確認画面へ（通知だけで済ませない）。
     * それ以外は理由を通知して、画面をサーバーの正へ戻す。
     */
    const handleSaveFailure = async (
        items: MemberConflictItem[],
        error: unknown,
        options: { label: string; allowOverwrite?: boolean; fallback?: string; refetch?: boolean },
    ): Promise<{ conflict: boolean }> => {
        const conflict = memberConflictOf(error);
        if (conflict) {
            const currentById = new Map(conflict.members.map(m => [m.id, m]));
            patchDisplay(new Map(items.map(({ memberId }) => [memberId, (m: Member) => {
                const baseline = queue.baselineOf(memberId) ?? m;
                const current = currentById.get(memberId);
                // 続きの編集が残っている時は基準を進めない（memberSaveQueue の説明を参照）
                if (!current || queue.hasQueuedWork(memberId)) return queue.overlay(memberId, { ...m, ...baseline });
                return { ...m, ...baseline, ...current };
            }])));
            const rows: MemberConflictRow[] = conflict.conflicts.map(row => {
                const current = currentById.get(row.member_id);
                const field = row.field;
                return {
                    memberId: row.member_id,
                    memberName: row.member_name ?? current?.name ?? '',
                    field,
                    propertyKey: row.property_key ?? null,
                    expected: row.expected ?? null,
                    current: row.current ?? null,
                    requested: row.requested ?? null,
                    currentMissing: !!current?.input_status?.missing_fields?.includes(field),
                };
            });
            conflictSeq += 1;
            set(s => ({
                memberConflicts: [...s.memberConflicts, {
                    id: conflictSeq,
                    label: options.label,
                    items,
                    conflicts: rows,
                    allowOverwrite: options.allowOverwrite !== false,
                }],
            }));
            return { conflict: true };
        }
        notifyApiError(error, { fallback: options.fallback });
        set({ lastSaveError: formatApiError(error, options.fallback) });
        const ids = items.map(item => item.memberId);
        revertToBaseline(ids);
        const projectId = get().currentProject?.id;
        // 拒否の理由（承認済み・ロック）が部材以外にも及ぶので案件ごと取り直す
        if (projectId && options.refetch !== false) await get().fetchProject(projectId, { onlyIfCurrent: true });
        return { conflict: false };
    };

    const queue = createMemberSaveQueue<Member>({
        send: async (memberId, payload) => {
            const res = await membersApi.patch(memberId, {
                changes: sendableChanges(payload.changes),
                expected: payload.expected,
            });
            return res.data as Member;
        },
        settle: async (memberId, result, hint) => {
            if (result.ok && result.member) {
                applyServerMembers([result.member]);
                afterSaved([result.sent.changes]);
                if (Object.keys(result.sent.changes).some(key => GEOMETRY_FIELDS.has(key))) {
                    scheduleGeometryRefresh(memberId);
                }
                return;
            }
            const memberName = locate(memberId)?.member.name ?? '';
            await handleSaveFailure(
                [{ memberId, memberName, changes: result.sent.changes }],
                result.error,
                { label: hint?.label ?? '編集', fallback: hint?.fallback },
            );
        },
        onPendingChange: pending => set({ hasPendingSaves: pending }),
    });

    /** 入力確認フォームと入力確認の保存。順番を待って 1 要求で送り、失敗は共通の処理へ */
    const saveReviewedInput = async (
        memberId: string,
        updates: Partial<Member>,
        options: { confirm: boolean; seen?: MemberReviewSeen },
    ): Promise<Member | null> => {
        const { confirm, seen } = options;
        const project = get().currentProject;
        const found = locate(memberId);
        if (!project || !found || found.member.is_deleted) return null;
        if (found.member.is_locked) {
            if (!confirm) toast.warning("この部材はロック中のため変更できません（🔒を解除してください）");
            return null;
        }
        const { member, floorId } = found;
        const changes = memberDiff(member, updates);
        if (!confirm && Object.keys(changes).length === 0) return member;
        historySeq += 1;
        const seq = historySeq;
        let inScope = true;
        const unsubscribe = useProjectStore.subscribe(state => {
            if (state.currentProject?.id !== project.id) inScope = false;
        });

        interface ReviewOutcome { saved?: Member; error?: unknown; sent: SentPayload }
        let result: Member | null = null;
        const promise = queue.runExclusive<ReviewOutcome>(
            [{ id: memberId, changes, baseline: member }],
            async baselines => {
                const baseline = baselines.get(memberId) as Member;
                const sent: SentPayload = { changes, expected: reviewExpected(baseline, changes, seen) };
                // 確認は画面が見ていた入力に対して行う。他の人の変更を見ないまま確認済みにしない。
                // 確認の指定がない通常の保存は、フォームから来た時だけ指紋で照合する
                const fingerprint = seen?.inputFingerprint
                    ?? (confirm ? baseline.input_status?.input_fingerprint ?? null : null);
                try {
                    const res = await membersApi.patch(memberId, {
                        changes: sendableChanges(changes),
                        expected: sent.expected,
                        ...(confirm ? { confirm_input: true } : {}),
                        ...(confirm || fingerprint ? { expected_input_fingerprint: fingerprint } : {}),
                    });
                    const saved = res.data as Member;
                    return { value: { saved, sent }, members: saved?.id ? [saved] : [] };
                } catch (error) {
                    return { value: { error, sent } };
                }
            },
            async outcome => {
                if (!inScope) return;
                if (outcome.saved?.id) {
                    applyServerMembers([outcome.saved]);
                    afterSaved([changes]);
                    if (Object.keys(changes).some(key => GEOMETRY_FIELDS.has(key))) scheduleGeometryRefresh(memberId);
                    const values = historyValues(changes, outcome.sent, outcome.saved);
                    if (values) {
                        pushHistory({
                            seq, projectId: project.id, floorId,
                            items: [{ memberId, memberName: outcome.saved.name ?? member.name, ...values }],
                        });
                    }
                    if (confirm && !isInputConfirmed(outcome.saved)) {
                        notifyApiError(new Error('入力確認が保存されませんでした。部材を再取得して確認してください。'));
                        return;
                    }
                    result = outcome.saved;
                    return;
                }
                await handleSaveFailure(
                    [{ memberId, memberName: member.name, changes }],
                    outcome.error ?? new Error('入力確認が保存されませんでした。部材を再取得して確認してください。'),
                    confirm
                        ? { label: '入力確認', allowOverwrite: false, refetch: false }
                        : { label: '入力の保存' },
                );
            },
        );
        showOptimistic([{ memberId, changes }]);
        try {
            await promise;
            return inScope ? result : null;
        } finally { unsubscribe(); }
    };

    /** 根拠は保存済み入力に対して別要求で登録する。寸法変更や一般チェックとの同送はしない。 */
    const resolveMemberEvidence = async (
        memberId: string, resolutions: MemberEvidenceResolution[], expectedFingerprint: string,
    ): Promise<Member | null> => {
        const project = get().currentProject;
        const found = locate(memberId);
        if (!project || !found || !expectedFingerprint || !resolutions.length
            || found.member.is_deleted || found.member.is_locked || project.settings?.status === 'approved'
            || evidenceInFlight.has(memberId)) return null;
        evidenceInFlight.add(memberId);
        let inScope = true;
        const unsubscribe = useProjectStore.subscribe(state => {
            if (state.currentProject?.id !== project.id) inScope = false;
        });
        let result: Member | null = null;
        try {
            await queue.runExclusive<{ saved?: Member; error?: unknown }>(
                [{ id: memberId, changes: {}, baseline: found.member }],
                async () => {
                    if (!inScope) return { value: {} };
                    try {
                        const response = await membersApi.patch(memberId, {
                            changes: {}, expected: {}, expected_input_fingerprint: expectedFingerprint,
                            evidence_resolutions: resolutions,
                        });
                        const saved = response.data as Member;
                        return { value: { saved }, members: saved?.id === memberId ? [saved] : [] };
                    } catch (error) { return { value: { error } }; }
                },
                async outcome => {
                    if (!inScope) return;
                    const saved = outcome.saved;
                    if (saved?.id === memberId) {
                        applyServerMembers([saved]);
                        const review = saved.input_status?.evidence_review;
                        const accepted = review?.context_fingerprint === expectedFingerprint
                            && resolutions.every(item => review.issues.some(issue =>
                                issue.id === item.issue_id && issue.resolved && issue.state === 'resolved'
                                && issue.resolution?.note === item.note
                                && issue.resolution?.source_drawing_id === item.source_drawing_id
                                && issue.resolution?.source_page === item.source_page));
                        if (!accepted) {
                            notifyApiError(new Error('項目別根拠の登録を確認できませんでした。保存状態を再確認してください。'));
                            return;
                        }
                        afterSaved([{ properties: {} }]);
                        get().invalidateCalculation(project.id);
                        void get().fetchCalculation(project.id);
                        result = saved;
                        return;
                    }
                    await handleSaveFailure(
                        [{ memberId, memberName: found.member.name, changes: {} }],
                        outcome.error ?? new Error('項目別根拠を登録できませんでした。'),
                        { label: '項目別根拠の登録', allowOverwrite: false, refetch: false },
                    );
                },
            );
            return inScope ? result : null;
        } finally {
            unsubscribe();
            evidenceInFlight.delete(memberId);
        }
    };

    const pushHistory = (entry: MemberHistoryEntry) => {
        set(s => ({
            // 別の部材の応答は前後するので、操作の順に並べる
            historyPast: [...s.historyPast, entry].sort((a, b) => a.seq - b.seq).slice(-HISTORY_LIMIT),
            historyFuture: [],
        }));
    };

    const clearHistory = () => set({ historyPast: [], historyFuture: [], memberConflicts: [] });

    const saveMember = (
        memberId: string,
        member: Member,
        changes: MemberChanges,
        options: { history: boolean; hint?: SaveHint; floorId: string },
    ): Promise<SaveResult<Member>> => {
        historySeq += 1;
        const seq = historySeq;
        const projectId = get().currentProject?.id ?? '';
        const promise = queue.enqueue(memberId, changes, member, options.hint, result => {
            if (!options.history || !result.ok || !result.member) return;
            const values = historyValues(changes, result.sent, result.member);
            if (values) {
                pushHistory({
                    seq, projectId, floorId: options.floorId,
                    items: [{ memberId, memberName: result.member.name ?? member.name, ...values }],
                });
            }
        });
        showOptimistic([{ memberId, changes }]);
        return promise;
    };

    interface BatchOutcome {
        ok: boolean;
        members?: Member[];
        error?: unknown;
        payloads: Map<string, SentPayload>;
    }

    /** 1 回の一括要求。対象の部材の順番を待ち、終わるまで個別の送信を止める */
    const runBatch = (
        floorId: string,
        items: Array<{ memberId: string; member: Member; changes: MemberChanges; expected?: MemberChanges; confirmFingerprint?: string }>,
        settle: (outcome: BatchOutcome) => void | Promise<void>,
    ): Promise<BatchOutcome> => {
        const promise = queue.runExclusive<BatchOutcome>(
            items.map(item => ({ id: item.memberId, changes: item.changes, baseline: item.member })),
            async baselines => {
                const payloads = new Map<string, SentPayload>(items.map(item => [item.memberId, {
                    changes: item.changes,
                    expected: item.expected ?? expectedFor(baselines.get(item.memberId) as Member, item.changes),
                }]));
                try {
                    const res = await membersApi.batchPatch(floorId, items.map(item => {
                        const payload = payloads.get(item.memberId) as SentPayload;
                        return {
                            member_id: item.memberId,
                            changes: sendableChanges(payload.changes),
                            expected: payload.expected,
                            ...(item.confirmFingerprint
                                ? { confirm_input: true, expected_input_fingerprint: item.confirmFingerprint }
                                : {}),
                        };
                    }));
                    const members = res.data.members ?? [];
                    return { value: { ok: true, members, payloads }, members };
                } catch (error) {
                    return { value: { ok: false, error, payloads } };
                }
            },
            async outcome => {
                if (outcome.ok) applyServerMembers(outcome.members ?? []);
                await settle(outcome);
            },
        );
        showOptimistic(items);
        return promise;
    };

    /** 差分を作り終えた編集を 1 回の要求で保存する。取り消しは 1 段 */
    const saveBatch = async (
        floorId: string,
        items: Array<{ memberId: string; member: Member; changes: MemberChanges }>,
        label: string,
        skipped: number,
    ): Promise<MemberBatchResult> => {
        if (items.length === 0) return { ok: true, updated: 0, skipped };
        if (items.length > BATCH_LIMIT) {
            toast.error(BATCH_TOO_LARGE);
            set({ lastSaveError: BATCH_TOO_LARGE });
            return { ok: false, updated: 0, skipped };
        }
        historySeq += 1;
        const seq = historySeq;
        const projectId = get().currentProject?.id ?? '';
        let conflict = false;
        const outcome = await runBatch(floorId, items, async result => {
            if (result.ok) {
                const saved = new Map((result.members ?? []).map(m => [m.id, m]));
                const historyItems: MemberHistoryItem[] = [];
                for (const item of items) {
                    const server = saved.get(item.memberId);
                    const values = server && historyValues(item.changes, result.payloads.get(item.memberId) as SentPayload, server);
                    if (server && values) historyItems.push({ memberId: item.memberId, memberName: server.name ?? item.member.name, ...values });
                }
                if (historyItems.length > 0) pushHistory({ seq, projectId, floorId, items: historyItems });
                afterSaved(items.map(item => item.changes));
                return;
            }
            const failure = await handleSaveFailure(
                items.map(item => ({ memberId: item.memberId, memberName: item.member.name, changes: item.changes })),
                result.error,
                { label },
            );
            conflict = failure.conflict;
        });
        return { ok: outcome.ok, updated: outcome.ok ? items.length : 0, skipped, conflict };
    };

    const applyHistory = async (direction: 'undo' | 'redo') => {
        if (get().historyBusy) return;
        const isUndo = direction === 'undo';
        set({ historyBusy: true });
        try {
            // 未送信の分を待つ。入力欄の確定（blur）がここで履歴に積まれてから戻す
            await queue.whenIdle();
            const stack = isUndo ? get().historyPast : get().historyFuture;
            const entry = stack[stack.length - 1];
            const empty = isUndo ? '戻せる変更がありません' : 'やり直せる変更がありません';
            if (!entry) {
                toast.info(empty);
                return;
            }
            const projectId = get().currentProject?.id;
            if (entry.projectId !== projectId) {
                clearHistory();
                toast.info(empty);
                return;
            }
            set(isUndo ? { historyPast: stack.slice(0, -1) } : { historyFuture: stack.slice(0, -1) });

            const located = entry.items.map(item => ({ item, found: locate(item.memberId) }));
            const missing = located.filter(l => !l.found);
            if (missing.length > 0) {
                toast.error(`${missing[0].item.memberName} はすでに削除されているため戻せません`);
                return;
            }
            const confirmedBefore = new Set(
                located.filter(l => isInputConfirmed(l.found!.member)).map(l => l.item.memberId),
            );
            const done = isUndo ? '元に戻しました' : 'やり直しました';
            await runBatch(
                entry.floorId,
                located.map(({ item, found }) => ({
                    memberId: item.memberId,
                    member: found!.member,
                    changes: isUndo ? item.before : item.after,
                    expected: isUndo ? item.after : item.before,
                })),
                async result => {
                    if (result.ok) {
                        const saved = new Map((result.members ?? []).map(m => [m.id, m]));
                        const lost = entry.items.some(item => {
                            const server = saved.get(item.memberId);
                            return confirmedBefore.has(item.memberId) && !!server && !isInputConfirmed(server);
                        });
                        // 通知は保存の成功を見てから出す。入力確認は人の明示操作なので戻さない
                        toast.success(`${historyMessage(entry, done)}${lost ? '。入力確認はやり直してください' : ''}`);
                        set(s => (isUndo
                            ? { historyFuture: [...s.historyFuture, entry] }
                            : { historyPast: [...s.historyPast, entry] }));
                        afterSaved(entry.items.map(item => (isUndo ? item.before : item.after)));
                        return;
                    }
                    const status = (result.error as { response?: { status?: number } } | null)?.response?.status;
                    if (memberConflictOf(result.error)) {
                        toast.error(isUndo ? '他の変更があるため戻せません' : '他の変更があるためやり直せません');
                    }
                    await handleSaveFailure(
                        entry.items.map(item => ({
                            memberId: item.memberId,
                            memberName: item.memberName,
                            changes: isUndo ? item.before : item.after,
                        })),
                        result.error,
                        { label: isUndo ? '元に戻す' : 'やり直し' },
                    );
                    // 通信の失敗はもう一度押せるように戻す。サーバーの拒否は押し直しても通らないので捨てる
                    const retryable = status === undefined || status === 401 || status >= 500;
                    if (retryable) {
                        set(s => (isUndo
                            ? { historyPast: [...s.historyPast, entry] }
                            : { historyFuture: [...s.historyFuture, entry] }));
                    }
                },
            );
        } finally {
            set({ historyBusy: false });
        }
    };

    /**
     * 再取得の結果を反映する前に、未送信の入力を重ね、取得を始めた後に確定した保存を古い値で戻さない。
     * どちらも無い時は取得値をそのまま使う。
     */
    function mergeFetched(fetched: Project, startedAt: number): Project {
        const current = get().currentProject;
        if (!current || current.id !== fetched.id) return fetched;
        const shown = new Map<string, Member>();
        for (const floor of current.floors ?? []) for (const m of floor.members ?? []) shown.set(m.id, m);
        return {
            ...fetched,
            floors: (fetched.floors ?? []).map(floor => ({
                ...floor,
                members: (floor.members ?? []).map(m => {
                    const onScreen = shown.get(m.id);
                    if (onScreen && (savedEpochs.get(m.id) ?? 0) > startedAt) return onScreen;
                    return queue.isPending(m.id) ? queue.overlay(m.id, { ...onScreen, ...m }) : m;
                }),
            })),
        };
    }

    return {
        // Initial State
        currentProject: null,
        currentFloorId: null,
        selectedMemberIds: [],
        viewMode: '2d',
        isTableFocused: false,
        isMeasurementMode: false,
        drawMode: null,
        isLoading: false,
        error: null,
        hasPendingSaves: false,
        lastSaveError: null,
        memberConflicts: [],
        historyPast: [],
        historyFuture: [],
        historyBusy: false,

        // Actions
        setProject: (project) => {
            if (project?.id !== get().currentProject?.id) {
                clearHistory();
                // 別の案件へ移ったら、前の案件の積算の設定・見落としの疑いの画面を開いたままにしない
                set({
                    calculationSettingsOpen: false, watchOpen: false, watchTargetKey: null, wallQuestionsOpen: false, questionListOpen: false,
                    workZoneOpen: false, watchReview: null, questionVisit: null,
                    importWizardOpen: false, importWizardDrawingId: null, nextStep: null,
                });
            }
            set({ currentProject: project });
            // Reset calculation state when project changes
            if (project) {
                void get().fetchCalculation(project.id);
            } else {
                set({ calculationResult: null, isLoading: false });
            }
        },

        setCurrentFloor: (floorId) => set({ currentFloorId: floorId }),

        // キャンバスからの選択は「置き換え」（クリックのたびに増える追加式は
        // 2026-07-28 監査で選択破綻の一因と確定。リスト側の追加選択は selectMember を継続使用）
        setSelection: (memberIds) =>
            set({ selectedMemberIds: Array.from(new Set(memberIds)) }),
        selectMember: (memberId) =>
            set((state) => ({
                selectedMemberIds: [...state.selectedMemberIds, memberId],
            })),

        deselectMember: (memberId) =>
            set((state) => ({
                selectedMemberIds: state.selectedMemberIds.filter((id) => id !== memberId),
            })),

        clearSelection: () => set({ selectedMemberIds: [] }),

        toggleViewMode: () =>
            set((state) => ({
                viewMode: state.viewMode === '2d' ? '3d' : '2d',
            })),

        setViewMode: (mode) => set({ viewMode: mode }),

        // 表を主役にする/戻す。図面側の一時モード（計測・作図）は畳む
        // ＝図面が見えないのにモードだけ生きている、を作らない
        setTableFocused: (focused) => set(
            focused
                ? { isTableFocused: true, isMeasurementMode: false, drawMode: null }
                : { isTableFocused: false }
        ),

        setMeasurementMode: (enabled) => set({ isMeasurementMode: enabled, drawMode: null }),
        setDrawMode: (type) => set({ drawMode: type, isMeasurementMode: false }),

        setLoading: (loading) => set({ isLoading: loading }),

        setError: (error) => set({ error }),

        // AI Preview State
        isAiPreviewMode: false,
        aiBackgroundImage: null,
        aiAnalysisResult: null,

        setAiPreviewMode: (enabled, image, result) => set({
            isAiPreviewMode: enabled,
            aiBackgroundImage: image || null,
            aiAnalysisResult: result || null
        }),

        // Global View State
        showAllFloors: false,
        toggleShowAllFloors: () => set((state) => ({ showAllFloors: !state.showAllFloors })),

        // Calculation Mode Implementation
        calculationMode: 'standard',
        calculationResult: null,

        setCalculationMode: (mode) => {
            set({ calculationMode: mode });
            void get().fetchCalculation();
        },

        invalidateCalculation: (projectId) => {
            const project = get().currentProject;
            if (!project || project.id !== projectId) return false;
            ++calculationReadGeneration;
            // 既存入力や数量を変えず、独立読取の底受けパネルにも再取得を知らせる。
            set({ currentProject: { ...project }, calculationResult: null, isLoading: false });
            return true;
        },

        fetchCalculation: async (projectId) => {
            const state = get();
            const requestedProjectId = projectId ?? state.currentProject?.id;
            if (!requestedProjectId) return;
            const requestedMode = state.calculationMode;
            const requestedGeneration = calculationReadGeneration;
            const isCurrentRequestScope = () => {
                const current = get();
                return current.currentProject?.id === requestedProjectId
                    && current.calculationMode === requestedMode
                    && calculationReadGeneration === requestedGeneration;
            };

            try {
                set({ isLoading: true });
                const res = await calculationApi.get(requestedProjectId, requestedMode);
                // 案件移動・積算モード変更・図面照合保存後は古い応答を採用しない。
                if (!isCurrentRequestScope()) return;
                set({ calculationResult: res.data });
            } catch (e) {
                if (isCurrentRequestScope()) {
                    notifyApiError(e, { fallback: '計算データの取得に失敗しました' });
                }
                // Don't set global error to avoid blocking UI, just log it or show partial data notification
            } finally {
                // 新しい案件・モードの通信中表示を、古い要求の完了で消さない。
                if (isCurrentRequestScope()) set({ isLoading: false });
            }
        },

        fetchProject: async (projectId, options) => {
            const onlyIfCurrent = options?.onlyIfCurrent === true;
            const isCurrentProject = () => get().currentProject?.id === projectId;
            if (onlyIfCurrent && !isCurrentProject()) return false;

            const startedAt = saveEpoch;
            try {
                set({ isLoading: true });
                const res = await projectsApi.get(projectId);
                // 取込中に案件AからBへ移動した場合、遅れて戻ったAの応答を適用しない。
                if (onlyIfCurrent && !isCurrentProject()) return false;
                if (!isCurrentProject()) clearHistory();
                set({ currentProject: mergeFetched(res.data as Project, startedAt), error: null });
                // Also refresh calculation
                void get().fetchCalculation(projectId);
                return true;
            } catch {
                if (!onlyIfCurrent || isCurrentProject()) {
                    set({ error: "プロジェクトデータの再読み込みに失敗しました。ページを再読み込みしてください。" });
                }
                return false;
            } finally {
                if (!onlyIfCurrent || isCurrentProject()) set({ isLoading: false });
            }
        },

        setFloorMembers: (floorId, members) => set((state) => {
            if (!state.currentProject) return state;

            const updatedFloors = state.currentProject.floors.map(floor => {
                if (floor.id === floorId) {
                    // 未送信の入力は上に重ねる（再取得で消さない）
                    return { ...floor, members: members.map(m => queue.overlay(m.id, m)) };
                }
                return floor;
            });

            return {
                currentProject: {
                    ...state.currentProject,
                    floors: updatedFloors
                }
            };
        }),

        // ロックは取り消しの対象にしない（サーバーの操作の取り消しと同じ）。
        // ロック中の更新を止める確認も、ロックの解除には当てない
        toggleLock: async (memberId) => {
            const found = locate(memberId);
            if (!found) return;
            const locked = !found.member.is_locked;
            const result = await saveMember(memberId, found.member, { is_locked: locked }, {
                history: false, floorId: found.floorId,
                hint: { fallback: 'ロック状態の変更に失敗しました', label: 'ロック' },
            });
            if (result.ok) toast.success(locked ? "部材をロックしました" : "部材のロックを解除しました");
        },

        updateMember: async (memberId, updates) => {
            const found = locate(memberId);
            if (!found) return false;

            // Verified Lock Check（無通知 return は phantom 値の温床なので必ず通知する）
            if (found.member.is_locked) {
                toast.warning("この部材はロック中のため変更できません（🔒を解除してください）");
                return false;
            }

            const changes = memberDiff(found.member, updates);
            if (Object.keys(changes).length === 0) return true;

            const result = await saveMember(memberId, found.member, changes, { history: true, floorId: found.floorId });
            return result.ok;
        },

        updateMembersBatch: async (edits, options) => {
            const project = get().currentProject;
            const floor = project?.floors.find(f => f.id === get().currentFloorId);
            if (!project || !floor) return { ok: false, updated: 0, skipped: edits.length };
            const byId = new Map(floor.members.map(m => [m.id, m]));
            const merged = new Map<string, Record<string, unknown>>();
            for (const edit of edits) merged.set(edit.memberId, { ...merged.get(edit.memberId), ...edit.updates });

            let skipped = 0;
            const items: Array<{ memberId: string; member: Member; changes: MemberChanges }> = [];
            merged.forEach((updates, memberId) => {
                const member = byId.get(memberId);
                if (!member || member.is_locked || member.is_deleted) {
                    skipped += 1;
                    return;
                }
                const changes = memberDiff(member, updates);
                if (Object.keys(changes).length > 0) items.push({ memberId, member, changes });
            });
            if (skipped > 0) toast.warning(`${skipped} 件はロック中／削除済みのため変更していません`);
            return saveBatch(floor.id, items, options?.label ?? '一括の編集', skipped);
        },

        resolveMemberConflict: async (groupId, choice) => {
            const group = get().memberConflicts.find(g => g.id === groupId);
            if (!group) return;
            set(s => ({ memberConflicts: s.memberConflicts.filter(g => g.id !== groupId) }));
            if (choice === 'discard') return;

            const conflicted = new Set(group.conflicts.map(row =>
                `${row.memberId}:${row.field}:${row.propertyKey ?? ''}`));
            const floorIds = new Set<string>();
            const items: Array<{ memberId: string; member: Member; changes: MemberChanges }> = [];
            for (const item of group.items) {
                const found = locate(item.memberId);
                if (!found) continue;
                floorIds.add(found.floorId);
                let changes = item.changes;
                if (choice === 'keep-others') {
                    changes = {};
                    for (const [field, value] of Object.entries(item.changes)) {
                        if (field !== 'properties') {
                            if (!conflicted.has(`${item.memberId}:${field}:`)) changes[field] = value;
                            continue;
                        }
                        const kept = Object.fromEntries(Object.entries(value as object).filter(([key]) =>
                            !conflicted.has(`${item.memberId}:properties:${key}`)));
                        if (Object.keys(kept).length > 0) changes.properties = kept;
                    }
                }
                const diff = memberDiff(found.member, changes, { partialProperties: true });
                if (Object.keys(diff).length > 0) items.push({ memberId: item.memberId, member: found.member, changes: diff });
            }
            const [floorId] = Array.from(floorIds);
            if (!floorId) return;
            const result = await saveBatch(floorId, items, group.label, 0);
            if (result.ok && result.updated > 0) toast.success(`${result.updated} 件を保存しました`);
        },

        undoMemberEdit: () => applyHistory('undo'),
        redoMemberEdit: () => applyHistory('redo'),

        dropMemberHistory: (memberIds) => {
            const removed = new Set(memberIds);
            const prune = (entries: MemberHistoryEntry[]) => entries
                .map(entry => ({ ...entry, items: entry.items.filter(item => !removed.has(item.memberId)) }))
                .filter(entry => entry.items.length > 0);
            set(s => ({ historyPast: prune(s.historyPast), historyFuture: prune(s.historyFuture) }));
        },

        confirmMemberInput: async (memberId, updates = {}) =>
            (await saveReviewedInput(memberId, updates, { confirm: true })) !== null,

        submitMemberReview: saveReviewedInput,
        resolveMemberEvidence,

        /** 案件の「要再計算」状態だけを取り直す（部材は触らない）
         *
         * fetchProject は案件全体を差し替えるため、編集直後に呼ぶと
         * 入力中の状態やカーソルが飛ぶ。バッジ（calculation_stale_at）が
         * 見ているのは案件の2列だけなので、そこだけ更新する。
         * 続けて保存した時は 1 本にまとめ、最後の保存の後に必ず読み直す。
         */
        refreshProjectStatus: async () => {
            if (statusInFlight) {
                statusAgain = true;
                return;
            }
            statusInFlight = true;
            try {
                do {
                    statusAgain = false;
                    const project = get().currentProject;
                    if (!project) return;
                    const res = await projectsApi.get(project.id);
                    // 保存後の読み直しが待っているなら、この要求は保存前の設定を返し得る。
                    // 一度でも戻すと次の編集が古い数量を送るため、適用せず次の要求へ進む。
                    if (statusAgain) continue;
                    const fresh = res?.data;
                    if (!fresh) return;
                    set((s) => {
                        if (!s.currentProject || s.currentProject.id !== project.id) return s;
                        return {
                            currentProject: {
                                ...s.currentProject,
                                settings: fresh.settings ?? s.currentProject.settings,
                                calculation_stale_at: fresh.calculation_stale_at ?? null,
                                calculation_stale_reason: fresh.calculation_stale_reason ?? null,
                            },
                        };
                    });
                } while (statusAgain);
            } catch {
                // 状態表示の更新失敗は編集そのものを止めない（次の操作で整合する）
            } finally {
                statusInFlight = false;
            }
        },

        updateMembersBy: async (filter, updates) => {
            const state = get();
            const currentFloor = state.currentProject?.floors.find(f => f.id === state.currentFloorId);
            if (!currentFloor) return true;

            const memberRecord = (m: Member) => m as unknown as Record<string, unknown>;
            const targets = currentFloor.members.filter(m =>
                Object.entries(filter).every(([key, value]) => memberRecord(m)[key] === value)
            );
            if (targets.length === 0) return true;

            const result = await get().updateMembersBatch(
                targets.map(m => ({ memberId: m.id, updates })),
                { label: 'グループの編集' },
            );
            return result.ok;
        },

        softDeleteMember: async (memberId) => {
            const found = locate(memberId);
            if (!found) return;
            if (found.member.is_locked) {
                toast.warning("この部材はロック中のため変更できません（🔒を解除してください）");
                return;
            }
            const result = await saveMember(memberId, found.member, { is_deleted: true }, {
                history: true, floorId: found.floorId,
                hint: { fallback: '削除に失敗しました', label: '削除' },
            });
            if (result.ok) toast.success("部材をゴミ箱に移動しました");
        },

        restoreMember: async (memberId) => {
            const found = locate(memberId);
            if (!found) return;
            const result = await saveMember(memberId, found.member, { is_deleted: false }, {
                history: true, floorId: found.floorId,
                hint: { fallback: '復元に失敗しました', label: '復元' },
            });
            if (result.ok) toast.success("部材を復元しました");
        },

        // Visibility Control
        hiddenTypes: [],
        toggleMemberTypeVisibility: (type) => set((state) => {
            const isHidden = state.hiddenTypes.includes(type);
            return {
                hiddenTypes: isHidden
                    ? state.hiddenTypes.filter(t => t !== type)
                    : [...state.hiddenTypes, type]
            };
        }),
        showAllMemberTypes: () => set({ hiddenTypes: [] }),

        // S1-1: AI Vision 確信度レビュー
        isAiReviewMode: false,
        confidenceThreshold: 0.7,
        setAiReviewMode: (enabled) => set({ isAiReviewMode: enabled }),
        setConfidenceThreshold: (threshold) => set({ confidenceThreshold: threshold }),

        // WS-C: 実行中AI取込タスクの追跡（書き込み元は importTaskWatcher のみ）
        activeImportTask: null,
        setActiveImportTask: (task) => set({ activeImportTask: task }),

        calculationSettingsOpen: false,
        setCalculationSettingsOpen: (open) => set({ calculationSettingsOpen: open }),
        watchOpen: false,
        watchTargetKey: null,
        watchReview: null,
        setWatchOpen: (open, targetKey = null) => set({
            watchOpen: open, watchTargetKey: open ? targetKey : null, watchReview: null,
            ...(open ? { questionListOpen: false } : {}),
        }),
        rememberWatchReview: (projectId, review) => set(s => {
            if (!s.watchOpen || s.currentProject?.id !== projectId) return s;
            // 仮配置で「壁の追加」が「登録壁の照合」に変わる。サーバーが返した照合行だけを引き継ぐ。
            return {
                watchTargetKey: review.key, watchReview: review,
                questionVisit: s.questionVisit?.row.target === 'watch'
                    ? { ...s.questionVisit, reviewKey: review.key } : s.questionVisit,
            };
        }),
        wallQuestionsOpen: false,
        setWallQuestionsOpen: (open) => set({ wallQuestionsOpen: open }),
        questionListOpen: false,
        questionVisit: null,
        questionListStartsWithPilot: false,
        setQuestionListOpen: (open, visit = open ? get().questionVisit : null, startsWithPilot = false) => set({
            questionListOpen: open && !get().watchOpen, questionVisit: visit, questionListStartsWithPilot: startsWithPilot,
        }),
        workZoneOpen: false,
        setWorkZoneOpen: (open) => set({ workZoneOpen: open }),
        importWizardOpen: false,
        importWizardDrawingId: null,
        openImportWizard: (drawingId) => set({ importWizardOpen: true, importWizardDrawingId: drawingId ?? null }),
        // 閉じたら積算準備を取り直す（図面の保管・頁の判定が済んだ分を、次の一手と続きの目印に出す）
        closeImportWizard: () => set(s => ({
            importWizardOpen: false, importWizardDrawingId: null, readinessRevision: s.readinessRevision + 1,
        })),
        nextStep: null,
        setNextStep: (step) => set({ nextStep: step }),
        readinessRevision: 0,
        breakdownRequest: 0,
        openBreakdown: () => set(s => ({ breakdownRequest: s.breakdownRequest + 1 })),
        bumpReadiness: () => set(s => ({ readinessRevision: s.readinessRevision + 1 })),
        reloadFloorMembers: async (floorIds) => {
            const projectId = get().currentProject?.id;
            for (const floorId of [...new Set(floorIds)]) {
                try {
                    const res = await membersApi.list(floorId);
                    if (get().currentProject?.id !== projectId) break;
                    if (get().currentProject?.floors.some(floor => floor.id === floorId)) {
                        get().setFloorMembers(floorId, res.data.members);
                    }
                } catch {
                    // 読み直しの失敗は変更そのものを失敗にしない（次の読み込みで揃う）
                }
            }
            if (floorIds.length > 0 && projectId && get().currentProject?.id === projectId) await get().refreshProjectStatus();
            get().bumpReadiness();
        },

        applyBottomFacePolicy: async (targets, policy) => {
            const result: BottomFacePolicyResult = { updated: 0, skipped: 0, failed: 0 };
            const projectId = get().currentProject?.id;
            if (!projectId) return result;
            // 一括変更は階ごとの要求なので、階で分ける（同じ部材を二度送らない）
            const byFloor = new Map<string, string[]>();
            for (const { floorId, memberId } of targets) {
                const ids = byFloor.get(floorId) ?? [];
                if (!ids.includes(memberId)) ids.push(memberId);
                byFloor.set(floorId, ids);
            }
            const written: string[] = [];
            for (const [floorId, memberIds] of byFloor) {
                try {
                    const res = await membersApi.bulkUpdate(floorId, memberIds, { bottom_face_policy: policy });
                    result.updated += res.updated_count ?? 0;
                    result.skipped += res.skipped_count ?? 0;
                    if ((res.updated_count ?? 0) > 0) written.push(floorId);
                } catch (error) {
                    result.failed += memberIds.length;
                    notifyApiError(error, { fallback: '底面型枠の扱いを変更できませんでした' });
                }
            }
            // 書けた階の部材を読み直す（画面の表と読取確認の警告を、サーバーの値へ揃える）
            if (get().currentProject?.id === projectId) await get().reloadFloorMembers(written);
            else get().bumpReadiness();
            return result;
        },
        bulkConfirmMembers: async (memberIds) => {
            const state = get();
            const requested = [...new Set(memberIds)];
            const currentFloor = state.currentProject?.floors.find(f => f.id === state.currentFloorId);
            const targets = currentFloor?.members.filter(m => requested.includes(m.id)
                && !m.is_locked && !m.is_deleted && !isInputConfirmed(m)
                && (!m.input_status || m.input_status.can_confirm)) ?? [];
            let confirmed = 0;
            // 同時に大量の増分再計算を起こさず、各サーバ応答を確定してから次へ進む。
            for (const member of targets) {
                if (await get().confirmMemberInput(member.id)) confirmed++;
            }
            return { confirmed, failed: targets.length - confirmed, skipped: requested.length - targets.length };
        },

        confirmReadings: async (memberIds) => {
            const state = get();
            const floor = state.currentProject?.floors.find(f => f.id === state.currentFloorId);
            const basis = state.currentProject?.quantity_basis ?? 'design';
            if (!floor) return { confirmed: 0, skipped: memberIds.length, needsEvidence: 0 };
            const requested = new Set(memberIds);
            // 1 件ずつ根拠の登録が要る項目が残っている部材（確認では通らない）。まとめての確認から外して、数を返す
            let needsEvidence = 0;
            const items: Array<{ memberId: string; member: Member; changes: MemberChanges; expected: MemberChanges; confirmFingerprint: string }> = [];
            for (const member of floor.members as Member[]) {
                if (!requested.has(member.id) || member.is_locked || member.is_deleted) continue;
                if (needsEvidenceRegistration(member)) {
                    needsEvidence += 1;
                    continue;
                }
                const review = confirmationReview(member, basis);
                const fingerprint = member.input_status?.input_fingerprint;
                const missing = (member.input_status?.missing_fields ?? []).length > 0;
                if (!review || !fingerprint || missing) continue;
                const seen = ((member as unknown as { properties?: Record<string, unknown> }).properties ?? {}).input_review ?? null;
                items.push({
                    memberId: member.id, member,
                    changes: { properties: { input_review: review } } as MemberChanges,
                    expected: { properties: { input_review: seen } } as MemberChanges,
                    confirmFingerprint: fingerprint,
                });
            }
            if (items.length === 0) return { confirmed: 0, skipped: memberIds.length - needsEvidence, needsEvidence };
            let confirmed = 0;
            const outcome = await runBatch(floor.id, items, async result => {
                if (result.ok) {
                    confirmed = items.length;
                    return;
                }
                await handleSaveFailure(
                    items.map(item => ({ memberId: item.memberId, memberName: item.member.name, changes: item.changes })),
                    result.error, { label: '読取の確認' },
                );
            });
            return { confirmed: outcome.ok ? confirmed : 0, skipped: memberIds.length - items.length - needsEvidence, needsEvidence };
        },

        settleReading: async (memberId) => {
            const found = locate(memberId);
            const basis = get().currentProject?.quantity_basis ?? 'design';
            if (!found || found.member.is_locked || found.member.is_deleted || !canSettleInReview(found.member)
                || (found.member.input_status?.missing_fields ?? []).length > 0) return false;
            const review = settleReview(found.member, basis);
            if (!review || get().currentProject?.settings?.status === 'approved') return false;
            // 根拠は、保存済みの入力に対して別の要求で登録する（resolveMemberEvidence の決まり）。途中で失敗したら確認まで進めない。
            // 見ていた入力の指紋を添えるので、他の人が直していれば止まる
            const seen = reviewSeenOf(found.member);
            const saved = await saveReviewedInput(memberId, {
                properties: { ...(found.member.properties ?? {}), input_review: review },
            } as Partial<Member>, { confirm: false, seen });
            const context = saved?.input_status?.evidence_review?.context_fingerprint;
            if (!saved || !context || !canSettleInReview(saved)) return false;
            const pending = pendingEvidence(saved);
            const registered = pending.length === 0 ? saved : await resolveMemberEvidence(memberId, pending.map(issue => ({
                issue_id: issue.id, note: settleNote(saved, issue.message),
                source_drawing_id: saved.source_drawing_id as string, source_page: saved.source_page as number,
            })), context);
            if (!registered) return false;
            return (await saveReviewedInput(memberId, {}, { confirm: true, seen: reviewSeenOf(registered) })) !== null;
        },

    };
});
