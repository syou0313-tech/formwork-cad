/**
 * 図面データ取得カスタムフック
 * プロジェクトの全図面を取得し、選択状態を管理
 */

'use client';

import { useState, useEffect } from 'react';
import useSWR from 'swr';

export interface Drawing {
    id: string;
    filename: string;
    storage_path: string;
    image_url: string;
    scale?: number;
    created_at?: string;
}

interface UseDrawingsResult {
    drawings: Drawing[];
    selectedDrawing: Drawing | null;
    isLoading: boolean;
    error: any;
    selectDrawing: (drawingId: string) => void;
    refresh: () => void;
}

const fetcher = async (url: string) => {
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error('Failed to fetch drawings');
    }
    const data = await response.json();
    return data.drawings || [];
};

export function useDrawings(projectId: string): UseDrawingsResult {
    const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
    const { data, error, mutate } = useSWR<Drawing[]>(
        `${apiBase}/api/projects/${projectId}/drawings`,
        fetcher,
        {
            revalidateOnFocus: false,
            revalidateOnReconnect: false,
        }
    );

    const [selectedDrawing, setSelectedDrawing] = useState<Drawing | null>(null);

    // 初回ロード時に最初の図面を選択
    useEffect(() => {
        if (data && data.length > 0 && !selectedDrawing) {
            setSelectedDrawing(data[0]);
        }
    }, [data, selectedDrawing]);

    const selectDrawing = (drawingId: string) => {
        const drawing = data?.find((d: Drawing) => d.id === drawingId);
        if (drawing) {
            setSelectedDrawing(drawing);
        }
    };

    const refresh = () => {
        mutate();
    };

    return {
        drawings: data || [],
        selectedDrawing,
        isLoading: !error && !data,
        error,
        selectDrawing,
        refresh,
    };
}
