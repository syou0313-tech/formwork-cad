/**
 * useProjectLoading
 * プロジェクト・部材データの非同期読み込みを担うカスタムフック
 * useFabricCanvas と同じ設計パターン（引数オブジェクト）
 */
import { useEffect } from 'react';
import { projectsApi, membersApi } from '@/services/api';
import { useProjectStore, Project } from '@/store/useProjectStore';

interface UseProjectLoadingOptions {
    projectId: string;
}

export function useProjectLoading({ projectId }: UseProjectLoadingOptions) {
    const {
        setProject,
        setCurrentFloor,
        currentFloorId,
        currentProject,
        setFloorMembers,
        setError,
    } = useProjectStore();

    // プロジェクト基本データをロード
    useEffect(() => {
        if (!projectId) return;

        const loadProject = async () => {
            try {
                const detailRes = await projectsApi.get(projectId);
                const projectData = detailRes.data;
                setProject(projectData as unknown as Project);

                if (projectData.floors.length > 0) {
                    setCurrentFloor(projectData.floors[0].id);
                }
            } catch {
                setError('プロジェクトの読み込みに失敗しました。ページを再読み込みしてください。');
            }
        };

        loadProject();
    }, [projectId, setProject, setCurrentFloor, setError]);

    // 階層が変更されたら、その階の部材をロード
    useEffect(() => {
        if (!currentFloorId || !currentProject) return;

        const loadMembers = async () => {
            try {
                const res = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, res.data.members);
            } catch {
                setError('部材データの読み込みに失敗しました。');
            }
        };

        loadMembers();
    }, [currentFloorId, currentProject?.id, setFloorMembers, setError]); // eslint-disable-line react-hooks/exhaustive-deps
}
