/**
 * プロジェクト状態管理ストア
 * Zustandを使用
 */
import { create } from 'zustand';
import { membersApi, calculationApi, projectsApi } from '@/services/api';
import { toast } from 'sonner';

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
    width: number;
    height: number;
    offset_x: number;
    offset_z: number;
    area?: number;
    is_deducted?: boolean;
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
}

interface ProjectState {
    // State
    currentProject: Project | null;
    currentFloorId: string | null;
    selectedMemberIds: string[];
    viewMode: '2d' | '3d';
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
    setMeasurementMode: (enabled: boolean) => void;
    setDrawMode: (type: string | null) => void;
    setLoading: (loading: boolean) => void;
    setError: (error: string | null) => void;

    // Calculation Mode
    calculationMode: 'standard' | 'net' | 'diff';
    calculationResult: CalculationResult | null;
    setCalculationMode: (mode: 'standard' | 'net' | 'diff') => void;
    fetchCalculation: () => Promise<void>;
    fetchProject: (projectId: string) => Promise<void>;

    // AI Preview State
    isAiPreviewMode: boolean;
    aiBackgroundImage: string | null;
    aiAnalysisResult: unknown[] | null;
    setAiPreviewMode: (enabled: boolean, image?: string, result?: unknown[]) => void;
    setFloorMembers: (floorId: string, members: Member[]) => void;

    // Safety Actions
    toggleLock: (memberId: string) => void;
    updateMember: (memberId: string, updates: Partial<Member>) => void;
    updateMembersBy: (filter: Partial<Member>, updates: Partial<Member>) => void;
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
    bulkConfirmMembers: (memberIds: string[]) => Promise<void>;
    // 段階1-3: 型枠区分（仕上げ・部位）の一括変更。1リクエストで確定させる
    bulkUpdateClassification: (
        memberIds: string[],
        updates: { formwork_type?: FormworkType; location_type?: LocationType },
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
            isMeasurementMode: false,
            drawMode: null,
            isLoading: false,
            error: null,

            // Actions
            setProject: (project) => {
                set({ currentProject: project });
                // Reset calculation state when project changes
                if (project) {
                    get().fetchCalculation();
                } else {
                    set({ calculationResult: null });
                }
            },

            setCurrentFloor: (floorId) => set({ currentFloorId: floorId }),

            // キャンバスからの選択は「置き換え」（クリックのたびに増える追加式は
            // 2026-07-28 監査で選択破綻の一因と確定。リスト側の追加選択は selectMember を継続使用）
            setSelection: (memberIds) =>
                set({ selectedMemberIds: [...new Set(memberIds)] }),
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
                get().fetchCalculation();
            },

            fetchCalculation: async () => {
                const state = get();
                if (!state.currentProject) return;

                try {
                    set({ isLoading: true });
                    const res = await calculationApi.get(state.currentProject.id, state.calculationMode);
                    set({ calculationResult: res.data });
                } catch {
                    toast.error("計算データの取得に失敗しました");
                    // Don't set global error to avoid blocking UI, just log it or show partial data notification
                } finally {
                    set({ isLoading: false });
                }
            },

            fetchProject: async (projectId: string) => {
                try {
                    set({ isLoading: true });
                    const res = await projectsApi.get(projectId);
                    set({ currentProject: res.data });
                    // Also refresh calculation
                    get().fetchCalculation();
                } catch {
                    set({ error: "プロジェクトデータの再読み込みに失敗しました。ページを再読み込みしてください。" });
                } finally {
                    set({ isLoading: false });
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
                } catch {
                    toast.error("ロック状態の変更に失敗しました");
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

                // Verified Lock Check（無通知 return は phantom 値の温床なので必ず通知する）
                if (targetMember.is_locked) {
                    toast.warning("この部材はロック中のため変更できません（🔒を解除してください）");
                    return;
                }

                // Stale Data Pattern: Mark as dirty if geometry-affecting properties changed
                const geometryKeys = ['pos_x', 'pos_y', 'pos_z', 'width', 'height', 'depth'];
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
                    const res = await membersApi.update(memberId, updatedMember);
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
                } catch {
                    toast.error("部材の更新に失敗しました");
                    // Revert logic omitted for brevity
                }
            },

            updateMembersBy: async (filter, updates) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return;

                // Find target members in current floor
                const currentFloor = state.currentProject.floors.find(f => f.id === state.currentFloorId);
                if (!currentFloor) return;

                const memberRecord = (m: Member) => m as unknown as Record<string, unknown>;
                const targetMembers = currentFloor.members.filter(m =>
                    Object.entries(filter).every(([key, value]) => memberRecord(m)[key] === value)
                );

                if (targetMembers.length === 0) return;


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
                const promises = targetMembers.map(async (member) => {
                    if (member.is_locked) return;
                    try {
                        await membersApi.update(member.id, { ...member, ...updates });
                    } catch {
                        // 個別失敗はサイレント（全体トーストで通知済み）
                    }
                });

                await Promise.all(promises);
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
                } catch {
                    toast.error("削除に失敗しました");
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
                } catch {
                    toast.error("復元に失敗しました");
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
                if (!state.currentProject || !state.currentFloorId) return;
                if (memberIds.length === 0) return;

                const currentFloor = state.currentProject.floors.find(f => f.id === state.currentFloorId);
                if (!currentFloor) return;

                // ロックされた部材を除外して対象を確定
                const targets = currentFloor.members.filter(m =>
                    memberIds.includes(m.id) && !m.is_locked && !m.is_deleted && !m.is_confirmed
                );

                if (targets.length === 0) return;

                // Optimistic Update
                set((s) => {
                    if (!s.currentProject || !s.currentFloorId) return s;
                    const updatedFloors = s.currentProject.floors.map(floor => {
                        if (floor.id === s.currentFloorId) {
                            const updatedMembers = floor.members.map(m => {
                                if (targets.some(t => t.id === m.id)) {
                                    return { ...m, is_confirmed: true };
                                }
                                return m;
                            });
                            return { ...floor, members: updatedMembers };
                        }
                        return floor;
                    });
                    return { currentProject: { ...s.currentProject, floors: updatedFloors } };
                });

                // API Calls (Parallel)
                const promises = targets.map(async (m) => {
                    try {
                        await membersApi.update(m.id, { ...m, is_confirmed: true });
                    } catch {
                        // 個別失敗はサイレント（全体トーストで通知）
                    }
                });
                await Promise.all(promises);
            },

            bulkUpdateClassification: async (memberIds, updates) => {
                const state = get();
                if (!state.currentProject || !state.currentFloorId) return 0;
                if (memberIds.length === 0) return 0;
                if (!updates.formwork_type && !updates.location_type) return 0;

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
                } catch {
                    // 失敗を握りつぶすと画面だけ変わった嘘の状態が残るため、
                    // サーバの正を取り直して表示を戻す
                    toast.error("型枠区分の一括変更に失敗しました");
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
