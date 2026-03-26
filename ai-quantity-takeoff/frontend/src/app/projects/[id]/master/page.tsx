'use client';

import React, { useState } from 'react';
import useSWR, { mutate } from 'swr';
import { useParams, useRouter } from 'next/navigation';
import { Plus, ArrowLeft } from 'lucide-react';
import MemberMasterList from '@/components/MemberMasterList';
import MemberMasterEditor from '@/components/MemberMasterEditor';
import { fetchMemberMasters, createMemberMaster, updateMemberMaster, deleteMemberMaster } from '@/api/master';
import { MemberMaster, MemberMasterCreate, MemberMasterUpdate } from '@/types/master';

export default function MemberMasterPage() {
    const params = useParams();
    const router = useRouter();
    const projectId = params.id as string;

    const { data: members, error, isLoading } = useSWR(
        projectId ? ['memberMasters', projectId] : null,
        () => fetchMemberMasters(projectId)
    );

    const [isEditorOpen, setIsEditorOpen] = useState(false);
    const [editingMember, setEditingMember] = useState<MemberMaster | null>(null);

    const handleCreate = () => {
        setEditingMember(null);
        setIsEditorOpen(true);
    };

    const handleEdit = (member: MemberMaster) => {
        setEditingMember(member);
        setIsEditorOpen(true);
    };

    const handleDelete = async (id: string) => {
        if (!confirm('本当にこの部材マスターを削除しますか？\n（関連付けられている空間データのリンクも解除されます）')) {
            return;
        }
        try {
            await deleteMemberMaster(id);
            mutate(['memberMasters', projectId]);
        } catch (err) {
            alert('削除に失敗しました');
            console.error(err);
        }
    };

    const handleSave = async (data: MemberMasterCreate | MemberMasterUpdate) => {
        try {
            if (editingMember) {
                await updateMemberMaster(editingMember.id, data);
            } else {
                await createMemberMaster(data as MemberMasterCreate);
            }
            mutate(['memberMasters', projectId]);
            setIsEditorOpen(false);
        } catch (err) {
            console.error(err);
            throw err; // Editor側でキャッチさせる
        }
    };

    return (
        <div className="flex flex-col h-screen bg-gray-950 text-white">
            {/* ヘッダー */}
            <header className="h-14 border-b border-gray-800 flex items-center justify-between px-4 bg-gray-900">
                <div className="flex items-center gap-4">
                    <button
                        onClick={() => router.push(`/projects/${projectId}/cad`)}
                        className="p-2 hover:bg-gray-800 rounded-full text-gray-400 hover:text-white transition-colors"
                        title="CAD画面に戻る"
                    >
                        <ArrowLeft className="w-5 h-5" />
                    </button>
                    <h1 className="text-lg font-bold flex items-center gap-2">
                        <span>📚</span>
                        <span>部材マスター管理</span>
                    </h1>
                </div>
                <button
                    onClick={handleCreate}
                    className="flex items-center gap-2 px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-bold rounded shadow transition-colors"
                >
                    <Plus className="w-4 h-4" />
                    新規部材追加
                </button>
            </header>

            {/* コンテンツ */}
            <main className="flex-1 overflow-hidden p-4">
                {error ? (
                    <div className="p-8 text-center text-red-400 bg-red-900/10 rounded border border-red-900">
                        データの取得に失敗しました: {error.message}
                    </div>
                ) : (
                    <MemberMasterList
                        members={members || []}
                        isLoading={isLoading}
                        onEdit={handleEdit}
                        onDelete={handleDelete}
                    />
                )}
            </main>

            {/* 編集ダイアログ */}
            <MemberMasterEditor
                project_id={projectId}
                initialData={editingMember}
                isOpen={isEditorOpen}
                onClose={() => setIsEditorOpen(false)}
                onSave={handleSave}
            />
        </div>
    );
}
