/**
 * プロジェクト状態管理ストア
 * Zustandを使用
 */
import { create } from 'zustand';
import { membersApi, calculationApi, projectsApi } from '@/services/api';
import { toast } from 'sonner';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import type { MemberInputStatus, CalculationCompletion } from '@/types/inputReview';
import { isInputConfirmed } from '@/utils/memberInputStatus';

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
    // 耐圧盤・土間の底面型枠ポリシー（2026-08-06 S3）。
    // 'exclude'=底面を計上しない（捨てコン直打ち）／null・未設定=自動（計上する）
    bottom_face_policy?: 'exclude' | null;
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
    // 要再計算（2026-08-03 段階4-6）。null/未定義なら保存値と入力が一致している。
    // 判定はサーバが持つ（画面で合計を比べて判断しない＝物差しを2本にしない）
    calculation_stale_at?: string | null;
    calculation_stale_reason?: string | null;
    // 拾いの基準（2026-08-10 P0）。design=設計図（構造寸法）＝組向け／shop=施工図＝職人向け
    quantity_basis?: 'design' | 'shop';
    related_project_id?: string | null;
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
    updateMember: (memberId: string, updates: Partial<Member>) => Promise<boolean>;
    confirmMemberInput: (memberId: string, updates?: Partial<Member>) => Promise<boolean>;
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
    // 段階1-3: 型枠区分（仕上げ・部位）の一括変更。1リクエストで確定させる。
    // bottom_face_policy は null が「自動へ戻す」の実値なので、省略(undefined)と区別する
    bulkUpdateClassification: (
        memberIds: string[],
        updates: {
            formwork_type?: FormworkType;
            location_type?: LocationType;
            bottom_face_policy?: 'exclude' | null;
        },
    ) => Promise<number>;

    // WS-C（2026-07-30）: 実行中のAI取込タスク。パネルを閉じても・リロードしても
    // importTaskWatcher が追跡を続けるため、UI state でなく store に置く（undo対象外）
    activeImportTask: ActiveImportTask | null;
    setActiveImportTask: (task: ActiveImportTask | null) => void;
}

export interface ActiveImportTask {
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
        warnings?: Array<{ code: string; message: string }>;
        errors?: Array<{ code: string; message: string }>;
        // WS-E（一括取込）で使用
        current_page?: number;
        total_pages?: number;
        pages?: Array<{ page: number; role: string; status: string;
                        members_created?: number; saved?: number }>;
        // 429待機・モデル切替の実況（2026-08-06 S5・TaskProgressReporter.note）
        ai_note?: string;
    } | null;
    stalledSince: number | null;    // 5分間更新なしの検知時刻（null=正常）
}


import { temporal } from 'zundo';

