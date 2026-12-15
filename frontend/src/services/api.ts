import type { MemberEvidenceResolution } from '@/types/inputReview';
/**
 * API クライアント
 * バックエンドとの通信を一元管理
 */
import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios';
import { formatApiError } from '@/constants/errorMessages';
import type { Member, Opening } from '@/store/useProjectStore';

// API_URLをエクスポートしてコンポーネントで使えるようにする
// デフォルトを空文字にすることで、Next.jsのRewriteプロキシ（/api -> localhost:8000）を経由させる
export const API_URL = process.env.NEXT_PUBLIC_API_URL || '';

export const api = axios.create({
    baseURL: API_URL,
    headers: {
        'Content-Type': 'application/json',
    },
    withCredentials: true, // Cookie（セッション）を含める
});

// ============================================================
// アクセストークン自動更新（2026-06-11 セキュリティ第2弾）
// 401 を受けたら /api/auth/refresh を1回だけ試し、成功なら元リクエストを再送する。
// 同時多発 401 でも refresh は単一実行（single-flight）。
// 失敗時のみ従来どおりログイン画面へ誘導する。
// ============================================================

let refreshPromise: Promise<boolean> | null = null;

function tryRefresh(): Promise<boolean> {
    if (!refreshPromise) {
        // 更新が無応答でも、それを共有するAPI要求を待たせ続けない。
        // interceptor の再帰を避けるため素の axios を使う。
        refreshPromise = axios
            .post(`${API_URL}/api/auth/refresh`, null, { withCredentials: true, timeout: 15000 })
            .then(() => true)
            .catch(() => false)
            .finally(() => {
                refreshPromise = null;
            });
    }
    return refreshPromise;
}

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean };

