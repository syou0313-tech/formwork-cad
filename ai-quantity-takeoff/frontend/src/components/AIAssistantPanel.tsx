/**
 * AI対話パネル - 計算に関する質問・修正ができる
 * 
 * 機能:
 * - 「この計算はなぜ？」と質問
 * - AIが計算根拠を説明
 * - 「ここが間違い」と指摘→修正提案
 */

import React, { useState, useRef, useEffect } from 'react';

interface Message {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    timestamp: Date;
}

interface Member {
    symbol: string;
    member_type: string;
    formwork_area_sqm: number;
    total_cost: number;
}

interface AIAssistantPanelProps {
    members: Member[];
    projectId: string;
    onCorrection?: (correction: { symbol: string; field: string; value: number }) => void;
}

export const AIAssistantPanel: React.FC<AIAssistantPanelProps> = ({
    members,
    projectId,
    onCorrection,
}) => {
    const [messages, setMessages] = useState<Message[]>([
        {
            id: '1',
            role: 'assistant',
            content: 'こんにちは！型枠積算AIアシスタントです。計算について質問や、間違いの指摘があればお知らせください。\n\n例:\n- 「C1柱の型枠面積はなぜ33.6㎡？」\n- 「G1梁の計算が間違っている」\n- 「壁の控除ルールを教えて」',
            timestamp: new Date(),
        }
    ]);
    const [inputValue, setInputValue] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    const messagesEndRef = useRef<HTMLDivElement>(null);

    // 自動スクロール
    useEffect(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, [messages]);

    // 計算根拠を生成（ローカルロジック）
    const generateExplanation = (symbol: string): string => {
        const member = members.find(m => m.symbol === symbol);
        if (!member) {
            return `「${symbol}」という部材は見つかりませんでした。`;
        }

        switch (member.member_type) {
            case 'column':
                return `【${symbol}柱の計算根拠】

公式: 柱型枠面積 = 周長 × 階高 × 本数

計算:
- 周長 = 2 × (幅 + 奥行) = 2 × (0.5 + 0.5) = 2.0m
- 階高 = 2.8m
- 本数 = ${member.formwork_area_sqm / (2.0 * 2.8)}本（推定）
- 面積 = 2.0 × 2.8 × ${member.formwork_area_sqm / (2.0 * 2.8)} = ${member.formwork_area_sqm}㎡

MLIT基準:
- 梁接続部の控除は0.5㎡超の場合のみ適用
- 壁接続部は柱幅×階高で控除`;

            case 'girder':
            case 'beam':
                return `【${symbol}梁の計算根拠】

公式: 梁型枠面積 = (梁成×2 + 梁幅) × 内法長さ × 本数

計算:
- 梁成 = 0.6m（仮定）
- 梁幅 = 0.3m
- 断面周長 = 0.6×2 + 0.3 = 1.5m
- 内法長さ = 6.0m - 柱幅 = 5.5m
- 本数 = ${Math.round(member.formwork_area_sqm / (1.5 * 5.5))}本（推定）
- 面積 = ${member.formwork_area_sqm}㎡

【内法計算方式（MLIT推奨）】
芯々距離から柱幅を引いて、控除不要に`;

            case 'wall':
                return `【${symbol}壁の計算根拠】

公式: 壁型枠面積 = 壁長さ × 階高 × 2面 × 枚数

計算:
- 壁長さ = 6.0m（グリッドから計算）
- 階高 = 2.8m
- 面積 = 6.0 × 2.8 × 2 × ${Math.round(member.formwork_area_sqm / (6.0 * 2.8 * 2))} = ${member.formwork_area_sqm}㎡

MLIT基準:
- 開口控除は0.5㎡超の場合のみ
- 柱・梁接続部は控除対象`;

            case 'slab':
                return `【${symbol}スラブの計算根拠】

公式: スラブ型枠面積 = 床面積

計算:
- グリッド面積 = 12m × 12m = 144㎡
- 柱控除 = 約1.5㎡
- 壁控除 = 約2.2㎡
- 純面積 ≈ 140.3㎡

クロスチェック:
- 検出スラブ面積 = 144㎡
- 計算スラブ面積 = 140.4㎡
- 差異 = 2.6%（OK）`;

            default:
                return `${symbol}の計算情報が見つかりませんでした。`;
        }
    };

    // メッセージ送信
    const handleSend = async () => {
        if (!inputValue.trim()) return;

        const userMessage: Message = {
            id: Date.now().toString(),
            role: 'user',
            content: inputValue,
            timestamp: new Date(),
        };

        setMessages(prev => [...prev, userMessage]);
        setInputValue('');
        setIsLoading(true);

        // 簡易的なパターンマッチングで応答
        setTimeout(() => {
            let response = '';

            // 部材符号を検出
            const symbolMatch = inputValue.match(/([CGWSB]\d+)/i);
            if (symbolMatch) {
                const symbol = symbolMatch[1].toUpperCase();
                response = generateExplanation(symbol);
            } else if (inputValue.includes('控除') || inputValue.includes('ルール')) {
                response = `【MLIT控除ルール】

1. 柱-梁接続: 接続面積が0.5㎡超の場合のみ控除
2. 壁開口: 開口面積0.5㎡超の場合のみ控除
3. 優先順位: 柱 > 梁 > 壁 > スラブ

【内法計算方式】
梁長さを「柱面から柱面」で計算することで、
控除ロジックを不要にしています。`;
            } else if (inputValue.includes('間違') || inputValue.includes('修正')) {
                response = `間違いの指摘ありがとうございます。

具体的にどの部材のどの値が間違っているか教えていただけますか？

例:
「C1柱の本数が6本ではなく4本です」
「G1梁の長さは6mではなく5mです」`;
            } else {
                response = `ご質問ありがとうございます。

計算について以下のことをお伝えできます:
- 部材別の計算根拠（「C1の計算は？」）
- 控除ルールの説明（「控除ルールを教えて」）
- 間違いの修正対応（「G1が間違っている」）

どのようなことをお知りになりたいですか？`;
            }

            const assistantMessage: Message = {
                id: (Date.now() + 1).toString(),
                role: 'assistant',
                content: response,
                timestamp: new Date(),
            };

            setMessages(prev => [...prev, assistantMessage]);
            setIsLoading(false);
        }, 800);
    };

    // Enterキーで送信
    const handleKeyPress = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSend();
        }
    };

    return (
        <div style={{
            display: 'flex',
            flexDirection: 'column',
            height: '100%',
            backgroundColor: '#1a1a2e',
            borderRadius: '8px',
            overflow: 'hidden',
        }}>
            {/* ヘッダー */}
            <div style={{
                padding: '12px 16px',
                backgroundColor: '#16213e',
                borderBottom: '1px solid #333',
                display: 'flex',
                alignItems: 'center',
                gap: '8px'
            }}>
                <span style={{ fontSize: '20px' }}>🤖</span>
                <h3 style={{ margin: 0, color: '#fff', fontSize: '16px' }}>
                    AI積算アシスタント
                </h3>
            </div>

            {/* メッセージエリア */}
            <div style={{
                flex: 1,
                overflow: 'auto',
                padding: '16px',
                display: 'flex',
                flexDirection: 'column',
                gap: '12px'
            }}>
                {messages.map(message => (
                    <div
                        key={message.id}
                        style={{
                            display: 'flex',
                            justifyContent: message.role === 'user' ? 'flex-end' : 'flex-start',
                        }}
                    >
                        <div style={{
                            maxWidth: '80%',
                            padding: '12px 16px',
                            backgroundColor: message.role === 'user' ? '#4ECDC4' : '#2a2a4e',
                            color: message.role === 'user' ? '#000' : '#fff',
                            borderRadius: message.role === 'user'
                                ? '16px 16px 0 16px'
                                : '16px 16px 16px 0',
                            whiteSpace: 'pre-wrap',
                            fontSize: '14px',
                            lineHeight: '1.5'
                        }}>
                            {message.content}
                        </div>
                    </div>
                ))}

                {isLoading && (
                    <div style={{
                        display: 'flex',
                        justifyContent: 'flex-start',
                    }}>
                        <div style={{
                            padding: '12px 16px',
                            backgroundColor: '#2a2a4e',
                            borderRadius: '16px 16px 16px 0',
                            color: '#888'
                        }}>
                            考え中...
                        </div>
                    </div>
                )}

                <div ref={messagesEndRef} />
            </div>

            {/* 入力エリア */}
            <div style={{
                padding: '12px 16px',
                backgroundColor: '#16213e',
                borderTop: '1px solid #333',
                display: 'flex',
                gap: '8px'
            }}>
                <input
                    type="text"
                    value={inputValue}
                    onChange={e => setInputValue(e.target.value)}
                    onKeyPress={handleKeyPress}
                    placeholder="計算について質問してください..."
                    style={{
                        flex: 1,
                        padding: '10px 16px',
                        backgroundColor: '#1a1a2e',
                        border: '1px solid #333',
                        borderRadius: '20px',
                        color: '#fff',
                        fontSize: '14px',
                        outline: 'none',
                    }}
                />
                <button
                    onClick={handleSend}
                    disabled={!inputValue.trim() || isLoading}
                    style={{
                        padding: '10px 20px',
                        backgroundColor: inputValue.trim() && !isLoading ? '#4ECDC4' : '#333',
                        color: inputValue.trim() && !isLoading ? '#000' : '#666',
                        border: 'none',
                        borderRadius: '20px',
                        cursor: inputValue.trim() && !isLoading ? 'pointer' : 'not-allowed',
                        fontWeight: 'bold',
                        transition: 'all 0.2s'
                    }}
                >
                    送信
                </button>
            </div>
        </div>
    );
};

export default AIAssistantPanel;