export const useProjectStore = create<ProjectState>()(
    temporal(
        (set, get) => ({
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

            // Actions
            setProject: (project) => {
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

            fetchCalculation: async (projectId) => {
                const state = get();
                const requestedProjectId = projectId ?? state.currentProject?.id;
                if (!requestedProjectId) return;
                const requestedMode = state.calculationMode;
                const isCurrentRequestScope = () => {
                    const current = get();
                    return current.currentProject?.id === requestedProjectId
                        && current.calculationMode === requestedMode;
                };

                try {
                    set({ isLoading: true });
                    const res = await calculationApi.get(requestedProjectId, requestedMode);
                    // 案件移動または積算モード変更後に戻った古い応答で、現在の表示を上書きしない。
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

                try {
                    set({ isLoading: true });
                    const res = await projectsApi.get(projectId);
                    // 取込中に案件AからBへ移動した場合、遅れて戻ったAの応答を適用しない。
                    if (onlyIfCurrent && !isCurrentProject()) return false;
                    set({ currentProject: res.data, error: null });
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
                        return { ...floor, members };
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

            // Safety Actions Implementation
            // Safety Actions Implementation
            toggleLock: async (memberId) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return;

                // Find member to get current state
                let targetMember: Member | undefined;
                state.currentProject.floors.some(f => {
                    if (f.id === state.currentFloorId) {
                        targetMember = f.members.find(m => m.id === memberId);
                        return true;
                    }
                    return false;
                });

                if (!targetMember) return;

                const newLockedState = !targetMember.is_locked;

                // Optimistic Update
                set((state) => {
                    if (!state.currentProject || !state.currentFloorId) return state;
                    const updatedFloors = state.currentProject.floors.map(floor => {
                        if (floor.id === state.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                if (m.id === memberId) return { ...m, is_locked: newLockedState };
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });
                    return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                });

                // API Call
                try {
                    await membersApi.update(memberId, { ...targetMember, is_locked: newLockedState });
                    toast.success(newLockedState ? "部材をロックしました" : "部材のロックを解除しました");
                } catch (e) {
                    notifyApiError(e, { fallback: 'ロック状態の変更に失敗しました' });
                    // Revert on error (optional but recommended for robustness)
                    set((state) => {
                        if (!state.currentProject || !state.currentFloorId) return state;
                        const updatedFloors = state.currentProject.floors.map(floor => {
                            if (floor.id === state.currentFloorId) {
                                const updatedMembers = floor.members.map(m => {
                                    if (m.id === memberId) return { ...m, is_locked: !newLockedState };
                                    return m;
                                });
                                return { ...floor, members: updatedMembers };
                            }
                            return floor;
                        });
                        return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                    });
                }
            },

            updateMember: async (memberId, updates) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return false;

                // Find member
                let targetMember: Member | undefined;
                state.currentProject.floors.some(f => {
                    if (f.id === state.currentFloorId) {
                        targetMember = f.members.find(m => m.id === memberId);
                        return true;
                    }
                    return false;
                });

                if (!targetMember) return false;

                // Verified Lock Check（無通知 return は phantom 値の温床なので必ず通知する）
                if (targetMember.is_locked) {
                    toast.warning("この部材はロック中のため変更できません（🔒を解除してください）");
                    return false;
                }

                // Stale Data Pattern: Mark as dirty if geometry-affecting properties changed
                const geometryKeys = ['pos_x', 'pos_y', 'pos_z', 'width', 'height', 'depth', 'geometry', 'offset_x', 'offset_y', 'offset_z', 'grid_id_x', 'grid_id_y', 'properties'];
                const isGeometryChange = geometryKeys.some(key => key in updates);

                const updatedMember = {
                    ...targetMember,
                    ...updates,
                    isDirty: isGeometryChange ? true : targetMember.isDirty // Preserve existing dirty state if not a geometry change
                };

                // Optimistic Update
                set((state) => {
                    if (!state.currentProject || !state.currentFloorId) {
                        return state;
                    }

                    const updatedFloors = state.currentProject.floors.map(floor => {
                        if (floor.id === state.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                if (m.id === memberId) {
                                    return updatedMember;
                                }
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });

                    return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                });

                // API Call
                try {
                    const res = await membersApi.update(memberId, { ...updatedMember, confirm_input: false });
                    // サーバ確定値で store を上書きする:
                    // - resolve_dimensions のマスター値補完（0入力→マスター値）を画面に反映
                    // - バックエンドの増分再計算（recalculate_member_cluster）後の面積を拾う
                    const serverMember = res?.data;
                    if (serverMember && serverMember.id) {
                        const apply = (m: Member) => (m.id === memberId ? { ...m, ...serverMember } : m);
                        set((s) => {
                            if (!s.currentProject) return s;
                            return {
                                currentProject: {
                                    ...s.currentProject,
                                    floors: s.currentProject.floors.map(f => ({
                                        ...f, members: f.members.map(apply),
                                    })),
                                },
                            };
                        });
                    }
                    // 寸法・座標変更時はバックエンドが background で周辺クラスタを
                    // 再計算するため、少し待ってから該当部材だけ再取得して面積を最新化する
                    if (isGeometryChange) {
                        setTimeout(async () => {
                            try {
                                const fresh = await membersApi.get(memberId);
                                const freshMember = fresh?.data;
                                if (!freshMember?.id) return;
                                set((s) => {
                                    if (!s.currentProject) return s;
                                    return {
                                        currentProject: {
                                            ...s.currentProject,
                                            floors: s.currentProject.floors.map(f => ({
                                                ...f,
                                                members: f.members.map(m =>
                                                    m.id === memberId ? { ...m, ...freshMember, isDirty: false } : m
                                                ),
                                            })),
                                        },
                                    };
                                });
                            } catch {
                                // 再取得失敗は致命的でない（次回の積算実行/リロードで整合する）
                            }
                        }, 2500);
                    }
                } catch (e) {
                    // 2026-08-03 段階4 是正: 旧実装は `toast.error("部材の更新に失敗しました")`
                    // だけで、コード内コメントのとおり "Revert logic omitted for brevity"
                    // ＝**楽観更新を巻き戻さなかった**。DB は拒否したのに画面には
                    // 編集後の値が残る＝「黙って動いたように見える」という、この製品が
                    // 潰そうとした沈黙の裏返しが起きていた（承認済み 409・人手ロック・
                    // 部材型別の寸法上限 400 のいずれでも発生）。
                    //
                    // (1) サーバの本文をそのまま出す（何をすれば直るかが書いてある）
                    notifyApiError(e);
                    // (2) 画面をサーバの正へ戻す。個別に元値へ差し替えるのではなく
                    //     案件ごと取り直すのは、拒否の理由（承認済み・ロック）が
                    //     部材以外の状態にも及ぶため（承認バッジ・要再計算の印）
                    await get().fetchProject(state.currentProject.id);
                    return false;
                }

                // 寸法を直したらサーバ側で「要再計算」が立つ。
                // 旧実装は成功時に fetchProject を呼ばなかったため、
                // 表計算のセル編集（最も多い変更経路）ではバッジが画面に出なかった
                // ＝『寸法を直す → そのまま内訳書/PDF を出す』で古い数量が無警告で出た。
                // 数量に効く変更のときだけ案件の状態を取り直す（毎回だと重い）。
                if (isGeometryChange) {
                    void get().refreshProjectStatus();
                }
                return true;
            },

            confirmMemberInput: async (memberId, updates = {}) => {
                const project = get().currentProject;
                const member = project?.floors.flatMap(f => f.members).find(m => m.id === memberId);
                if (!project || !member || member.is_locked || member.is_deleted) return false;
                try {
                    const response = await membersApi.confirmInput(memberId, { ...member, ...updates });
                    const saved = response.data as Member;
                    if (!saved?.id || !isInputConfirmed(saved)) throw new Error('入力確認が保存されませんでした。部材を再取得して確認してください。');
                    set(s => !s.currentProject || s.currentProject.id !== project.id ? s : ({
                        currentProject: { ...s.currentProject, floors: s.currentProject.floors.map(f => ({
                            ...f, members: f.members.map(m => m.id === memberId ? { ...m, ...saved } : m),
                        })) },
                    }));
                    void get().refreshProjectStatus();
                    return true;
                } catch (error) {
                    notifyApiError(error);
                    return false;
                }
            },

            /** 案件の「要再計算」状態だけを取り直す（部材は触らない）
             *
             * fetchProject は案件全体を差し替えるため、編集直後に呼ぶと
             * 入力中の状態やカーソルが飛ぶ。バッジ（calculation_stale_at）が
             * 見ているのは案件の2列だけなので、そこだけ更新する。
             */
            refreshProjectStatus: async () => {
                const project = get().currentProject;
                if (!project) return;
                try {
                    const res = await projectsApi.get(project.id);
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
                } catch {
                    // 状態表示の更新失敗は編集そのものを止めない（次の操作で整合する）
                }
            },

            updateMembersBy: async (filter, updates) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return true;

                // Find target members in current floor
                const currentFloor = state.currentProject.floors.find(f => f.id === state.currentFloorId);
                if (!currentFloor) return true;

                const memberRecord = (m: Member) => m as unknown as Record<string, unknown>;
                const targetMembers = currentFloor.members.filter(m =>
                    Object.entries(filter).every(([key, value]) => memberRecord(m)[key] === value)
                );

                if (targetMembers.length === 0) return true;


                // Optimistic Update
                set((state) => {
                    if (!state.currentProject || !state.currentFloorId) return state;

                    const updatedFloors = state.currentProject.floors.map(floor => {
                        if (floor.id === state.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                // Check if this member is one of the targets
                                if (targetMembers.some(t => t.id === m.id)) {
                                    // Lock check inside optimistic update to prevent UI flicker
                                    if (m.is_locked) return m;
                                    return { ...m, ...updates, isDirty: true };
                                }
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });
                    return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                });

                // API Calls (Parallel)
                // Note: For large datasets, this should be a bulk API endpoint.
                // Current approach is OK for < 100 items.
                // 2026-08-03 段階4 是正: 旧実装は個別失敗を
                // `catch { /* 個別失敗はサイレント（全体トーストで通知済み） */ }` と
                // していたが、呼び出し側（貼り付け）が出すのは**成功トーストだけ**で、
                // 失敗を伝えるトーストは存在しなかった。グループ表示の貼り付けは
                // 代表行1行が同名・同種別の全部材へ波及するため、
                // 無音のまま多数の部材が拒否されても『N セルに貼り付けました』
                // だけが出て、値も画面に残っていた。
                let failed = 0;
                let firstError: unknown = null;
                const promises = targetMembers.map(async (member) => {
                    if (member.is_locked) return;
                    try {
                        await membersApi.update(member.id, { ...member, ...updates });
                    } catch (e) {
                        failed += 1;
                        if (firstError === null) firstError = e;
                    }
                });

                await Promise.all(promises);

                if (failed > 0) {
                    // 何件・なぜ失敗したかを出し、画面をサーバの正へ戻す
                    // （拒否された値が画面に残るのが一番危ない）
                    toast.error(
                        `${failed}件の部材を保存できませんでした: ${formatApiError(firstError)}`
                    );
                    await get().fetchProject(state.currentProject.id);
                    return false;
                }
                void get().refreshProjectStatus();
                return true;
            },

            softDeleteMember: async (memberId) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return;

                // Find member
                let targetMember: Member | undefined;
                state.currentProject.floors.some(f => {
                    if (f.id === state.currentFloorId) {
                        targetMember = f.members.find(m => m.id === memberId);
                        return true;
                    }
                    return false;
                });

                if (!targetMember) return;

                if (targetMember.is_locked) {
                    return;
                }

                // Optimistic Update
                set((state) => {
                    if (!state.currentProject || !state.currentFloorId) return state;
                    const updatedFloors = state.currentProject.floors.map(floor => {
                        if (floor.id === state.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                if (m.id === memberId) return { ...m, is_deleted: true };
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });
                    return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                });

                // API Call
                try {
                    await membersApi.update(memberId, { ...targetMember, is_deleted: true });
                    toast.success("部材をゴミ箱に移動しました");
                } catch (e) {
                    notifyApiError(e, { fallback: '削除に失敗しました' });
                    // Revert
                    set((state) => {
                        if (!state.currentProject || !state.currentFloorId) return state;
                        const updatedFloors = state.currentProject.floors.map(floor => {
                            if (floor.id === state.currentFloorId) {
                                const updatedMembers = floor.members.map(m => {
                                    if (m.id === memberId) return { ...m, is_deleted: false };
                                    return m;
                                });
                                return { ...floor, members: updatedMembers };
                            }
                            return floor;
                        });
                        return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                    });
                }
            },

            restoreMember: async (memberId) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return;

                // Find member
                let targetMember: Member | undefined;
                state.currentProject.floors.some(f => {
                    if (f.id === state.currentFloorId) {
                        targetMember = f.members.find(m => m.id === memberId);
                        return true;
                    }
                    return false;
                });

                if (!targetMember) return;

                // Optimistic Update
                set((state) => {
                    if (!state.currentProject || !state.currentFloorId) return state;
                    const updatedFloors = state.currentProject.floors.map(floor => {
                        if (floor.id === state.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                if (m.id === memberId) return { ...m, is_deleted: false };
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });
                    return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                });

                // API Call
                try {
                    await membersApi.update(memberId, { ...targetMember, is_deleted: false });
                    toast.success("部材を復元しました");
                } catch (e) {
                    notifyApiError(e, { fallback: '復元に失敗しました' });
                    // Revert
                    set((state) => {
                        if (!state.currentProject || !state.currentFloorId) return state;
                        const updatedFloors = state.currentProject.floors.map(floor => {
                            if (floor.id === state.currentFloorId) {
                                const updatedMembers = floor.members.map(m => {
                                    if (m.id === memberId) return { ...m, is_deleted: true };
                                    return m;
                                });
                                return { ...floor, members: updatedMembers };
                            }
                            return floor;
                        });
                        return { currentProject: { ...state.currentProject, floors: updatedFloors } };
                    });
                }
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

            bulkUpdateClassification: async (memberIds, updates) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return 0;
                if (memberIds.length === 0) return 0;
                // bottom_face_policy は null（自動へ戻す）が有効値なので、
                // 値の真偽でなくキーの有無で「指定された」ことを判定する
                if (!updates.formwork_type && !updates.location_type
                    && !('bottom_face_policy' in updates)) return 0;

                const currentFloor = state.currentProject.floors.find(f => f.id === state.currentFloorId);
                if (!currentFloor) return 0;

                // ロック中（人間確定値）はサーバ側でも除外される。
                // 画面だけ変わって保存されない状態を作らないよう、ここでも同じ条件で外す
                const targets = currentFloor.members.filter(m =>
                    memberIds.includes(m.id) && !m.is_locked && !m.is_deleted
                );
                if (targets.length === 0) return 0;

                const floorId = state.currentFloorId;
                const targetIds = new Set(targets.map(m => m.id));

                // Optimistic Update（区分は面積を変えないので isDirty にしない）
                set((s) => {
                    if (!s.currentProject) return s;
                    return {
                        currentProject: {
                            ...s.currentProject,
                            floors: s.currentProject.floors.map(f =>
                                f.id === floorId
                                    ? {
                                        ...f,
                                        members: f.members.map(m =>
                                            targetIds.has(m.id) ? { ...m, ...updates } : m),
                                    }
                                    : f
                            ),
                        },
                    };
                });

                try {
                    const res = await membersApi.bulkUpdate(floorId, Array.from(targetIds), updates);
                    return res?.updated_count ?? targets.length;
                } catch (e) {
                    // 失敗を握りつぶすと画面だけ変わった嘘の状態が残るため、
                    // サーバの正を取り直して表示を戻す
                    notifyApiError(e, { fallback: '型枠区分の一括変更に失敗しました' });
                    await get().fetchProject(state.currentProject.id);
                    return 0;
                }
            },
        }),
        {
            // Only track changes to the project data (ignore UI state like selection, viewMode, visibility)
            partialize: (state) => ({
                currentProject: state.currentProject,
                // Don't persist hiddenTypes for now, or maybe we should? reset on reload is safer UX for now.
            }),
            limit: 50, // Keep last 50 changes
        }
    )
);
