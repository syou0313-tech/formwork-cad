'use client';

import React from 'react';
import type { AiStatusState } from '@/hooks/useAiStatus';
import { useAuthStore } from '@/store/useAuthStore';

const ADMIN_ROLES = new Set(['owner', 'admin']);

const formatExpiry = (iso: string) =>
    `${new Date(iso).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })} JST`;

/** 図面の取込の入口に、AI の読み取りが使えない理由と代わりの手段を出す */
export const AiStatusNotice: React.FC<{ state: AiStatusState }> = ({ state }) => {
    const role = useAuthStore(s => s.user?.role);
    const { status, failed } = state;

    if (failed) {
        return (
            <div role="status" className="w-full text-left text-xs text-gray-400 border border-gray-700 rounded px-3 py-2">
                AI の読み取りが使えるかを確かめられませんでした。開始後に失敗することがあります。
            </div>
        );
    }
    if (!status) return null;

    if (!status.available) {
        return (
            <div role="alert" aria-label="AI の読み取りは使えません"
                className="w-full text-left text-xs text-red-100 bg-red-950/60 border border-red-700 rounded px-3 py-2 space-y-1">
                <div className="font-bold">
                    AI の読み取りは今使えません: {status.message}
                    {status.reason === 'expired' && status.expires_at && `（期限 ${formatExpiry(status.expires_at)}）`}
                </div>
                <div>
                    管理画面の「🤖 AI」でキーを更新すると使えます（管理者の操作です。権限がなければ管理者に依頼してください）。今すぐ入力するには、
                    DXF ファイルの取込か、部材一覧の表への入力・貼り付けをご利用ください。
                </div>
            </div>
        );
    }
    if (status.expires_soon && status.expires_at && ADMIN_ROLES.has(role ?? '')) {
        return (
            <div role="status" className="w-full text-left text-xs text-amber-100 bg-amber-950/50 border border-amber-700 rounded px-3 py-2">
                AI のキーの期限が近づいています（{formatExpiry(status.expires_at)}）。
                切れると読み取りが止まるので、管理画面の「🤖 AI」で更新してください。
            </div>
        );
    }
    return null;
};
