/**
 * AIFeedbackPanel - AI検出結果に対するフィードバック機能
 * 
 * 機能:
 * - 選択中の部材に対して「承認」「否認」「修正」ボタンを表示
 * - 修正の場合は修正内容をテキストで入力
 * - フィードバックをバックエンドAPIに送信
 * - フィードバック履歴を表示
 */

'use client';

import React, { useState } from 'react';
import { ThumbsUp, ThumbsDown, Edit, Send, CheckCircle } from 'lucide-react';

// 型定義
interface Object3D {
    id: string;
    type: 'column' | 'beam' | 'wall' | 'slab';
    position: [number, number, number];
    confidence: number;
    created_by: 'AI' | 'USER';
    layer?: 'L1_AI' | 'L2_CONFIRMED';
}

interface Feedback {
    elementId: string;
    action: 'approve' | 'reject' | 'modify';
    comment?: string;
    modifiedData?: Partial<Object3D>;
}

interface AIFeedbackPanelProps {
    selectedElement: Object3D | null;
    onFeedbackSubmit: (feedback: Feedback) => Promise<void>;
}

export const AIFeedbackPanel: React.FC<AIFeedbackPanelProps> = ({
    selectedElement,
    onFeedbackSubmit,
}) => {
    const [selectedAction, setSelectedAction] = useState<'approve' | 'reject' | 'modify' | null>(null);
    const [comment, setComment] = useState('');
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [submitSuccess, setSubmitSuccess] = useState(false);

    // AI検出部材でない場合は表示しない
    if (!selectedElement || selectedElement.created_by !== 'AI') {
        return null;
    }

    // フィードバック送信ハンドラー
    const handleSubmit = async () => {
        if (!selectedAction) return;

        setIsSubmitting(true);
        setSubmitSuccess(false);

        try {
            const feedback: Feedback = {
                elementId: selectedElement.id,
                action: selectedAction,
                comment: comment || undefined,
            };

            await onFeedbackSubmit(feedback);

            setSubmitSuccess(true);
            setComment('');
            setSelectedAction(null);

            // 3秒後に成功メッセージを非表示
            setTimeout(() => setSubmitSuccess(false), 3000);
        } catch (error) {
            console.error('❌ Error submitting feedback:', error);
        } finally {
            setIsSubmitting(false);
        }
    };

    // 信頼度のラベル
    const getConfidenceLabel = (confidence: number): string => {
        if (confidence >= 0.8) return '高信頼';
        if (confidence >= 0.5) return '中信頼';
        return '低信頼';
    };

    // 信頼度の色
    const getConfidenceColor = (confidence: number): string => {
        if (confidence >= 0.8) return 'text-green-600';
        if (confidence >= 0.5) return 'text-yellow-600';
        return 'text-red-600';
    };

    return (
        <div className="border-t border-gray-700 p-4 bg-gray-800">
            {/* ヘッダー */}
            <div className="mb-3">
                <h3 className="text-sm font-semibold text-white mb-1">🤖 AI検出フィードバック</h3>
                <div className="flex items-center gap-2 text-xs">
                    <span className="text-gray-400">信頼度:</span>
                    <span className={`font-semibold ${getConfidenceColor(selectedElement.confidence)}`}>
                        {getConfidenceLabel(selectedElement.confidence)} ({(selectedElement.confidence * 100).toFixed(0)}%)
                    </span>
                </div>
            </div>

            {/* アクションボタン */}
            <div className="grid grid-cols-3 gap-2 mb-3">
                <button
                    onClick={() => setSelectedAction('approve')}
                    className={`flex flex-col items-center justify-center p-3 rounded transition-colors ${selectedAction === 'approve'
                            ? 'bg-green-600 text-white'
                            : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                    disabled={isSubmitting}
                >
                    <ThumbsUp className="w-5 h-5 mb-1" />
                    <span className="text-xs">承認</span>
                </button>

                <button
                    onClick={() => setSelectedAction('reject')}
                    className={`flex flex-col items-center justify-center p-3 rounded transition-colors ${selectedAction === 'reject'
                            ? 'bg-red-600 text-white'
                            : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                    disabled={isSubmitting}
                >
                    <ThumbsDown className="w-5 h-5 mb-1" />
                    <span className="text-xs">否認</span>
                </button>

                <button
                    onClick={() => setSelectedAction('modify')}
                    className={`flex flex-col items-center justify-center p-3 rounded transition-colors ${selectedAction === 'modify'
                            ? 'bg-blue-600 text-white'
                            : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                    disabled={isSubmitting}
                >
                    <Edit className="w-5 h-5 mb-1" />
                    <span className="text-xs">修正</span>
                </button>
            </div>

            {/* コメント入力 */}
            {selectedAction && (
                <div className="mb-3">
                    <label className="block text-xs text-gray-400 mb-1">
                        コメント (任意)
                    </label>
                    <textarea
                        value={comment}
                        onChange={(e) => setComment(e.target.value)}
                        placeholder={
                            selectedAction === 'approve'
                                ? '承認理由を入力...'
                                : selectedAction === 'reject'
                                    ? '否認理由を入力...'
                                    : '修正内容を入力...'
                        }
                        className="w-full px-3 py-2 bg-gray-700 border border-gray-600 rounded text-white text-sm focus:outline-none focus:border-blue-500 resize-none"
                        rows={3}
                        disabled={isSubmitting}
                    />
                </div>
            )}

            {/* 送信ボタン */}
            {selectedAction && (
                <button
                    onClick={handleSubmit}
                    disabled={isSubmitting}
                    className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 text-white font-medium rounded transition-colors disabled:cursor-not-allowed"
                >
                    {isSubmitting ? (
                        <>
                            <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                            <span>送信中...</span>
                        </>
                    ) : (
                        <>
                            <Send className="w-4 h-4" />
                            <span>フィードバックを送信</span>
                        </>
                    )}
                </button>
            )}

            {/* 成功メッセージ */}
            {submitSuccess && (
                <div className="mt-3 p-3 bg-green-900/30 border border-green-500 rounded flex items-center gap-2 text-sm text-green-300">
                    <CheckCircle className="w-4 h-4" />
                    <span>フィードバックを送信しました</span>
                </div>
            )}

            {/* ヒント */}
            {!selectedAction && (
                <div className="mt-3 p-2 bg-gray-700 rounded text-xs text-gray-400">
                    💡 AI検出結果を確認し、フィードバックを送信してください。
                    フィードバックはAIの精度向上に役立ちます。
                </div>
            )}
        </div>
    );
};

export default AIFeedbackPanel;