// 共通処理は 401 の更新と誘導だけ。それ以外の失敗は呼び出し側が
// constants/errorMessages の notifyApiError か画面内の表示で伝え、
// catch の無い呼び出しは ApiErrorListener が拾う（通知を 1 か所に集約・二重にしない）
api.interceptors.response.use(
    (response) => response,
    async (error: AxiosError) => {
        // 画面を閉じた場合と原図を切り替えた場合の中止は、呼び出し元だけで扱う。
        if (axios.isCancel(error)) throw error;
        const status = error.response?.status;

        console.error('API Error:', error.response?.data || error.message);

        const original = error.config as RetriableConfig | undefined;
        const isAuthEndpoint = !!original?.url && (
            original.url.includes('/api/auth/login') || original.url.includes('/api/auth/refresh')
        );

        // 401: まずトークン更新を試す（login/refresh 自身と再試行済みは除く）
        if (status === 401 && original && !original._retried && !isAuthEndpoint) {
            original._retried = true;
            const refreshed = await tryRefresh();
            if (refreshed) {
                return api(original);
            }
        }

        // 401 Unauthorized（更新失敗 or 認証エンドポイント自身）はログイン画面へリダイレクト
        if (status === 401 && typeof window !== 'undefined') {
            // 無限リダイレクトを避けるため、現在のパスを確認
            if (!window.location.pathname.includes('/login')) {
                import('sonner').then(({ toast }) => {
                    toast.error('セッションが切れました。再ログインしてください。', { id: 'session-expired' });
                });
                // 少し遅延させてトーストを見せてから遷移
                setTimeout(() => {
                    window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname)}`;
                }, 1500);
            }
        }
        return Promise.reject(error);
    }
);

export interface CalculationScope {
    version: string;
    fingerprint: string;
    adopted_basis: 'saved_standard';
    issues: { code: string; level: 'blocker' | 'review'; member_id: string | null;
        member_name: string | null; message_ja: string; hint_ja: string }[];
    summary: { blockers: number; reviews: number; can_approve: boolean; requires_scope_review: boolean };
}

// Projects API
export const projectsApi = {
    list: () => api.get('/api/projects'),
    create: (data: { name: string; description?: string; quantity_basis?: 'design' | 'shop' }) =>
        api.post('/api/projects', data),
    get: (id: string) => api.get(`/api/projects/${id}`),
    update: (id: string, data: {
        name?: string; description?: string; settings?: Record<string, unknown>;
        expected_embedded_hardware?: unknown[] | null;
        quantity_basis?: 'design' | 'shop'; related_project_id?: string | null;
    }) => api.put(`/api/projects/${id}`, data),
    delete: (id: string) => api.delete(`/api/projects/${id}`),
    importDxf: async (projectId: string, floorId: string, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/floors/${floorId}/import/dxf`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        return res.data;
    },
    importAI: async (projectId: string, floorId: string, file: File | null, useMock: boolean = false, page: number = 1, mode: 'replace' | 'append' = 'replace', drawingId: string | null = null, selection?: JwwSelection) => {
        const formData = new FormData();
        if (file && !drawingId) formData.append('file', file);
        if (selection) formData.append('jww_selection', JSON.stringify(selection));
        const res = await api.post(`/api/projects/${projectId}/floors/${floorId}/import/ai`, formData, {
            params: { use_mock: useMock, page, mode, ...(drawingId ? { drawing_id: drawingId } : {}) },
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        return res.data;
    },
    // 取込前のファイル検査（実体MIME・PDFページ数）。多ページPDFのページ選択に使う
    inspectImportFile: async (projectId: string, floorId: string, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/floors/${floorId}/import/ai/inspect`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        return res.data as { mime: string; is_pdf: boolean; page_count: number };
    },
    // Phase 9: 承認（ロック）機能
    calculationScope: async (projectId: string): Promise<CalculationScope> => {
        const res = await api.get(`/api/projects/${projectId}/calculation-scope`);
        return res.data;
    },
    drawingCoverage: async (projectId: string): Promise<DrawingCoverage> => {
        const res = await api.get(`/api/projects/${projectId}/drawing-coverage`);
        return res.data;
    },
    confirmDrawingCoverage: async (projectId: string, data: DrawingCoverageReviewRequest): Promise<DrawingCoverage> => {
        const res = await api.post(`/api/projects/${projectId}/drawing-coverage`, data);
        return res.data;
    },
    approve: async (projectId: string, data: { safety_factor?: number; comment?: string; scope_fingerprint?: string;
        scope_review?: { fingerprint: string; reason: string } } = {}) => {
        const res = await api.post(`/api/projects/${projectId}/approve`, data);
        return res.data;
    },
    // body は任意。旧承認（承認直前の元値が記録されていない案件）は
    // { keep_quantities_as_is: true } を付けたときだけ解除できる
    // ＝数量を推測で割り戻さない代わりに、確定だけ解除する出口（2026-08-03 段階4）
    revokeApproval: async (
        projectId: string,
        data?: { keep_quantities_as_is?: boolean },
    ) => {
        const res = await api.post(`/api/projects/${projectId}/revoke-approval`, data ?? null);
        return res.data;
    },
};

export interface DrawingReadingPlan {
    recommended_kind_label: string;
    pages: Array<{
        page: number;
        title: string | null;
        role_label: string;
        destination_label: string;
        reason: string | null;
    }>;
}

// 図面保管 API（2026-07-28 フェーズ1-3: 大容量PDFの一回アップロード・再利用）
export type JwwRegion = { x1: number; y1: number; x2: number; y2: number };
export type JwwSelection = { source_sha256: string; regions: JwwRegion[] };
type JwwBounds = { min_x: number; min_y: number; max_x: number; max_y: number };
export type JwwPreview = {
    image: string;
    source_sha256: string;
    bbox: JwwBounds;
    original_bbox: JwwBounds;
    jww_regions: JwwRegion[];
    suggested_region: JwwRegion | null;
    jww_region_warning: string | null;
    margin_pixels: number;
    scale_pixels_per_unit: number;
    image_width: number;
    image_height: number;
};

export const drawingsApi = {
    jwwPreview: async (projectId: string, source: File | string, selection: JwwSelection | null, signal: AbortSignal) => {
        const body = new FormData();
        if (typeof source === 'string') body.append('drawing_id', source);
        else body.append('file', source);
        if (selection) body.append('selection', JSON.stringify(selection));
        const { data } = await api.post<JwwPreview>(`/api/projects/${projectId}/drawings/jww-preview`, body, {
            signal, timeout: 120000, headers: { 'Content-Type': 'multipart/form-data' },
        });
        return data;
    },
    upload: async (projectId: string, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/drawings`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 600000,  // 129MB 級のアップロードに耐える
        });
        return res.data;
    },
    list: async (projectId: string) => {
        const res = await api.get(`/api/projects/${projectId}/drawings`);
        return res.data;
    },
    readingPlan: async (projectId: string, drawingId: string, signal: AbortSignal) => {
        const res = await api.get<DrawingReadingPlan>(`/api/projects/${projectId}/drawings/${drawingId}/reading-plan`, {
            params: { allow_ai: false }, signal,
        });
        return res.data;
    },
    thumbnailUrl: (projectId: string, drawingId: string, page: number) =>
        `/api/projects/${projectId}/drawings/${drawingId}/pages/${page}/thumbnail`,
    // WS-E: 頁役割のAI判定（202 + task_id。結果は Drawing.page_roles にも保存される）
    classifyPages: async (projectId: string, drawingId: string) => {
        const res = await api.post(`/api/projects/${projectId}/drawings/${drawingId}/classify-pages`);
        return res.data;
    },
};

export type ReadingV2Answer = {
    revision: number;
    action: 'confirm' | 'unknown' | 'correct';
    reason?: string;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
};

type ReadingV2Job = { task_id: string; status: string; message?: string; stalled?: boolean };
type ReadingV2Column = {
    状態: '仮' | '確定' | '不明';
    対象: string;
    理由: string;
    値: { 断面_mm: [number | null, number | null]; 高さ_mm: number | null };
};
export type ReadingV2Status = {
    reading: ReadingV2Job | null;
    pilot: {
        revision: number;
        drawing_id: string;
        page: number;
        sha256: string;
        filename: string;
        source: ReadingV2Column;
        evidence: { 値: string };
        history: Array<{ action: ReadingV2Answer['action']; at: string; reason: string; source: ReadingV2Column }>;
    } | null;
    calculation?: ReadingV2Job | null;
    quantity?: { 理由: string; 値: { '㎡': number | null; 'm³': number | null; 計算の根拠: string[] } } | null;
    can_submit?: boolean;
};

const readingV2Path = (id: string) => `/api/projects/${id}/reading-v2-pilot`;

export const readingV2Api = {
    state: async (id: string) =>
        (await api.get<ReadingV2Status>(readingV2Path(id), { timeout: 10000 })).data,
    start: async (id: string, drawingId: string, floorId: string) => (
        await api.post<ReadingV2Job>(`${readingV2Path(id)}/start`, { drawing_id: drawingId, floor_id: floorId })
    ).data,
    answer: async (id: string, answer: ReadingV2Answer) =>
        (await api.post(`${readingV2Path(id)}/answer`, answer)).data,
    calculate: async (id: string, revision: number) =>
        (await api.post(`${readingV2Path(id)}/calculate`, { revision })).data,
    download: async (id: string, revision: number, edition: 'draft' | 'submission', format: 'xlsx' | 'pdf') =>
        (await api.get<Blob>(`${readingV2Path(id)}/report/${edition}/${format}`, {
            params: { revision }, responseType: 'blob',
        })).data,
};

// S7: 寸法オラクル照合（CAD文字要素と入力スパンの突合・ステートレス）
export const dimensionOracleApi = {
    check: async (projectId: string, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(
            `/api/projects/${projectId}/dimension-oracle/check`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 120000,
        });
        return res.data;
    },
};

// WS-E: 複数ページ一括取込
export interface BatchPageEntry {
    jww_selection?: JwwSelection;
    page: number;
    // COLUMN_KEY は柱の符号の図（柱芯線図）。図面の文字から柱の符号を読む（AI を使わない・階を持たない）
    // SECTION（断面図・軸組図・矩計）・DETAIL（詳細図）は図ごとに読む頁。部材は作らず、候補と質問を残す（2026-11-28）
    role: BatchPageRole;
    floor_id?: string | null;
}
export type BatchPageRole = 'FLOOR_PLAN' | 'SCHEDULE' | 'COLUMN_KEY' | 'SECTION' | 'DETAIL';
export const batchImportApi = {
    start: async (projectId: string, floorId: string, drawingId: string,
                  mode: 'replace' | 'append', pages: BatchPageEntry[]) => {
        const res = await api.post(
            `/api/projects/${projectId}/floors/${floorId}/import/ai/batch`,
            { drawing_id: drawingId, mode, pages });
        return res.data;  // 202 { task_id }
    },
    /** AI の費用の上限で止めた取込を、止めた頁から続ける（管理者だけ） */
    continueStopped: async (projectId: string, taskId: string): Promise<{ task_id: string }> =>
        (await api.post(`/api/projects/${projectId}/imports/${taskId}/continue`)).data,
};

// 積算の設定（2026-11-11）。案件ごとに選ぶ 6 つの扱い。既定は公共建築数量積算基準どおり。
// 保存は PUT /api/projects/{id} の settings（浅い上書き）。null を送るとそのキーを既定に戻す
// 最下階の柱と基礎柱（lowest_column_bottom）は 2026-11-14 に、土間が接する基礎梁の側面（slab_beam_contact）は 2026-11-24 に足した
export interface CalculationSettingValues {
    structure_type: 'rahmen' | 'wall';
    same_type_order: 'ew_first' | 'ns_first';
    foundation_beam_column: 'column_through' | 'beam_through';
    cross_floor_contacts: boolean;
    lowest_column_bottom: 'standard' | 'beam_top' | 'floor';
    slab_beam_contact: 'deduct' | 'keep';
}
export type CalculationSettingKey = keyof CalculationSettingValues;
/** 積算準備の calculation_settings 項目。value は今の扱い、default は基準どおりの既定 */
export type CalculationSettingsReport = {
    [K in CalculationSettingKey]?: { value: CalculationSettingValues[K]; default: CalculationSettingValues[K] };
};
/** 底盤（地面に打つ床板）とみられる床板。底面型枠は「自動」のまま数えている */
export interface BaseSlabCandidate {
    id: string;
    floor_id: string;
    floor_name: string;
    name: string;
    reasons: string[];
    /** 答えるまで型枠に数えている底面（最後の計算の値・㎡）。null は分からない（未計算・手で固定）。2026-11-14 決め 2 */
    bottom_m2?: number | null;
}
/** 高さ（elevation）が同じ階。互いに階をまたぐ判定の相手にしない */
export interface SharedElevationFloor {
    id: string;
    name: string;
    elevation: number;
}

// WS-F: 積算準備チェックリスト
export interface ReadinessItem {
    key: string;
    /** info は知らせるだけ（既定で進んでいる項目・答えは要らない。2026-11-30） */
    level: 'ok' | 'info' | 'warning' | 'error';
    label_ja: string;
    count: number | null;
    hint_ja?: string | null;
    /** 数量に入っていない部材（not_in_total）を直す場所 */
    target?: 'review' | 'member' | 'calculate';
    floor_id?: string | null;
    member_id?: string | null;
    /** calculation_settings の項目だけが持つ */
    settings?: CalculationSettingsReport;
    /** base_slab_candidates と base_slab_defaults（既定で底盤として扱う床板）の項目だけが持つ */
    members?: BaseSlabCandidate[];
    /** base_slab_candidates の項目だけが持つ: 答えるまで型枠に数えている底面の合計（㎡）・量の分からない枚数・文（数えすぎの恐れの側） */
    bottom_m2?: number | null;
    bottom_unknown_count?: number;
    overcount_ja?: string;
    /** floors_share_elevation の項目だけが持つ */
    floors?: SharedElevationFloor[];
    /** watch_suspicions の項目だけが持つ（見落としの疑いの合計） */
    totals?: WatchTotals;
    /** drawing_stored の項目だけが持つ: 頁の判定だけ済んで取り込んでいない図面（続きから始める所） */
    pending_import?: PendingImport | null;
    import_running?: boolean;
    /** 次の一手を決めた事実: 判定した頁の役割の件数・直近の取込の失敗の理由 */
    page_counts?: { plan_pages: number; schedule_pages: number; column_key_pages: number; unclassified_drawings: number };
    last_failure?: { reason_ja: string; at: string | null; schedule_failed?: boolean } | null;
    /** 直近の取込が AI の費用の上限で止まったまま（続きから読める） */
    cost_stop?: CostStop | null;
}

export interface CostStop {
    task_id: string;
    drawing_id: string;
    pages: number[];
    schedule: boolean;
    limit: AiCostLimitKey;
    limit_name: string;
    limit_usd: string;
    used_usd: string;
}

export interface PendingImport {
    drawing_id: string;
    filename: string;
    plan_pages: number;
    schedule_pages: number;
    column_key_pages: number;
}

// 見張り（見落としの疑い・2026-11-12・計画の追記 9）。判定はサーバー（AI を使わない純関数）が持つ
export interface WatchOption {
    value: string;
    label: string;
    /** この答えで不足が片付くか（別途・除外・受け入れ）。片付かない答え（床板を足す）は未確定のまま */
    resolves: boolean;
}
export type WatchState = 'unanswered' | 'stale' | 'auto' | 'notified' | 'answered';
export interface WatchSectionView {
    view: string;
    /** 原図全体の左上を基準にした断面の見出しの範囲。部材そのものの位置ではない。 */
    bbox_2d: [number, number, number, number];
}
export interface WatchSuspicion {
    key: string;
    kind: string;
    title: string;
    location: {
        floors?: string[]; level_m?: number; floor_id?: string; floor?: string;
        drawing?: string; drawing_id?: string; page?: number; source_sha256?: string | null;
        section_view_boxes?: WatchSectionView[];
        section_warnings?: string[];
        /** 質問から作った壁、または同じ図面の同じ頁の壁。断面との対応は人が原図で確認する。 */
        section_walls?: { member_id: string; floor_id: string; name: string; from_question: boolean }[];
    };
    evidence: string;
    /** 不足の見込み（㎡）。null は不明 */
    low_m2: number | null;
    high_m2: number | null;
    /** 数えすぎの恐れの側（㎡・2026-11-14 決め 2）。答えるまでの数え方で多く数えている恐れ。不足の見込みと足し引きしない */
    over_low_m2?: number | null;
    over_high_m2?: number | null;
    over_note?: string | null;
    /** 同じ答えで、コンクリートが足りない恐れの量（m³） */
    concrete_under_m3?: number | null;
    /** 見込みの欄に「約 a〜b㎡」の代わりに出す文（2026-11-14・見込みが 0 の問いに「約 0〜0㎡」と出さない） */
    amount_note?: string | null;
    /** 答えると数量が変わり要再計算になる問い（最下階の柱の 4 種類）。答えた後の知らせを変える */
    changes_quantities?: boolean;
    handling: 'ask' | 'notify';
    question: string | null;
    options: WatchOption[];
    recommended: string | null;
    /** 描き方の知識の番号 */
    convention: number | null;
    fingerprint: string;
    /** 回答時に照合する根拠。直す操作には従来の fingerprint を使う。 */
    answer_fingerprint?: string;
    state: WatchState;
    answer: { answer: string; reason?: string; at?: string } | null;
    chosen: string | null;
    resolved: boolean;
    condition: string | null;
    /** 根拠の内訳（括弧の種類ごとの「どの符号を何本、どの高さからどの高さへ」など）。無い見張りは空 */
    details?: string[];
    /** 「直す」で直せる疑いだけが持つ（2026-11-13・梁の天端）。直す部材の本数。
     *  value が true の疑い（床板の天端の質問）は「その他の値」で天端を入れて直せる。
     *  create は部材を作る「直す」（床の候補・2026-11-13）。choose が true なら作る区画を選べ（外した区画は skip で送る）、
     *  thickness_required が true なら厚さを入れて作る */
    fix?: {
        count: number; value?: boolean; choose?: boolean; thickness_required?: boolean;
        create?: WatchCreateItem[];
        /** 設備基礎の質問（C5・2026-11-22）: 階・幅・奥行・高さ・個数を答えて設備基礎の部材を作る。
         *  specs は図面の注記から読んだ推奨の寸法（注記の多い順・mm。高さだけの注記は幅と奥行が null） */
        equipment?: boolean;
        specs?: WatchEquipmentSpec[];
        /** 伏図の頁の断面の図の質問（決定 16・2026-11-24）: 別の図面で数えた腰壁・立上りの階・長さ・高さ・厚さを答えて、
         *  両面の型枠の壁を作る。floors は答えの欄の階の初めの選び（この頁の部材の階） */
        walls?: boolean;
        floors?: string[];
    } | null;
}
/** 設備基礎の注記の寸法（推奨の答え）。notes は注記の数（基礎の数とは限らない） */
export interface WatchEquipmentSpec {
    width_mm: number | null;
    depth_mm: number | null;
    height_mm: number;
    notes?: number;
}
/** 設備基礎の質問の答え 1 種類（階・寸法 m・個数）。サーバーの範囲: 幅と奥行 0.1〜30m・高さ 0.05〜3m・個数 1〜300 */
export interface WatchEquipmentAnswer {
    floor_id: string;
    width_m: number;
    depth_m: number;
    height_m: number;
    count: number;
    name?: string;
}
/** 腰壁・立上りの答えの 1 行（m）。side_class は側面の区分（案件の区分の一覧のコード・省くと区分なし） */
export interface WatchWallAnswer {
    floor_id: string;
    length_m: number;
    height_m: number;
    thickness_m: number;
    name?: string;
    side_class?: string;
}
/** 見張りの「直す」で作る部材 1 つ（床の候補の区画・増打ち） */
export interface WatchCreateItem {
    key: string;
    part?: string;
    name: string;
    area?: number;
    top_m: number;
    thickness?: number | null;
    cues?: string[];
}
/** 見張りで直した記録（取り消せる）。新しい順 */
export interface WatchFixRecord {
    id: string;
    key: string | null;
    title: string | null;
    details: string[];
    at: string | null;
    count: number;
    /** 作った部材の数（床の候補の「直す」。取り消すと消える） */
    created?: number;
    undone_at: string | null;
}
export interface WatchCheck {
    watch: string;
    label: string;
    target: string;
    result: 'ok' | 'suspect' | 'skipped';
    detail: string;
}
export interface WatchTotals {
    count: number;
    unresolved: number;
    unknown: number;
    flagged_low_m2: number;
    flagged_high_m2: number;
    unresolved_low_m2: number;
    unresolved_high_m2: number;
    unresolved_unknown: number;
}
/** 図面の文字の手がかり（見張りの材料・AI を使わない）の読み具合 */
export interface WatchWords {
    drawings: number;
    read: number;
    unread: number;
    failed: number;
    /** 壁の帯を読んだ時の材料（取込・符号表）が今と違う図面の数。見張りはその帯を使わない。古いサーバーの応答には無い */
    wall_stale?: number;
    section_stale?: number;
    unreadable_pages: number;
}
/** 数えすぎの恐れの側の項目（底盤の可能性がある床板・基礎梁と床板の間など）。2026-11-14 決め 2 */
export interface WatchOvercountItem {
    kind: string;
    key?: string;
    title: string;
    count: number;
    over_low_m2: number | null;
    over_high_m2: number | null;
    unknown_count: number;
    over_note: string | null;
    concrete_under_m3: number | null;
    detail: string;
}
export interface WatchOvercount {
    items: WatchOvercountItem[];
    /** 要再計算の時: 量は最後の計算の値 */
    stale: boolean;
    stale_note: string | null;
    totals: { count: number; over_low_m2: number | null; over_high_m2: number | null; unknown: number; concrete_under_m3: number | null };
}
export interface WatchResult {
    version: string;
    /** 見張り全体の失敗と、一部の検査の失敗。未確認を「疑いなし」と取り違えない。 */
    error?: string;
    failed_watches?: { watch: string; label: string; error: string | null; skipped_by: string | null }[];
    /** 数えすぎの恐れの側（不足の見込みと別の欄）。古いサーバーの応答には無い */
    overcount?: WatchOvercount;
    suspicions: WatchSuspicion[];
    checks: WatchCheck[];
    thresholds: Record<string, number>;
    totals: WatchTotals;
    conditions: string[];
    /** 見張りが失敗した時は無い */
    words?: WatchWords;
    /** 見張りで直した記録（新しい順） */
    fixes?: WatchFixRecord[];
    /** 「直す」の結果（直した部材の本数と階。画面は階の部材を読み直す） */
    fixed?: { id: string | null; count: number; floor_ids: string[] };
    /** 「取り消す」の結果 */
    undone?: { id: string; count: number; floor_ids: string[] };
}
export interface WatchAnswer {
    key: string;
    /** 選択肢の値。null は答えを外す */
    answer: string | number | null;
    reason?: string;
    fingerprint?: string;
}
export const watchApi = {
    get: async (projectId: string): Promise<WatchResult> => {
        const res = await api.get(`/api/projects/${projectId}/watch`);
        return res.data;
    },
    answer: async (projectId: string, answers: WatchAnswer[]): Promise<WatchResult> => {
        const res = await api.put(`/api/projects/${projectId}/watch/answers`, { answers });
        return res.data;
    },
    /** 見張りの「直す」。画面が見ていた疑いの指紋を付ける（中身が変わっていたら 409）。
     *  valueM は「その他の値」（階の床からの天端・m）。値を入れて直せる疑いだけが受ける。
     *  extra.equipment は設備基礎の質問の答え（階ごとの寸法と個数・設備基礎の質問だけが受ける）。
     *  extra.walls は伏図の頁の断面の図の質問の答え（腰壁・立上りの階・長さ・高さ・厚さ・その質問だけが受ける） */
    fix: async (projectId: string, key: string, fingerprint: string, valueM?: number,
        extra?: { skip?: string[]; thicknessM?: number; equipment?: WatchEquipmentAnswer[]; walls?: WatchWallAnswer[]; answerFingerprint?: string },
    ): Promise<WatchResult> => {
        const body: Record<string, unknown> = { key, fingerprint };
        if (valueM !== undefined) body.value_m = valueM;
        if (extra?.skip && extra.skip.length > 0) body.skip = extra.skip;
        if (extra?.thicknessM !== undefined) body.thickness_m = extra.thicknessM;
        if (extra?.equipment && extra.equipment.length > 0) body.equipment = extra.equipment;
        if (extra?.walls && extra.walls.length > 0) {
            body.walls = extra.walls;
            if (extra.answerFingerprint) body.answer_fingerprint = extra.answerFingerprint;
        }
        const res = await api.post(`/api/projects/${projectId}/watch/fixes`, body);
        return res.data;
    },
    /** 見張りで直した記録から取り消す（直した後に部材が変わっていたら 409） */
    undoFix: async (projectId: string, fixId: string): Promise<WatchResult> => {
        const res = await api.post(`/api/projects/${projectId}/watch/fixes/${encodeURIComponent(fixId)}/undo`);
        return res.data;
    },
    /** 図面の文字を読む処理を頼む（202・処理の番号）。待ち・実行中なら同じ番号が返る */
    readWords: async (projectId: string): Promise<{ task_id: string; started: boolean; message: string }> => {
        const res = await api.post(`/api/projects/${projectId}/watch/read-words`);
        return res.data;
    },
};
export type AiCostLimitKey = 'request' | 'page' | 'import' | 'org_day';
/** AI の費用（使用量 × 定価の計算値・米ドル）と上限 */
export interface AiCostSummary {
    enforced: boolean;
    today_usd: number;
    today_limit_usd: number;
    today_extension_usd: number;
    month_usd: number;
    month_requests: number;
    month_unconfirmed_requests: number;
    limits: Record<AiCostLimitKey, number>;
    defaults: Record<AiCostLimitKey, number>;
    overrides: Partial<Record<AiCostLimitKey, number>>;
    overrides_unreadable: boolean;
}
// 次の一手（U1・操作簡素化 2026-08-10）。判定はサーバ（derive_next_action）が持つ。
// target はフロントの遷移先の語彙: import_wizard=一括取込を開く / calculate=積算実行 /
// warnings=警告一覧をその場で見せる / export=出力できる状態（情報のみ） / wait=処理が動いている（情報のみ）
export interface NextAction {
    key: string;
    target: 'import_wizard' | 'calculate' | 'review' | 'member' | 'warnings' | 'export' | 'wait' | 'continue_import';
    label_ja: string;
    hint_ja?: string | null;
    count?: number;
    /** 図面一括取込を開く時に、続きから始める図面 */
    drawing_id?: string;
    /** 直す部材のある階・部材（review は階、member は部材を開く） */
    floor_id?: string | null;
    member_id?: string | null;
    /** 費用の上限で止めた取込（continue_import） */
    task_id?: string;
    /** 部材が入らないまま前の読み取りが失敗した時の理由 */
    failed_ja?: string;
}
export const readinessApi = {
    get: async (projectId: string): Promise<{
        items: ReadinessItem[];
        next_action?: NextAction;
        summary: { errors: number; warnings: number; ok: number; can_calculate: boolean };
    }> => {
        const res = await api.get(`/api/projects/${projectId}/readiness`);
        return res.data;
    },
};

// 内訳書 API（2026-07-30 フェーズ3-3: 視覚トレーサビリティ）
// 出力Excelと同じ集計を JSON で受け取り、行→部材の逆引きに使う
export interface BreakdownRow {
    name: string;
    spec: string;
    quantity: number;
    unit: string;
    unit_price: number | null;
    /** この行の金額が 0 円で合計に入る（単価マスタ未登録 or 単価0円・2026-08-01 段階1-5） */
    unit_price_missing: boolean;
    /** 上の理由（"単価未設定" / "単価0円"）。金額が出る行は null */
    unit_price_note: string | null;
    count: number | null;
    member_ids: string[];
    traceable: boolean;
    /** 階（2026-08-03 段階3-1）。コア型枠以外の行は null */
    floor_id: string | null;
    floor_name: string | null;
    elevation: number | null;
    /** 部位グループ（COLUMN / BEAM / WALL …）。コア型枠以外の行は null */
    part_group: string | null;
    part_group_label: string | null;
    // --- 型枠の区分（面ごとの区分・2026-11-11）。コア型枠の行だけが持つ ---
    /** この行の区分のコード（NORMAL / EXPOSED / 案件で足した区分） */
    class_code?: string | null;
    /** 区分の名前（案件の区分の一覧から） */
    class_name?: string | null;
    /** 合計の扱い。separate の行は「在来型枠の合計」に入らない */
    class_total?: TotalKind | null;
    /** 単価が実際に当たった item_key。部位別が未登録なら旧キーになる */
    unit_price_key: string | null;
    /** 本来引きたかった item_key（部位別のキー） */
    unit_price_key_expected: string | null;
    /** 旧キー（部位を問わない単価）に落ちて金額が出ている＝部位別は未登録 */
    unit_price_is_fallback: boolean;

    // --- 支保工の階高区分（2026-08-03 段階3-2）---
    /** 階高区分のコード（"H3500" / "H4500" / "H4500OVER"）。未設定・非コア行は null */
    support_height_band: string | null;
    /** 表示ラベル（"階高3.5〜4.5m"）。未設定・非コア行は空文字 */
    support_height_band_label: string;
    /** その階の階高（m）。未設定は null */
    support_height_m: number | null;
    /**
     * 階に階高が入っていない＝**支保工の階高区分が単価に効いていない**。
     * 単価未設定とは別の警告（直し方が違う: 階の設定に階高を入れる）。
     * 区分を推測で埋めることはしないので、この旗が立った行は
     * 階高を問わない単価で計上されている
     */
    support_height_missing: boolean;

    // --- 人による上書き（2026-08-03 段階3-3）---
    /** この行の数量を人が直接編集できるか（いまは補助項目のみ true） */
    editable: boolean;
    /** 編集対象の種別。"auxiliary" = 補助項目 */
    edit_kind: string | null;
    /** 編集APIのキー（補助項目名）。PUT /projects/{id}/auxiliary-items/{edit_key} */
    edit_key: string | null;
    /** 自動算出値。上書きされていても消えない（元がいくらだったかを残す） */
    auto_quantity: number | null;
    auto_basis: string | null;
    /** quantity が人の上書き値か（false なら自動算出値） */
    is_overridden: boolean;
    override_reason: string | null;
    overridden_by_name: string | null;
    overridden_at: string | null;
    /** 自動算出値が仮（係数が暫定1.0・ヒアリング未回答）であることの明示 */
    provisional: boolean;
    provisional_note: string | null;
    /** 出力Excelの備考欄と同じ文言（画面と紙で説明を食い違わせない） */
    remark: string;

    // --- 労務費（2026-08-03 段階3-5）---
    /** 材工共単価のうち労務費が占める割合。**未設定は null**（0 ではない） */
    labor_ratio: number | null;
    /** この行の労務費（金額 × 労務比率）。比率が未設定なら null＝0 円と書かない */
    labor_cost: number | null;
    /** 金額は出るのに労務比率が入っていない＝法定福利費の課税標準が欠ける */
    labor_ratio_missing: boolean;
    /**
     * 労務比率を入れる先の item_key（＝単価が実際に当たった行）。
     * 比率は単価と違い **フォールバックしない** ので、「（部位共通）に入れれば全部に効く」
     * は成り立たない。どの行に入れれば直るかをここで名指しする（未設定行の直し方）。
     * 単価そのものが未登録なら null（先に単価を入れる必要がある）。
     */
    labor_ratio_key: string | null;

    // --- 歩掛（2026-08-12 G-3 訂正3）---
    /**
     * この行の歩掛（人日/単位）。**未設定は null**。
     * 制度（国交省）が労務費の基本の算出式としているのは
     * 「技能者の労務の単価 × 歩掛 × 作業量」で、labor_ratio 方式は制度の形ではない。
     */
    productivity: number | null;
    /** 延べ人工（＝歩掛 × 数量）。単価が未設定の行でも出る（人工は単価に左右されない） */
    man_days: number | null;
    /** どちらの式で労務費を出したか。null は出せていない行 */
    labor_basis: 'productivity' | 'ratio' | null;
    /** 歩掛はあるが労務単価（円/人日）が未設定＝組織で1行入れれば全行直る */
    labor_unit_price_missing: boolean;
    /** 歩掛を採ったため労務比率を使わなかった行（黙って無視しない） */
    labor_ratio_ignored: boolean;
    /** 労務費を算出できた行か（法定福利費を出せるかの判定に使う） */
    labor_computable: boolean;
}

export interface BreakdownSection {
    key: string;
    title: string;
    rows: BreakdownRow[];
    subtotal: number | null;
    subtotal_unit: string | null;
    unit_price_missing_count: number;
    /** 階高未設定の行数（コア型枠のみ。他セクションは 0・2026-08-03 段階3-2） */
    support_height_missing_count?: number;
    /** 労務比率が未設定の行数（2026-08-03 段階3-5） */
    labor_ratio_missing_count?: number;
    /** 労務費の小計。1行も算出できていなければ null（0 と書かない） */
    labor_subtotal?: number | null;
    /** 歩掛はあるが労務単価が未設定の行数（2026-08-12 G-3・労務比率とは別勘定） */
    labor_unit_price_missing_count?: number;
    /** 延べ人工の小計（人日）。1行も歩掛が入っていなければ null */
    man_days_subtotal?: number | null;
}

export interface BottomFormwork {
    version: 1;
    source: 'geometry_b' | 'formula_a';
    basis: 'physical_before_safety_factor';
    gross_area_m2: number;
    contact_deduction_m2: number;
    opening_deduction_m2: number;
    excluded_area_m2: number;
    net_area_m2: number | null;
    status: 'complete' | 'excluded' | 'unavailable';
    reason_codes: string[];
    calculation_run: string;
}

export interface BottomFormworkRow {
    member_id: string;
    member_name: string;
    member_type: string;
    floor_id: string;
    floor_name: string;
    bottom_formwork: BottomFormwork;
    /** 拾う工区（inside・straddle・unplaced。工区の決めごとが無い案件は無し） */
    work_zone?: string | null;
    /** 境をまたぐ部材の、拾う工区の側の底受け面積（合計に入れる値） */
    zone_net_area_m2?: number | null;
}

export interface BottomFormworkSummary {
    known_area_m2: number;
    total_area_m2: number | null;
    unavailable_count: number;
    member_count: number;
}

export interface BottomFormworkResponse {
    project_id: string;
    rows: BottomFormworkRow[];
    summary: BottomFormworkSummary;
    by_floor: (BottomFormworkSummary & { floor_id: string; floor_name: string })[];
    stale_warning: { message_ja?: string; reason_ja?: string } | null;
    drawing_coverage?: DrawingCoverageCompletion;
    /** 拾う工区の扱い（工区の決めごとが無い案件は無し） */
    work_zone?: { selected?: string | null; selected_label?: string; answered?: boolean;
        outside_count?: number; errors?: string[] } | null;
}

export const bottomFormworkApi = {
    get: async (projectId: string): Promise<BottomFormworkResponse> => {
        const res = await api.get<BottomFormworkResponse>(`/api/projects/${projectId}/quantities/bottom-formwork`);
        return res.data;
    },
};

/** 型枠の区分ごとの合計（内訳の行から畳んだもの・2026-11-11） */
export interface BreakdownClassTotal {
    code: string;
    name: string;
    total: TotalKind;
    formwork_area: number;
    /** その区分に面積が入っている部材の数 */
    count: number;
}

/** 面ごとの区分で行を分けた時の、分けられなかった部材の数など */
export interface BreakdownFaceClasses {
    /** 底面の分を底面の区分の行へ分けた部材の数 */
    split_members: number;
    /** 底面の面積が分からず、分けずに側面の区分へ入れた部材の数 */
    unsplit_members: number;
    unsplit_member_ids: string[];
    /** 通り芯の範囲を判定できず、決まりを当てていない部材の数 */
    undecided_rule_members: number;
    /** 帳票の前書きに印字する文（区分の一覧と決まり） */
    notes: string[];
}

export const breakdownApi = {
    rows: async (projectId: string) => {
        const res = await api.get(`/api/projects/${projectId}/export/internal-breakdown/rows`);
        return res.data as {
            sections: BreakdownSection[];
            total_formwork: number;
            // --- 型枠の区分ごとの合計（面ごとの区分・2026-11-11）---
            /** 区分ごとの合計。「別の行にする」区分を使っていない案件でも入る */
            by_class?: BreakdownClassTotal[];
            /** 「別の行にする」区分だけ。使っていない案件では空＝画面は今までと同じ */
            separate_classes?: BreakdownClassTotal[];
            /** 在来型枠の合計（＝全体 − 別の行にする区分 − 特殊型枠）。どちらも無い案件では total_formwork と同じ */
            conventional_total?: number;
            /** 特殊型枠（溝・釜場など。内訳書では別の節）の合計。
             *  在来型枠の合計 ＋ 別の行にする区分 ＋ これ ＝ total_formwork */
            special_total?: number;
            face_classes?: BreakdownFaceClasses | null;
            unit_price_missing_count: number;
            /** 階高未設定の行数（単価未設定とは別勘定＝直し方が違う） */
            support_height_missing_count: number;
            /** いまの階高区分の刻み（暫定値）。文言はサーバが持つ＝設定を変えると追随する */
            support_height_bands_note: string;
            /** 労務比率が未設定の行数（2026-08-03 段階3-5）。単価未設定とは別勘定 */
            labor_ratio_missing_count: number;
            /** 比率を入れるべき item_key の一覧（重複なし）。比率はフォールバックしない */
            labor_ratio_missing_keys: string[];
            /** 上を1文にしたもの（Excel の注記と同じ文言。画面と紙で直し方を食い違わせない） */
            labor_ratio_hint: string;
            /** 労務費合計（法定福利費の課税標準）。算出できなければ null */
            labor_total: number | null;
            // --- 歩掛（2026-08-12 G-3 訂正3）---
            /** 労務単価（円/人日）。未設定なら null＝歩掛のある行の労務費が出ない */
            labor_unit_price: number | null;
            /** 歩掛はあるが労務単価が未設定の行数。労務比率未設定とは別勘定 */
            labor_unit_price_missing_count: number;
            /** その直し方（文言はサーバが持つ＝Excel と食い違わせない） */
            labor_unit_price_hint: string;
            /** 延べ人工の合計（人日）。歩掛が1行も無ければ null */
            man_days_total: number | null;
            /** どちらの式で出したかの行数（混在は入力の途中で普通に起きる） */
            labor_basis_counts: {
                productivity: number;
                ratio: number;
                ratio_ignored: number;
            };
            /** 労務費が出せず法定福利費を計上できない状態か */
            legal_welfare_blocked: boolean;
            /** その理由・直し方（文言はサーバが持つ＝Excel と食い違わせない） */
            legal_welfare_note: string;
            /** 安全衛生経費の案内（2026-08-12 G-3）。率は内訳書Excelで入力する */
            safety_cost_note?: string;
            /** 保存されている数量が現在の入力より古い可能性（null＝古くない・2026-08-03 段階4）。
             *  帳票側に警告が1件も無く、古い案件でも内訳書が無警告で出せた欠陥の是正 */
            stale_warning: {
                stale: boolean;
                reason_ja?: string;
                message_ja?: string;
            } | null;
        };
    },
};

// 型枠の区分（面ごと）の一覧と決まり（2026-11-11）
// 区分は面積を変えない。採用済みの面積を、内訳のどの行へ入れるかだけを決める。
// 効く順: 部材ごとの指定（members.side_class / bottom_class）＞ 決まり（上から順に、最初に当てはまったもの）＞ 既定。
// 一覧と決まりを書く入口はここだけ（PUT /api/projects/{id} の settings からは書けない）
/** 合計の扱い。conventional＝在来型枠の合計に入れる／separate＝別の行にする */
export type TotalKind = 'conventional' | 'separate';
export type FaceClassFace = 'side' | 'bottom';

/** 区分 1 つ（コード・名前・合計の扱い）。PUT で送るのはこの形 */
export interface FaceClassDefinition {
    /** 足した区分は /^[A-Z][A-Z0-9_]{1,31}$/。最初からある 2 つは NORMAL / EXPOSED */
    code: string;
    name: string;
    total: TotalKind;
}

/** 一覧の 1 行。使われ方（部材の指定・決まり）の数つき */
export interface FaceClassEntry extends FaceClassDefinition {
    /** 最初からある区分（普通型枠・打放型枠）。消せない・変えられない */
    builtin: boolean;
    /** 部材の指定でこの区分を使っている数。trashed は、外した（復元できる）部材が使っている数
     *  （side・bottom には数えない）。3 つのどれかが 1 以上なら、一覧から消せない */
    members: { side: number; bottom: number; trashed: number };
    rules: number;
}

/** 保存してある決まり 1 つの効き方（部材の数） */
export interface FaceClassRuleEffect {
    /** この決まりで区分が決まる部材の数（部材ごとの指定がある面・上の決まりが当たった部材は数えない） */
    decides: number;
    /** 通り芯の範囲を判定できず、この決まりを当てていない部材の数 */
    undecided: number;
}

/** まとめて指定する決まり。指定しなかった条件は「どれでも」 */
export interface FaceClassRule {
    /** /^[A-Za-z0-9_-]{1,40}$/・重ならない */
    id: string;
    face: FaceClassFace;
    /** 区分のコード */
    class: string;
    /** 階の ID（省くとすべての階） */
    floors?: string[];
    /** 部材の種類のコード（'SLB'・'GIR' など。省くとすべて） */
    types?: string[];
    /** 符号（省くとすべて） */
    names?: string[];
    /** 通り芯の名前 2 つ（ここから・ここまで）。部材の中心がその間（両端を含む）にあること */
    grid?: { x?: [string, string]; y?: [string, string] };
    note?: string;
}

/** 断面リストの備考から出した候補。採用して保存するまで何も変わらない */
export interface FaceClassSuggestion {
    class: string;
    face: FaceClassFace;
    member_type: string;
    names: string[];
    remarks: string[];
}

export interface FaceClassesResponse {
    /** 保存されている一覧と決まりの版（中身が変われば必ず変わる）。保存の時に expected_revision として送り返す */
    revision: string;
    /** 最初からある 2 つが先頭 */
    classes: FaceClassEntry[];
    /** よく使う区分のうち、まだ足していないもの */
    presets: FaceClassDefinition[];
    /** 決まりの floors には、案件にもう無い階の ID が残っていることがある（階を消した時）。そのまま保存すると 422 */
    rules: FaceClassRule[];
    /** 保存してある決まりごとの効き方（決まりの id → 部材の数）。編集中の決まりの数ではない */
    rule_effects: Record<string, FaceClassRuleEffect>;
    floors: { id: string; name: string; elevation: number | null }[];
    grid_labels: { X: string[]; Y: string[] };
    member_types: string[];
    suggestions: FaceClassSuggestion[];
    preset_by_code: Record<string, FaceClassDefinition>;
}

/** 足した区分の一覧と決まり（まとめて置き換える）。最初からある 2 つは送らない */
export interface FaceClassesBody {
    classes: FaceClassDefinition[];
    rules: FaceClassRule[];
    /** 読んだ時点の版（GET・PUT の応答の revision）。ほかの画面が先に保存していると 409 で断られる */
    expected_revision: string;
}

export const faceClassesApi = {
    get: async (projectId: string): Promise<FaceClassesResponse> =>
        (await api.get<FaceClassesResponse>(`/api/projects/${projectId}/face-classes`)).data,
    /**
     * 検査で断られた時は 422 と日本語の理由が返る（使われている区分は消せない、など）。
     * ほかの画面が先に保存していた時は 409 と {"error": {"code": "FACE_CLASSES_CHANGED", …}} が返る
     * （承認済みの案件の 409 は code が CONFLICT）
     */
    put: async (projectId: string, body: FaceClassesBody): Promise<FaceClassesResponse> =>
        (await api.put<FaceClassesResponse>(`/api/projects/${projectId}/face-classes`, body)).data,
};

// 壁の質問（C4・2026-11-21）。区間（階・壁の通り・両端の通り）ごとに、壁の種類と腰壁・垂壁の高さを人が答える
/** 壁の種類: 全高・腰壁・垂壁・腰壁と垂壁 */
export type WallAnswerKind = 'full' | 'koshi' | 'tare' | 'koshi_tare';
/** 腰壁の測り始め: その階の FL・壁の下端 */
export type WallKoshiFrom = 'floor' | 'bottom';
export interface WallAnswerShape {
    kind: WallAnswerKind;
    koshi_mm?: number | null;
    tare_mm?: number | null;
    koshi_from?: WallKoshiFrom | null;
    /** 壁の厚さ（mm・任意。伏図に帯が無い区間・厚さが決められない区間で使う。入れると帯の厚さより優先） */
    thickness_mm?: number | null;
    /** 一部だけの壁の長さ（mm・任意。端の柱の面から〈柱が無い端は通り芯から〉測る。無ければ区間いっぱい） */
    length_mm?: number | null;
    /** 一部だけの壁が始まる端（区間の端の通りの名前・任意） */
    range_from?: string | null;
    /** その端からの空き（mm・任意・既定 0） */
    offset_mm?: number | null;
}
/** 保存した人の答え（誰が・いつ） */
export interface WallSavedAnswer extends WallAnswerShape {
    reason?: string;
    by?: string;
    at?: string;
}
/** 区間の今の状態（サーバーの `wall_questions.STATES`） */
export type WallQuestionState =
    'unanswered' | 'will_build' | 'built' | 'ask' | 'covered' | 'unmatched' | 'stale' | 'held';
export interface WallQuestionRow {
    /** 区間の鍵（階 id・壁の通り・両端の通り） */
    key: string;
    floor_id: string;
    floor_name: string | null;
    line: string;
    start: string;
    end: string;
    /** 行の出どころ: band（伏図の壁の帯）・elevation（軸組図の読み）・answer（保存した答え） */
    sources: Array<'band' | 'elevation' | 'answer'>;
    answer: WallSavedAnswer | null;
    /** 推奨の答え＝軸組図の下書き（読取の候補・未確認。人が受けるまで答えにも計算にも入らない） */
    recommended: WallAnswerShape | null;
    recommended_from: { drawing_id: string; pages: number[] } | null;
    /** 推奨にならなかった理由 */
    recommended_ask: { code: string; reason: string } | null;
    /** 人の答えと推奨が違う（人の答えを優先する） */
    differs: boolean;
    state: WallQuestionState;
    state_code: string | null;
    state_reason: string | null;
}
export interface WallQuestions {
    rows: WallQuestionRow[];
    summary: {
        rows: number; answered: number; recommended: number; differs: number;
        by_state: Record<WallQuestionState, number>;
        elevation_pages: number; pending_drawings: number;
    };
    /** 軸組図の階の名前が案件の階に当たらず、行にしなかった区間（no_floor・many_floors） */
    unmapped_floors: Array<{ name: string; why: string; sections: number }>;
}
/** 1 区間の答え。kind が null なら答えを外す */
export interface WallAnswerItem {
    floor_id: string;
    line: string;
    start: string;
    end: string;
    kind: WallAnswerKind | null;
    koshi_mm?: number | null;
    tare_mm?: number | null;
    koshi_from?: WallKoshiFrom | null;
    thickness_mm?: number | null;
    length_mm?: number | null;
    range_from?: string | null;
    offset_mm?: number | null;
    reason?: string;
}
/** 1 回に送れる答えの数（サーバーの WallAnswersBody と同じ） */
export const WALL_ANSWERS_PER_REQUEST = 200;
export const wallAnswersApi = {
    /** 聞く区間の表（読むだけ。承認済みの案件も読める） */
    questions: async (projectId: string): Promise<WallQuestions> =>
        (await api.get<WallQuestions>(`/api/projects/${projectId}/wall-questions`)).data,
    /**
     * 区間の答えを保存する。答えが変わると要再計算になる。形の誤りは 422 と日本語の理由、
     * 承認済みの案件は 409（code CONFLICT）
     */
    put: async (projectId: string, answers: WallAnswerItem[]): Promise<{ answers: Record<string, WallSavedAnswer>; changed: string[] }> =>
        (await api.put(`/api/projects/${projectId}/wall-answers`, { answers })).data,
};

// 質問の一覧（C4・2026-11-22）。今ある入口（積算準備・確定前の確認・見張り・壁の質問・頁の確かめ）の結果に、
// 聞く順の 7 段と段 5 の部材の順を付けて並べた物（読むだけ。新しい判定はしない）
export type QuestionState = 'open' | 'default' | 'done' | 'info';
export type QuestionTarget =
    | 'calculation_settings' | 'watch' | 'wall_questions' | 'reading_review' | 'readiness' | 'import_wizard'
    | 'calculate' | 'approval' | 'drawing_coverage' | 'floor_settings' | 'work_zone';
export interface QuestionRow {
    id: string;
    stage: number;
    stage_title: string;
    member: string | null;
    member_title: string | null;
    source: 'work_zone' | 'settings' | 'floors' | 'readiness' | 'scope' | 'watch' | 'walls' | 'coverage' | 'reading'
        | 'approval';
    key: string;
    title: string;
    detail: string | null;
    count: number | null;
    state: QuestionState;
    /** 推奨の答え（無ければ null＝画面は「推奨なし」） */
    recommended: string | null;
    target: QuestionTarget | null;
    target_key: string | null;
    level: string | null;
    low_m2: number | null;
    high_m2: number | null;
}
export interface QuestionList {
    version: number;
    stages: Array<{ stage: number; title: string; total: number; open: number }>;
    questions: QuestionRow[];
    summary: { total: number; open: number; open_without_recommended: number; first_open_stage: number | null };
    /** 段の表に無い見張りの種類（段 5「そのほか」に置いた） */
    unmapped_kinds: string[];
    /** 読めなかった入口（ほかの行は出している） */
    failed_sources: Array<{ source: string; label_ja: string; error: string }>;
}
export const questionListApi = {
    get: async (projectId: string): Promise<QuestionList> =>
        (await api.get<QuestionList>(`/api/projects/${projectId}/questions`)).data,
};

// 工区（施工の範囲・板 T-K0・決定 24・2026-11-29）。境の通り芯と、工区ごとの側の通り芯・拾う工区・境をまたぐ部材の扱い。
// 決めごとは案件の現場の決めごと（鍵 work_zone）に残る。拾う工区を選ぶと、画面と帳票の合計が範囲だけになる（計算し直さない）
export type WorkZoneAxis = 'X' | 'Y';
export interface WorkZoneSide { name: string; toward: string }
export interface WorkZoneSpec {
    axis: WorkZoneAxis;
    grid: string;
    zones: [WorkZoneSide, WorkZoneSide];
    /** 拾う工区の名前か 'both' */
    selected: string;
    straddle: string;
}
export interface WorkZoneSubtotal {
    name: string; area_m2: number; volume_m3: number; members: number; inside_members: number;
    share_area_m2: number; provisional_area_m2: number;
}
export interface WorkZoneSplit {
    both: { area_m2: number; volume_m3: number; members: number };
    zones: WorkZoneSubtotal[];
    straddle: { members: number; area_m2: number; volume_m3: number };
    unplaced: { members: number; area_m2: number; volume_m3: number; reasons: Record<string, number> };
    sum_minus_both_m2: number;
    selected: string;
    selected_area_m2: number;
    selected_settled: boolean;
}
export interface WorkZoneReport {
    /** 工区の決めごとがある（無い＝工区を分けない現場） */
    configured: boolean;
    spec: WorkZoneSpec | Record<string, unknown> | null;
    /** 決めごとが読めない理由（読めない時は合計を両方のままにしている） */
    errors: string[];
    split: WorkZoneSplit | null;
    /** 人が画面で答えた（無い＝読みや既定のまま。質問の一覧で「答えが要る」） */
    answered: boolean;
    texts: { question: string; selected: string; straddle: string } | null;
    /** AI が工区の図から読んだ仮の境の出どころ（人が答えるまで。無ければ null） */
    source?: string | null;
    total_formwork_area?: number | null;
}
export interface WorkZoneBody extends Omit<WorkZoneSpec, 'straddle'> { straddle?: string; reason?: string }
export const workZonesApi = {
    get: async (projectId: string): Promise<WorkZoneReport> =>
        (await api.get<WorkZoneReport>(`/api/projects/${projectId}/work-zones`)).data,
    /** 形の誤りは 422 と日本語の理由（「／」区切り）。承認済みの案件は 409 */
    put: async (projectId: string, body: WorkZoneBody): Promise<WorkZoneReport> =>
        (await api.put<WorkZoneReport>(`/api/projects/${projectId}/work-zones`, body)).data,
};

// 補助項目の上書き API（2026-08-03 段階3-3）
// 自動算出値（係数は暫定1.0）を人が理由付きで直せるようにする。
// 上書きは別テーブルに保存され、再計算しても消えない。
export const auxiliaryItemsApi = {
    /** 数量を上書きする。reason は必須（空文字はサーバが 400 で弾く） */
    setOverride: async (projectId: string, itemName: string,
                        quantity: number, reason: string) => {
        const res = await api.put(
            `/api/projects/${projectId}/auxiliary-items/${encodeURIComponent(itemName)}`,
            { quantity, reason });
        return res.data;
    },
    /** 上書きを解除して自動算出値へ戻す */
    clearOverride: async (projectId: string, itemName: string) => {
        const res = await api.delete(
            `/api/projects/${projectId}/auxiliary-items/${encodeURIComponent(itemName)}`);
        return res.data;
    },
};

// 実績照合 API（2026-07-29 フェーズ3-1）
// 共有 api インスタンス経由＝401 の自動リフレッシュが効く
// （素の axios 直呼びはトークン期限切れで作業中に強制ログアウトになる）
export const accuracyApi = {
    get: async (projectId: string) => {
        const res = await api.get(`/api/projects/${projectId}/accuracy-check`);
        return res.data;
    },
    put: async (projectId: string, actuals: Record<string, number | null>) => {
        const res = await api.put(`/api/projects/${projectId}/accuracy-check`, { actuals });
        return res.data;
    },
};

export interface ScheduleReviewItem {
    id: string;
    name: string;
    floor: string;
    page: number | null;
    scope: string | null;
    symbol: string | null;
    schedule_page: number | null;
    current: { type: string; width: number | null; depth: number | null; height: number | null };
    changes: Partial<ScheduleReviewItem['current']>;
    status: 'candidate' | 'protected' | 'missing' | 'conflict' | 'steel';
    message: string;
    token: string | null;
}

export interface ScheduleReview {
    can_apply: boolean;
    items: ScheduleReviewItem[];
}

// 部材符号表 API（2026-07-28 フェーズ1-2: AI 2段階読み取りの第1段）
export const schedulesApi = {
    // floorScope: この断面リストが適用される階（'2F' 等）。未指定は '共通'＝全階のフォールバック。
    // 実図面の柱リストは同一符号C1が階ごとに違う断面を持つ（段階2-3）
    importSchedule: async (projectId: string, file: File, page: number = 1,
                           floorScope?: string | null, selection?: JwwSelection) => {
        const formData = new FormData();
        if (selection) formData.append('jww_selection', JSON.stringify(selection));
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/import/schedule`, formData, {
            params: floorScope ? { page, floor_scope: floorScope } : { page },
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 120000,  // Gemini 読み取りは数十秒かかる
        });
        return res.data;
    },
    list: async (projectId: string) => {
        const res = await api.get(`/api/projects/${projectId}/schedules`);
        return res.data;
    },
    review: async (projectId: string) => {
        const res = await api.get<ScheduleReview>(`/api/projects/${projectId}/schedules/review`);
        return res.data;
    },
    applyReview: async (projectId: string, selected: Record<string, string>) => {
        const res = await api.post<{ applied: number; needs_recalculation: boolean }>(
            `/api/projects/${projectId}/schedules/review`, { selected },
        );
        return res.data;
    },
    update: async (projectId: string, scheduleId: string, data: {
        member_type?: string; width_mm?: number; depth_mm?: number;
        remarks?: string; floor_scope?: string; expected_updated_at?: string;
    }) => {
        const res = await api.put(`/api/projects/${projectId}/schedules/${scheduleId}`, data);
        return res.data;
    },
    // 階を間違えて読ませた行を人が消すための経路（段階2-3 是正）。
    // 階別断面は (階, 符号) が鍵なので、誤った階の行は読み直しても上書きされずに残り、
    // 「その階 → 共通」の優先順位で誤った断面が最優先で採用されてしまう。
    // 消す手段が製品UIに無いと、数量が黙って狂ったまま直せない。
    remove: async (projectId: string, scheduleId: string) => {
        const res = await api.delete(`/api/projects/${projectId}/schedules/${scheduleId}`);
        return res.data;
    },
    // S8: 手動一括追加（表からの貼り付け投入）。全件成功か全件拒否（409に行番号）
    bulkCreateManual: async (projectId: string, rows: {
        symbol: string; member_type: string; width_mm?: number;
        depth_mm?: number; height_mm?: number; remarks?: string;
        floor_scope?: string;
    }[]) => {
        const res = await api.post(`/api/projects/${projectId}/schedules/bulk`, rows);
        return res.data as { message: string; created: number };
    },
};

// Floors API（2026-07-28 フェーズ1-1: RC多層階の入力を可能にする）
// 階高（story_height・2026-08-03 段階3-2）。支保工の階高区分の単価を引くのに使う。
// **null は「未入力に戻す」**、キーごと省略は「変えない」。この2つを潰すと
// 一度入れた階高を消せなくなり、間違った階高のまま単価が当たり続ける
// （backend/src/api/floors.py の update_floor が model_fields_set で区別している）
export const floorsApi = {
    create: async (projectId: string, data: { name: string; elevation: number; story_height?: number | null }) => {
        const res = await api.post(`/api/projects/${projectId}/floors`, data);
        return res.data;
    },
    duplicate: async (floorId: string, data: { name: string; elevation: number; story_height?: number | null }) => {
        const res = await api.post(`/api/floors/${floorId}/duplicate`, data);
        return res.data;
    },
    update: async (floorId: string, data: {
        name?: string; elevation?: number; story_height?: number | null; only_if_story_height_unset?: boolean;
    }) => {
        const res = await api.patch(`/api/floors/${floorId}`, data);
        return res.data;
    },
    remove: async (floorId: string) => {
        const res = await api.delete(`/api/floors/${floorId}`);
        return res.data;
    },
};

// Members API
export type DrawingCoveragePageStatus = 'pending' | 'reviewed' | 'excluded' | 'failed';
export type DrawingCoverageReviewState = 'none' | 'legacy' | 'stale' | 'current';

export interface DrawingCoverageSummary {
    total_page_count: number;
    reviewed_page_count: number;
    excluded_page_count: number;
    pending_page_count: number;
    failed_page_count: number;
    unresolved_page_count: number;
}

export interface DrawingCoverageCompletion extends DrawingCoverageSummary {
    status: 'complete' | 'partial';
    review_state: DrawingCoverageReviewState;
    issues: string[];
}

export interface DrawingCoveragePageReview {
    drawing_id: string;
    page: number;
    status: DrawingCoveragePageStatus;
    note: string;
}

export interface DrawingCoverageReviewRequest {
    fingerprint: string;
    checked: boolean;
    note: string;
    pages: DrawingCoveragePageReview[];
}

export interface DrawingCoverage {
    version: 2;
    fingerprint: string;
    required: boolean;
    is_confirmed: boolean;
    review_state: DrawingCoverageReviewState;
    summary: DrawingCoverageSummary;
    issues: string[];
    pages: (DrawingCoveragePageReview & {
        filename: string;
        member_count: number;
        content_sha256: string | null;
        classification_role: string | null;
        classification_failed: boolean;
    })[];
    possible_duplicates: string[][];
    unassigned_count: number;
    review: { note: string } | null;
}

export interface MemberPatchBody {
    changes: Record<string, unknown>;
    expected: Record<string, unknown>;
    confirm_input?: boolean;
    expected_input_fingerprint?: string | null;
    /** 保存済み入力に対する項目別根拠。入力変更と同じ要求には含めない。 */
    evidence_resolutions?: MemberEvidenceResolution[];
}

export interface MemberBatchItem extends MemberPatchBody {
    member_id: string;
}

export interface MemberBatchResponse {
    members: Member[];
    updated_count: number;
    no_change_count: number;
}

export interface MemberBulkUpdateResponse {
    message: string;
    updated_count: number;
    skipped_count: number;
    updated_fields: string[];
}

export interface AiStatus {
    available: boolean;
    reason: 'valid' | 'not_configured' | 'expired' | 'invalid_expiry';
    message: string;
    source: 'organization' | 'environment' | 'none';
    expires_at: string | null;
    expires_soon: boolean;
}

export const aiStatusApi = {
    get: async () => (await api.get<AiStatus>('/api/ai/status')).data,
};

export interface ReadingOverlay {
    x_scale: number;
    x_offset: number;
    y_scale: number;
    y_offset: number;
    source: 'grid_labels' | 'members';
}

/**
 * 部材になっていない理由。
 * NOT_READ＝符号表にある符号なのに近くに同じ符号の部材が無い／NOT_IN_SCHEDULE＝符号表に無い符号／
 * STEEL＝符号表で鉄骨の部材（型枠の対象外。既定で分けて出す）
 */
export type MissingSymbolReason = 'NOT_READ' | 'NOT_IN_SCHEDULE' | 'STEEL';

/** 図面に符号があるのに部材になっていない符号（1 か所） */
export interface MissingSymbol {
    /** 図面どおりの書き方（大文字・小文字もそのまま） */
    symbol: string;
    /** 部材として足す時の、種類の候補 */
    type: string;
    /** 種類の候補の出どころ（schedule＝符号表／prefix＝符号の頭文字／sample＝同じ符号の部材）。決められなかった時は null */
    type_source: 'schedule' | 'prefix' | 'sample' | null;
    /** 部材の座標での位置（m） */
    x: number;
    y: number;
    /** 図面の頁の上の範囲 [左, 上, 右, 下]（頁に対する割合） */
    bbox_2d: number[];
    /** 図面の頁の上の位置（頁に対する割合）。1 か所だけ対象外にする時は、この値を送る */
    page_x: number;
    page_y: number;
    /** 同じ符号の部材（寸法の見本）。無ければ null */
    sample_member_id: string | null;
    /** 別の取込元にある、近くの同符号。位置が似ていても別の図の原点は同じとは限らない */
    other_source_member_ids?: string[];
    reason: MissingSymbolReason;
    /** 理由の文（日本語。サーバーが持つ） */
    reason_text: string;
    /** 符号表でのこの符号の種類（無ければ空） */
    schedule_types: string[];
}

/** 人が「対象外にする」と決めた符号（1 か所）。同じ印（dismissed_id）が複数の位置に当たることがある */
export interface DismissedSymbol extends MissingSymbol {
    dismissed_id: string;
    /** label＝その 1 か所だけ／symbol＝この階の同じ符号をまとめて（対象外にした時に一覧にあった位置） */
    dismissed_scope: 'label' | 'symbol';
    dismissed_reason: string;
    dismissed_at: string | null;
}

export interface MissingSymbolSummary {
    by_reason: Record<MissingSymbolReason, number>;
    /** 人が決める必要がある数（鉄骨を除く） */
    needs_decision: number;
    dismissed: number;
    /**
     * 調べられたか（図面の頁の文字があり、図面と部材の位置を対応付けられて、部材がある時だけ true）。
     * false の時の 0 件は「部材になっていない符号が無い」ではなく「調べられなかった」（0 件と見せない）
     */
    checked?: boolean;
}

/** 同じ図面・ページでも読取範囲ごとに取込元を分ける */
export interface ReviewSource {
    id: string;
    drawing_id: string | null;
    filename: string | null;
    page: number | null;
    regions: number[][];
    region_count: number;
    member_ids: string[];
    moved_count: number;
}

export interface ReviewOverlap {
    member_ids: string[];
    reason: string;
    basis: 'model' | 'drawing';
}

export interface ReadingReviewData {
    sources?: ReviewSource[];
    source_id?: string | null;
    source_sha256?: string | null;
    candidates_sha256?: string;
    check_note?: string | null;
    /** 階全体。旧版で応答に含まれない場合は未照合として扱う */
    overlaps?: ReviewOverlap[];
    drawing: { id: string; page: number; image_url: string } | null;
    overlay: ReadingOverlay | null;
    quantity_basis: string;
    flags: Record<string, { code: string; severity: 'error' | 'warn' | 'info'; message: string; field: string | null }[]>;
    /** 部材になっていない符号のうち、まだ決めていないもの（鉄骨を含む） */
    missing_symbols: MissingSymbol[];
    /** 人が対象外にした符号（理由つき。戻せる） */
    dismissed_symbols?: DismissedSymbol[];
    missing_summary?: MissingSymbolSummary;
    /** 理由の種類 →「対象外にする」の理由の既定の文 */
    dismiss_reasons?: Partial<Record<MissingSymbolReason, string>>;
    page_member_ids: string[];
    /** 「AI で試す範囲を選ぶ」を使える環境か。使えない環境では出さない */
    local_trial_available?: boolean;
}

/** 部材になっていない符号を「対象外にする」本文。理由は必須（空は 422） */
export interface DismissSymbolBody {
    source_id?: string;
    source_sha256?: string;
    candidates_sha256?: string;
    symbol: string;
    reason: string;
    /** true＝選んだ取込元の同じ符号をまとめて対象外にする（page_x・page_y は要らない） */
    all_same_symbol?: boolean;
    /** 1 か所だけの時は、その項目の page_x・page_y */
    page_x?: number;
    page_y?: number;
}

export type TrialRegion = [number, number, number, number];
export interface LocalTrialPreviewRequest {
    mode: 'small' | 'medium' | 'large';
    drawing_id: string;
    page: number;
    source_sha256: string;
    regions: TrialRegion[];
    selection_id: string;
}
export interface LocalTrialPreview extends LocalTrialPreviewRequest {
    profile: 'local_trial_preview_only';
    project_id: string;
    floor_id: string;
    planned_call_count: number;
    preview_digest: string;
    cost_status: 'unconfirmed';
    live_attempts_authorized: 0;
    approval_status: 'missing';
    snapshot_retained: false;
    render_geometry_verified: false;
}

/** 整合性検証のボタンの応答（backend/src/services/watches/integrity.py の integrity_summary） */
export interface IntegrityCheckItem {
    key: string;
    kind: string;
    title: string;
    evidence: string;
    state: string;
    resolved: boolean;
    handling: string;
    question: string;
}
export interface IntegrityCheckResult {
    items: IntegrityCheckItem[];
    /** 片付いていない疑いの数 */
    open: number;
    total: number;
    checks: { watch: string; label: string; target: string; result: string; detail: string }[];
    /** 流せなかった見張り（1 つでもあれば「正常」と言わない） */
    not_checked: { watch: string; label: string; error: string | null; skipped_by: string | null }[];
    cleared_old_marks: number;
}

export type LocalTrialPreparationStatus = 'prepared' | 'approved' | 'running' | 'review_ready' | 'revoked' | 'invalidated' | 'unknown' | 'failed';
export interface LocalTrialPreparationData extends LocalTrialPreviewRequest {
    id: string;
    project_id: string;
    floor_id: string;
    preview_digest: string;
    status: LocalTrialPreparationStatus;
    generation: number;
    contract_digest: string;
    expires_at: string;
    images: { index: number; width: number; height: number; sha256: string; image_url: string }[];
    planned_call_count: number;
    api_subtotal_upper_bound_usd: string;
    destination: string;
    models: string[];
    live_enabled: boolean;
    approval_status: 'missing' | 'approved' | 'revoked';
    result: Record<string, unknown> | null;
}

export const readingReviewApi = {
    get: async (floorId: string, sourceId?: string) =>
        (await api.get<ReadingReviewData>(`/api/floors/${floorId}/reading-review`, { params: { source_id: sourceId } })).data,
    /** 部材になっていない符号を、理由を付けて対象外にする（面積は変わらない）。今の一覧に無い符号・位置は 422 */
    dismissSymbol: async (floorId: string, body: DismissSymbolBody) =>
        (await api.post<{ dismissed: Record<string, unknown> }>(`/api/floors/${floorId}/reading-review/dismissed`, body)).data,
    /** 対象外の印を外して、一覧へ戻す。印が無ければ 404 */
    restoreSymbol: async (floorId: string, dismissedId: string) =>
        (await api.delete<{ restored: string }>(
            `/api/floors/${floorId}/reading-review/dismissed/${encodeURIComponent(dismissedId)}`)).data,
    previewTrial: async (floorId: string, request: LocalTrialPreviewRequest) =>
        (await api.post<LocalTrialPreview>(`/api/floors/${floorId}/local-trial-preview`, request)).data,
    prepareTrial: async (floorId: string, request: LocalTrialPreviewRequest & { preview_digest: string }) =>
        (await api.post<LocalTrialPreparationData>(`/api/floors/${floorId}/local-trial-preparations`, request)).data,
    getTrialPreparation: async (floorId: string, id: string) =>
        (await api.get<LocalTrialPreparationData>(`/api/floors/${floorId}/local-trial-preparations/${id}`)).data,
    approveTrial: async (floorId: string, id: string, request: { contract_digest: string; generation: number; api_subtotal_limit_usd: string; consent: true }) =>
        (await api.post<LocalTrialPreparationData>(`/api/floors/${floorId}/local-trial-preparations/${id}/approval`, request)).data,
    revokeTrial: async (floorId: string, id: string, request: { generation: number }) =>
        (await api.post<LocalTrialPreparationData>(`/api/floors/${floorId}/local-trial-preparations/${id}/revoke`, request)).data,
    executeTrial: async (floorId: string, id: string, request: { generation: number; contract_digest: string }) =>
        (await api.post<LocalTrialPreparationData>(`/api/floors/${floorId}/local-trial-preparations/${id}/execute`, request)).data,
};

export const membersApi = {
    list: (floorId: string) => api.get(`/api/floors/${floorId}/members`),
    create: (floorId: string, data: unknown) => api.post(`/api/floors/${floorId}/members`, data),
    get: (id: string) => api.get(`/api/members/${id}`),
    // 変えた項目と、その項目について画面が見ていた値だけを送る。画面から部材への PUT は使わない
    patch: (id: string, body: MemberPatchBody) => api.patch(`/api/members/${id}`, body),
    // 同じ階の複数部材を 1 回で保存する。全部か無か
    batchPatch: (floorId: string, items: MemberBatchItem[]) =>
        api.patch<MemberBatchResponse>(`/api/floors/${floorId}/members/batch`, { items }),
    delete: (id: string) => api.delete(`/api/members/${id}`),
    // 同じ階の部材へ同じ値をまとめて書く（底面型枠の扱い・型枠区分など）。
    // ロック中の部材は飛ばされ、その件数は skipped_count で返る
    bulkUpdate: async (floorId: string, memberIds: string[], updates: Record<string, unknown>) => {
        const res = await api.patch<MemberBulkUpdateResponse>(
            `/api/floors/${floorId}/members/bulk-update`, { member_ids: memberIds, updates });
        return res.data;
    },
    // Bulk Create Members
    bulkCreateMembers: async (floorId: string, members: unknown[], review?: {
        source_id: string; source_sha256: string; candidates_sha256: string;
    }) => {
        const res = await api.post(`/api/floors/${floorId}/members/bulk`, members, review ? { params: review } : undefined);
        return res.data;
    },
};

// Master Data API
export const masterDataApi = {
    get: () => api.get('/api/master-data'),
};

// S10: 走行中タスク（サーバの事実が正典。sessionStorage は速い経路にすぎない）
export interface ActiveTaskRow {
    id: string;
    name: string;
    kind: 'import' | 'import_batch' | 'classify' | 'calculation' | 'other';
    status: 'PENDING' | 'RUNNING';
    result: Record<string, unknown> | null;
    created_at: string;
}

// Calculation API
export const calculationApi = {
    get: (projectId: string, mode: 'standard' | 'net' | 'diff' = 'standard') =>
        api.get(`/api/projects/${projectId}/calculation`, { params: { mode } }),
    recalc: (projectId: string) => api.post(`/api/projects/${projectId}/calculation/recalc`),
    // S10: この案件の走行中タスク（別タブ・別ブラウザからの進捗復帰と中止到達）
    listActiveTasks: async (projectId: string) => {
        const res = await api.get<{ total: number; tasks: ActiveTaskRow[] }>(
            `/api/projects/${projectId}/tasks/active`);
        return res.data;
    },
    diff: (projectId: string) => api.get(`/api/projects/${projectId}/calculation`, { params: { mode: 'diff' } }),
    // Calculation (Alias to recalc)
    calculate: async (projectId: string) => {
        const res = await api.post(`/api/projects/${projectId}/calculation/recalc`);
        return res.data;
    },
    // Export URL Helper
    getExportUrl: (projectId: string, format: 'csv' | 'excel' | 'pdf') => {
        return `${API_URL}/api/projects/${projectId}/export/${format}`;
    },
    // 計算根拠報告書（元請提出用）。上の 'pdf' が返す積算結果レポートとは別文書で、
    // 部材別の採用値・その根拠・出所別内訳・承認情報を含むのはこちらだけ
    getAuditReportUrl: (projectId: string) => {
        return `${API_URL}/api/projects/${projectId}/export/audit-report`;
    },
    // SSE Stream - リアルタイム進捗配信
    streamCalculation: (
        projectId: string,
        callbacks: {
            onStart?: (data: { total_members: number; message: string }) => void;
            onProgress?: (data: { current: number; total: number; percent: number; member_name: string; member_type: string }) => void;
            onComplete?: (data: { message: string; result: unknown }) => void;
            onError?: (error: string) => void;
        }
    ): EventSource => {
        const eventSource = new EventSource(`/api/projects/${projectId}/calculation/stream`, {
            withCredentials: true
        });

        eventSource.addEventListener('start', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onStart?.(data);
        });

        eventSource.addEventListener('progress', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onProgress?.(data);
        });

        eventSource.addEventListener('complete', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onComplete?.(data);
            eventSource.close();
        });

        eventSource.addEventListener('error', () => {
            callbacks.onError?.('接続エラーが発生しました');
            eventSource.close();
        });

        return eventSource;
    },
};

// Spatial Calculation API (Strict 3D) - Async Task Pattern
export const spatialCalcApi = {
    // Start calculation - returns 202 with task_id
    startCalculation: async (projectId: string) => {
        const res = await api.post(`/api/projects/${projectId}/calculation/recalc`);
        return res.data; // { task_id: '...', message: '...' }
    },
    // Poll task status（AI取込・頁分類・積算タスク共通）
    getTaskStatus: async (taskId: string) => {
        // 状態確認の GET だけを有界にする。取込・AI 処理の実行時間は制限しない。
        const res = await api.get(`/api/spatial-calc/tasks/${taskId}`, { timeout: 15000 });
        return res.data;
    },
    // Cancel a running task (WS-C: celery revoke best-effort + status=cancelled)
    cancelTask: async (taskId: string) => {
        const res = await api.post(`/api/spatial-calc/tasks/${taskId}/cancel`);
        return res.data;
    },
    // Get Net Geometries (SFCGAL results)
    getNetGeometries: async (floorId: string) => {
        const res = await api.get(`/api/spatial-calc/floors/${floorId}/net-geometries`);
        return res.data;
    },
    // Nudge (Snap to Grid) - Sync
    applyNudge: async (projectId: string) => {
        const res = await api.post(`/api/spatial-calc/nudge`, null, {
            params: { project_id: projectId } // Use Query Param
        });
        return res.data; // { message: string, snapped_count: number }
    },
    // Validate Integrity - Sync
    // 見張り「つながり」「大梁・基礎梁の架かり方」の結果（2026-11-28・決定 15 の ④）
    validate: async (projectId: string): Promise<IntegrityCheckResult> => {
        const res = await api.post(`/api/spatial-calc/validate`, null, {
            params: { project_id: projectId } // Use Query Param
        });
        return res.data;
    },
};

// 旧 AI Analysis API（/api/analysis/upload・表示専用プロトタイプ）は
// 2026-06-11 パイプライン整理で撤去。AI 取込は projectsApi.importAI を使う

// Snapshots API
export const snapshotsApi = {
    list: (projectId: string) => api.get(`/api/projects/${projectId}/snapshots`),
    create: (projectId: string, data: { name: string; description?: string; data?: unknown }) =>
        api.post(`/api/projects/${projectId}/snapshots`, data),
    restore: (snapshotId: string) => api.post(`/api/snapshots/${snapshotId}/restore`),
};

// Audit API
export const auditApi = {
    getMemberAudit: async (memberId: string) => {
        const res = await api.get(`/api/audit/members/${memberId}`);
        return res.data;
    }
};

// Health API
export const healthApi = {
    // 503 は呼び出し側の「未接続」表示で伝える
    check: () => api.get('/api/health'),
};

// Grids API
export const gridsApi = {
    list: async (floorId: string) => {
        const res = await api.get(`/api/floors/${floorId}/grids`);
        return res.data;
    },
    create: async (floorId: string, data: { axis_type: string; label: string; coordinate: number }) => {
        const res = await api.post(`/api/floors/${floorId}/grids`, data);
        return res.data;
    },
    // S8: 一括追加（Excel/表からの貼り付け投入）。全件成功か全件拒否
    bulkCreate: async (floorId: string, grids: { axis_type: string; label: string; coordinate: number }[]) => {
        const res = await api.post(`/api/floors/${floorId}/grids/bulk`, grids);
        return res.data as { message: string; created: number };
    },
    update: async (gridId: string, data: { axis_type: string; label: string; coordinate: number }) => {
        const res = await api.put(`/api/grids/${gridId}`, data);
        return res.data;
    },
    delete: async (gridId: string) => {
        const res = await api.delete(`/api/grids/${gridId}`);
        return res.data;
    },
};

export interface MemberReasonHistory {
    total: number;
    truncated: boolean;
    reasons: {
        id: string;
        member_id: string;
        created_at: string | null;
        calculation_type: string;
        type_label: string;
        rule_applied: string | null;
        reasoning: string | null;
        output_value: number | null;
    }[];
}

// 計算根拠・開口処理 API（計算詳細パネル）
export const calculationDetailApi = {
    memberReasons: async (projectId: string, memberId: string) =>
        (await api.get<MemberReasonHistory>(`/api/projects/${projectId}/calculation-reasons`, {
            params: { member_id: memberId },
        })).data,
    reasons: async <T = unknown>(projectId: string) =>
        (await api.get<T>(`/api/projects/${projectId}/calculation-reasons`)).data,
    processOpenings: async <T = unknown>(projectId: string) =>
        (await api.post<T>(`/api/projects/${projectId}/openings/process`)).data,
};

// Openings API
/** 開口一覧のレスポンス。数量に効くかどうか（is_quantity_reflected）を必ず添えて返す。
 *  「登録できた＝数量に効いた」と読ませないための情報で、画面はこれを必ず表示する */
export interface OpeningListResponse {
    /** 型は store 側の Opening を正典として共有する（型定義の二重管理を作らない）。
     *  import type なので実行時の循環参照は発生しない */
    openings: Opening[];
    total: number;
    /** 登録済みの開口が実際に無視されているときだけ非 null（＝警告として強く出す） */
    warning: string | null;
    member_type: string;
    /** この部材型で開口が型枠数量に反映されるか（WAL / SLB のみ true） */
    is_quantity_reflected: boolean;
    /** 反映されない型なら、開口0件でも理由文が入る（登録前に気づかせる） */
    type_notice: string | null;
    ignored_count: number;
    small_opening_threshold_m2: number;
}

// S9: 形状つき開口（circle は diameter 必須・width/height はサーバが埋める）
export interface OpeningPayload {
    type: string; name?: string;
    shape?: 'rect' | 'circle';
    width?: number; height?: number; diameter?: number;
    offset_x?: number; offset_z?: number;
}

export const openingsApi = {
    list: async (memberId: string): Promise<OpeningListResponse> => {
        const res = await api.get<OpeningListResponse>(`/api/members/${memberId}/openings`);
        return res.data;
    },
    create: async (memberId: string, data: OpeningPayload) => {
        const res = await api.post<{ id: string; warning?: string | null }>(
            `/api/members/${memberId}/openings`, data);
        return res.data;
    },
    // S9: count をサーバ側でN行展開（「マンホールφ600×12」を1操作）
    bulkCreate: async (projectId: string, rows: (OpeningPayload & { member_id: string; count: number })[]) => {
        const res = await api.post<{ message: string; created: number; warnings: string[] }>(
            `/api/projects/${projectId}/openings/bulk`, rows);
        return res.data;
    },
    update: async (openingId: string, data: OpeningPayload) => {
        const res = await api.put(`/api/openings/${openingId}`, data);
        return res.data;
    },
    delete: async (openingId: string) => {
        const res = await api.delete(`/api/openings/${openingId}`);
        return res.data;
    },
};

// ============================================================
// 素の fetch 直呼びの一掃（2026-07-31）
// 素の fetch は上の interceptor を通らないため、アクセストークンが切れた瞬間に
// 401 がそのまま画面へ出る＝作業中に強制ログアウトになる（7/28・7/30 と同じ類型の再発）。
// 認証が要るブラウザ側の呼び出しは、以下のモジュール経由で必ず共有 api を通す。
// ※ 認証の要求も next.config.mjs の rewrite で backend へそのまま届く。
// ============================================================

/** axios エラーから画面表示用のメッセージを取り出す（各画面の inline 表示を維持するため） */
export function apiErrorMessage(err: unknown, fallback: string): string {
    return formatApiError(err, fallback);
}

/** axios エラーの HTTP ステータス（ネットワーク断など応答が無い場合は undefined） */
export function apiErrorStatus(err: unknown): number | undefined {
    return axios.isAxiosError(err) ? err.response?.status : undefined;
}

// 管理画面 API（統計・ユーザー・システム設定・AIプロンプト・Gemini鍵・単価マスタ）
export const adminApi = {
    stats: async <T = unknown>() => (await api.get<T>('/api/admin/stats')).data,
    users: async <T = unknown>() => (await api.get<T>('/api/admin/users')).data,
    getSettings: async <T = unknown>() => (await api.get<T>('/api/admin/settings')).data,
    saveSettings: async (settings: unknown) =>
        (await api.put('/api/admin/settings', settings)).data,
    getAiPrompt: async <T = unknown>() => (await api.get<T>('/api/admin/ai-prompt')).data,
    saveAiPrompt: async (prompt: string) =>
        (await api.put('/api/admin/ai-prompt', { prompt })).data,
    getAiConfig: async <T = unknown>() => (await api.get<T>('/api/admin/ai-config')).data,
    // S11: 組織別モデル名上書き（空文字=解除して既定へ戻す）
    updateAiModels: async (modelPro: string, modelFlash: string) =>
        (await api.put('/api/admin/ai-config/models',
            { model_pro: modelPro, model_flash: modelFlash })).data,
    saveAiConfig: async (apiKey: string) =>
        (await api.put('/api/admin/ai-config', { api_key: apiKey })).data,
    deleteAiConfig: async () => (await api.delete('/api/admin/ai-config')).data,
    getAiCost: async (): Promise<AiCostSummary> => (await api.get('/api/admin/ai-cost')).data,
    /** 空欄は既定へ戻す */
    saveAiCostLimits: async (limits: Record<AiCostLimitKey, string>): Promise<AiCostSummary> =>
        (await api.put('/api/admin/ai-cost/limits', limits)).data,
    extendAiCostToday: async (): Promise<AiCostSummary> => (await api.post('/api/admin/ai-cost/extend-today')).data,
    testAiConfig: async <T = unknown>() => (await api.post<T>('/api/admin/ai-config/test')).data,
    getUnitPrices: async <T = unknown>() => (await api.get<T>('/api/admin/unit-prices')).data,
    saveUnitPrices: async <T = unknown>(items: unknown[]) =>
        (await api.put<T>('/api/admin/unit-prices', { items })).data,
};

// 組織 API（組織設定・メンバー一覧）
export const organizationsApi = {
    current: async <T = unknown>() => (await api.get<T>('/api/organizations/current')).data,
    updateCurrent: async <T = unknown>(data: { name: string }) =>
        (await api.put<T>('/api/organizations/current', data)).data,
    users: async <T = unknown>() => (await api.get<T>('/api/organizations/current/users')).data,
};

// 招待 API（組織設定画面から使う認証必須の3本。招待受諾ページ側は未ログイン前提のため対象外）
export const invitationsApi = {
    list: async <T = unknown>() => (await api.get<T>('/api/invitations')).data,
    create: async <T = unknown>(data: { email: string; role: string }) =>
        (await api.post<T>('/api/invitations', data)).data,
    revoke: async (invitationId: string) =>
        (await api.delete(`/api/invitations/${invitationId}`)).data,
};

// 操作ログ API（AI窓口エージェントの履歴・元に戻す）
export const operationLogsApi = {
    list: async <T = unknown>(projectId: string, limit?: number) =>
        (await api.get<T>('/api/operation-logs', {
            params: { project_id: projectId, ...(limit ? { limit } : {}) },
        })).data,
    undo: async <T = unknown>(projectId: string) =>
        (await api.post<T>('/api/operation-logs/undo', null, { params: { project_id: projectId } })).data,
};

// AI窓口エージェント API（プレビュー → 確認 → 実行の2段階フロー）
export const aiAgentApi = {
    preview: async <T = unknown>(projectId: string, instruction: string) =>
        (await api.post<T>('/api/ai-agent/preview', { instruction },
            { params: { project_id: projectId } })).data,
    execute: async <T = unknown>(confirmationToken: string) =>
        (await api.post<T>('/api/ai-agent/execute', { confirmation_token: confirmationToken })).data,
};

// 帳票の取得は GET だけ。計算根拠書は積算結果レポート（/pdf）とは別の帳票。
export type ProjectReport = 'excel' | 'audit-report' | 'internal-breakdown'
    | 'mlit/summary' | 'mlit/detail' | 'mlit/floor';

export async function downloadProjectReport(projectId: string, report: ProjectReport, signal: AbortSignal) {
    const res = await api.get<Blob>(`/api/projects/${projectId}/export/${report}`, {
        responseType: 'blob', signal,
    }).catch(async (error: unknown) => {
        // 409（未計算）等のエラー本文も Blob で届く。共通の日本語メッセージ処理へ渡す。
        if (axios.isAxiosError(error) && error.response?.data instanceof Blob) {
            try {
                error.response.data = JSON.parse(await error.response.data.text());
            } catch { /* JSON 以外は HTTP 状態に応じた案内を使う */ }
        }
        throw error;
    });
    // ログイン画面やエラーの HTML が 200 で返っても、帳票として保存しない。
    if (!res.data.size || /^(text\/html|application\/json)/i.test(res.data.type)) {
        throw new Error('帳票のファイルを取得できませんでした。画面を更新して再度お試しください。');
    }
    const disposition = String(res.headers['content-disposition'] ?? '');
    const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    const plain = disposition.match(/filename="?([^";]+)/i)?.[1];
    const ext = report === 'audit-report' ? 'pdf' : 'xlsx';
    let filename = plain || `report_${projectId}.${ext}`;
    if (encoded) {
        try { filename = decodeURIComponent(encoded); } catch { /* 一般形式の名前を使う */ }
    }
    return {
        blob: res.data,
        filename,
        stale: res.headers['x-calculation-stale'] === 'true',
    };
}
