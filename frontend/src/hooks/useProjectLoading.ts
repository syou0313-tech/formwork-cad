/**
 * useProjectLoading
 * プロジェクト・部材データの非同期読み込みを担うカスタムフック
 */
import { useEffect, useState } from 'react';
import { projectsApi, membersApi } from '@/services/api';
import { useProjectStore, Project } from '@/store/useProjectStore';

interface UseProjectLoadingOptions {
    projectId: string;
    /** An auth/view boundary; old requests must not populate the new view. */
    scopeKey?: string;
    /** 最初に開く階（案件に無ければ一番下の階） */
    initialFloorId?: string | null;
}

export function useProjectLoading({ projectId, scopeKey = '', initialFloorId = null }: UseProjectLoadingOptions) {
    const {
        setProject,
        setCurrentFloor,
        currentFloorId,
        currentProject,
        setFloorMembers,
        setError,
    } = useProjectStore();
    const scope = JSON.stringify([projectId, scopeKey]);
    const [readyScope, setReadyScope] = useState<string | null>(null);
    const isProjectReady = readyScope === scope && currentProject?.id === projectId;

    useEffect(() => {
        let cancelled = false;
        setReadyScope(null);
        if (!projectId) return;
        const loadProject = async () => {
            try {
                const detailRes = await projectsApi.get(projectId);
                if (cancelled) return;
                const projectData = detailRes.data;
                if (projectData.id !== projectId) throw new Error('Project response does not match request');
                setProject(projectData as unknown as Project);
                if (projectData.floors.length > 0) {
                    setCurrentFloor((projectData.floors.find(floor => floor.id === initialFloorId) ?? projectData.floors[0]).id);
                }
                setReadyScope(scope);
            } catch {
                if (!cancelled) setError('プロジェクトの読み込みに失敗しました。ページを再読み込みしてください。');
            }
        };
        void loadProject();
        return () => { cancelled = true; };
    }, [projectId, scope, initialFloorId, setProject, setCurrentFloor, setError]);

    useEffect(() => {
        let cancelled = false;
        if (!isProjectReady || !currentFloorId
            || !currentProject?.floors.some(floor => floor.id === currentFloorId)) return;
        const loadMembers = async () => {
            try {
                const res = await membersApi.list(currentFloorId);
                if (!cancelled) setFloorMembers(currentFloorId, res.data.members);
            } catch {
                if (!cancelled) setError('部材データの読み込みに失敗しました。');
            }
        };
        void loadMembers();
        return () => { cancelled = true; };
    }, [currentFloorId, currentProject?.id, scope, isProjectReady, setFloorMembers, setError]); // eslint-disable-line react-hooks/exhaustive-deps

    return { isProjectReady };
}
