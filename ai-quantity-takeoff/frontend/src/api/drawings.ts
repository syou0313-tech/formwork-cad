import axios from 'axios';

// Next.js Rewritesを利用するため、相対パスを使用する
const apiBase = '';

export interface Drawing {
    id: string;
    filename: string;
    storage_path: string;
    scale: number;
    created_at: string;
    image_url?: string;
}

/**
 * プロジェクトの図面一覧を取得
 */
export const getProjectDrawings = async (projectId: string): Promise<Drawing[]> => {
    try {
        const response = await axios.get(`${apiBase}/api/projects/${projectId}/drawings`);
        return response.data.drawings || [];
    } catch (error) {
        console.error('Failed to fetch drawings:', error);
        throw error;
    }
};

/**
 * 図面を一括アップロード
 * @param projectId プロジェクトID
 * @param files アップロードするファイルリスト
 */
export const uploadDrawings = async (projectId: string, files: File[]): Promise<any> => {
    const formData = new FormData();
    files.forEach((file) => {
        formData.append('files', file);
    });

    try {
        const response = await axios.post(
            `${apiBase}/api/projects/${projectId}/drawings/batch-upload`,
            formData,
            {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            }
        );
        return response.data;
    } catch (error) {
        console.error('Failed to upload drawings:', error);
        throw error;
    }
};

/**
 * 図面を1件アップロード（予備）
 */
export const uploadDrawing = async (projectId: string, file: File): Promise<Drawing> => {
    const formData = new FormData();
    formData.append('file', file);

    try {
        const response = await axios.post(
            `${apiBase}/api/projects/${projectId}/drawings`,
            formData,
            {
                headers: {
                    'Content-Type': 'multipart/form-data',
                },
            }
        );
        return response.data;
    } catch (error) {
        console.error('Failed to upload drawing:', error);
        throw error;
    }
};
