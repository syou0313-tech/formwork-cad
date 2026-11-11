/**
 * 案件の型枠の区分の一覧を 1 回だけ読み、部材の編集の画面で共有する（2026-11-11）
 *
 * プロパティ欄の「側面の区分・底面の区分」と一括編集が同じ一覧を使う。部材を選ぶたびに読み直さない。
 * 一覧を書き換えるのは「型枠の区分と範囲」の画面だけなので、その画面が読んだ・保存した結果を
 * shareFaceClasses でここへ渡す（保存の直後から、新しい区分を部材へ指定できる）。
 *
 * 持つのは 1 案件分だけ。別の案件の id で呼ばれたら読み直す。
 */
'use client';

import { useCallback, useEffect } from 'react';
import { create } from 'zustand';
import { faceClassesApi, type FaceClassEntry, type FaceClassesResponse } from '@/services/api';

export type FaceClassesStatus = 'idle' | 'loading' | 'ready' | 'failed';

interface FaceClassesShared {
    projectId: string | null;
    status: FaceClassesStatus;
    classes: FaceClassEntry[];
}

const NO_CLASSES: FaceClassEntry[] = [];

export const useFaceClassesStore = create<FaceClassesShared>()(() => ({
    projectId: null, status: 'idle', classes: NO_CLASSES,
}));

// 後から始めた読み込み・後から届いた保存の結果を、先に始めた読み込みの応答で戻さない
let latestRequest = 0;

async function loadFaceClasses(projectId: string): Promise<void> {
    latestRequest += 1;
    const request = latestRequest;
    useFaceClassesStore.setState(shared => ({
        projectId,
        status: 'loading',
        // 読み直しの間も、同じ案件の一覧は出したままにする
        classes: shared.projectId === projectId ? shared.classes : NO_CLASSES,
    }));
    try {
        const data = await faceClassesApi.get(projectId);
        if (request !== latestRequest) return;
        useFaceClassesStore.setState({ projectId, status: 'ready', classes: data.classes ?? NO_CLASSES });
    } catch {
        if (request !== latestRequest) return;
        // 読めなかったことは使う側が画面に出す（一覧が空のまま「区分が無い」と見せない）
        useFaceClassesStore.setState({ status: 'failed' });
    }
}

/**
 * 「型枠の区分と範囲」の画面が読んだ・保存した一覧を共有する。
 * 別の案件の一覧を見ている最中に遅れて届いた結果は捨てる
 */
export function shareFaceClasses(projectId: string, data: Pick<FaceClassesResponse, 'classes'>): void {
    const shared = useFaceClassesStore.getState();
    if (shared.projectId !== null && shared.projectId !== projectId) return;
    latestRequest += 1;
    useFaceClassesStore.setState({ projectId, status: 'ready', classes: data.classes ?? NO_CLASSES });
}

export interface FaceClassesState {
    /** 最初からある 2 つ＋案件で足した区分。読めていない間は空 */
    classes: FaceClassEntry[];
    status: FaceClassesStatus;
    /** 読み込みに失敗した時のやり直し */
    reload: () => void;
}

/** 案件の区分の一覧。projectId が無い間は何も読まない */
export function useFaceClasses(projectId: string | null | undefined): FaceClassesState {
    const shared = useFaceClassesStore();

    useEffect(() => {
        if (!projectId) return;
        const now = useFaceClassesStore.getState();
        // 読めている・読んでいる最中なら読まない。失敗の後は、使う画面を開き直した時にもう一度読む
        if (now.projectId === projectId && (now.status === 'ready' || now.status === 'loading')) return;
        void loadFaceClasses(projectId);
    }, [projectId]);

    const reload = useCallback(() => {
        if (projectId) void loadFaceClasses(projectId);
    }, [projectId]);

    const current = !!projectId && shared.projectId === projectId;
    return {
        classes: current ? shared.classes : NO_CLASSES,
        status: current ? shared.status : 'idle',
        reload,
    };
}
