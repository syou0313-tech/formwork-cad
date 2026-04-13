/**
 * プロジェクト状態管理ストア
 * Zustandを使用
 */
import { create } from 'zustand';
import { membersApi, calculationApi, projectsApi } from '@/services/api';
import { toast } from 'sonner';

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
    confidence?: number;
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
    isLoading: boolean;
    error: string | null;

    // Actions
    setProject: (project: Project | null) => void;
    setCurrentFloor: (floorId: string | null) => void;
    selectMember: (memberId: string) => void;
    deselectMember: (memberId: string) => void;
    clearSelection: () => void;
    toggleViewMode: () => void;
    setViewMode: (mode: '2d' | '3d') => void;
    setMeasurementMode: (enabled: boolean) => void;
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

            setMeasurementMode: (enabled) => set({ isMeasurementMode: enabled }),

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
                } catch (error) {
                    console.error("Failed to fetch calculation:", error);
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
                } catch (error) {
                    console.error("Failed to fetch project:", error);
                    set({ error: "Failed to reload project data" });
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
                } catch (error) {
                    console.error("Failed to toggle lock:", error);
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

                // Verified Lock Check
                if (targetMember.is_locked) {
                    console.warn(`Member ${memberId} is locked. Modification prevented.`);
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
                    await membersApi.update(memberId, updatedMember);
                } catch (error) {
                    console.error("Failed to update member:", error);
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

                const targetMembers = currentFloor.members.filter(m => {
                    // Check if member matches all filter criteria
                    return Object.entries(filter).every(([key, value]) => {
                        // @ts-expect-error dynamic access
                        return m[key as keyof Member] === value;
                    });
                });

                if (targetMembers.length === 0) return;

                console.log(`[Store] Bulk updating ${targetMembers.length} items. Filter:`, filter, "Update:", updates);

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
                    } catch (error) {
                        console.error(`Failed to update member ${member.id}:`, error);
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
                    console.warn(`Member ${memberId} is locked. Deletion prevented.`);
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
                } catch (error) {
                    console.error("Failed to soft delete:", error);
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
                } catch (error) {
                    console.error("Failed to restore member:", error);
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
