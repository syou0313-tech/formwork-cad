/**
 * 取り消し・やり直しのキーボード操作だけを担当する（処理はストア）
 * Ctrl+Z: 元に戻す / Ctrl+Y・Ctrl+Shift+Z: やり直す（Mac は Command）
 *
 * 入力欄の中の Ctrl+Z はその入力欄の取り消しのまま。奪うと、打った文字を戻すつもりが
 * 別の部材を書き換える。表のセルは選択中も本物の入力欄にフォーカスがあるので、
 * 編集に入っていない時（data-mode="select"）は入力中として扱わない。
 *
 * モーダルや確認画面が開いている間は効かせない。裏の部材の保存値が、見ているフォームと黙ってずれる。
 */
'use client';

import { useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';

const NON_TEXT_INPUT_TYPES = new Set(['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'file', 'color']);

function isTextEditing(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const editableAttr = target.closest('[contenteditable]')?.getAttribute('contenteditable');
    if (target.isContentEditable || (editableAttr != null && editableAttr !== 'false')) return true;
    if (target.tagName === 'TEXTAREA' || target.tagName === 'SELECT') return true;
    if (target.tagName !== 'INPUT') return false;
    const input = target as HTMLInputElement;
    if (input.dataset.mode === 'select') return false;
    return !NON_TEXT_INPUT_TYPES.has(input.type);
}

/** 画面全体を覆うモーダルや確認画面が開いているか。この製品のモーダルは aria-modal を持たないものもある */
function isModalOpen(): boolean {
    return Array.from(document.querySelectorAll('[aria-modal="true"], .fixed.inset-0')).some(element => {
        const style = window.getComputedStyle(element);
        return style.display !== 'none' && style.pointerEvents !== 'none';
    });
}

export function useUndoRedo() {
    const undoMemberEdit = useProjectStore(s => s.undoMemberEdit);
    const redoMemberEdit = useProjectStore(s => s.redoMemberEdit);

    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            if (!(e.ctrlKey || e.metaKey) || e.altKey || e.isComposing) return;
            const key = e.key.toLowerCase();
            const isUndo = key === 'z' && !e.shiftKey;
            const isRedo = (key === 'y' && !e.shiftKey) || (key === 'z' && e.shiftKey);
            if (!isUndo && !isRedo) return;
            if (isTextEditing(e.target)) return;
            // 既定の動作も止める。止めないと、フォーカスのない欄の打鍵までブラウザが黙って戻す
            e.preventDefault();
            if (isModalOpen()) return;
            if (isUndo) void undoMemberEdit();
            else void redoMemberEdit();
        };
        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [undoMemberEdit, redoMemberEdit]);
}

/** 未送信の入力がある間にタブを閉じようとしたら警告する */
export function useUnsavedGuard() {
    useEffect(() => {
        const onBeforeUnload = (e: BeforeUnloadEvent) => {
            if (!useProjectStore.getState().hasPendingSaves) return;
            e.preventDefault();
            e.returnValue = '';
        };
        window.addEventListener('beforeunload', onBeforeUnload);
        return () => window.removeEventListener('beforeunload', onBeforeUnload);
    }, []);
}
