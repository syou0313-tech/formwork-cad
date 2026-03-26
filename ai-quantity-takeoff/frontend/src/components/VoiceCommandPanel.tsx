/**
 * VoiceCommandPanel - 音声操作パネル
 * 
 * 機能:
 * - Web Speech API を使用した音声認識
 * - 音声コマンドの実行
 * - 音声フィードバック
 * - コマンド履歴の表示
 */

'use client';

import React, { useState, useEffect, useRef } from 'react';
import { Mic, MicOff, Volume2, List } from 'lucide-react';

interface VoiceCommand {
    command: string;
    timestamp: Date;
    recognized: string;
    executed: boolean;
}

interface VoiceCommandPanelProps {
    onCommand?: (command: string) => void;
    onClose?: () => void;
}

// 音声コマンドのマッピング
const COMMAND_PATTERNS: Record<string, RegExp[]> = {
    'export_csv': [/CSV.*エクスポート/, /エクスポート.*CSV/, /書き出し/],
    'show_summary': [/集計.*表示/, /サマリー.*表示/, /まとめ.*表示/],
    'show_measurement': [/測定.*ツール/, /計測.*開始/, /距離.*測定/],
    'show_history': [/履歴.*表示/, /ログ.*表示/, /操作.*履歴/],
    'filter_column': [/柱.*フィルター/, /柱.*絞り込み/],
    'filter_beam': [/梁.*フィルター/, /梁.*絞り込み/],
    'filter_wall': [/壁.*フィルター/, /壁.*絞り込み/],
    'filter_slab': [/スラブ.*フィルター/, /スラブ.*絞り込み/],
    'clear_filter': [/フィルター.*クリア/, /フィルター.*解除/, /全て.*表示/],
    'help': [/ヘルプ/, /使い方/, /コマンド.*一覧/]
};

// コマンドの説明
const COMMAND_DESCRIPTIONS: Record<string, string> = {
    'export_csv': 'CSVをエクスポート',
    'show_summary': '集計パネルを表示',
    'show_measurement': '測定ツールを表示',
    'show_history': '操作履歴を表示',
    'filter_column': '柱でフィルター',
    'filter_beam': '梁でフィルター',
    'filter_wall': '壁でフィルター',
    'filter_slab': 'スラブでフィルター',
    'clear_filter': 'フィルターをクリア',
    'help': 'ヘルプを表示'
};

export const VoiceCommandPanel: React.FC<VoiceCommandPanelProps> = ({
    onCommand,
    onClose
}) => {
    const [isListening, setIsListening] = useState(false);
    const [transcript, setTranscript] = useState('');
    const [commands, setCommands] = useState<VoiceCommand[]>([]);
    const [showCommands, setShowCommands] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const recognitionRef = useRef<any>(null);

    // Web Speech API の初期化
    useEffect(() => {
        if (typeof window === 'undefined') return;

        const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

        if (!SpeechRecognition) {
            setError('お使いのブラウザは音声認識に対応していません。Chrome または Edge をご利用ください。');
            return;
        }

        const recognition = new SpeechRecognition();
        recognition.lang = 'ja-JP';
        recognition.continuous = false;
        recognition.interimResults = false;

        recognition.onresult = (event: any) => {
            const result = event.results[0][0].transcript;
            setTranscript(result);
            processCommand(result);
        };

        recognition.onerror = (event: any) => {
            console.error('Speech recognition error:', event.error);
            setError(`音声認識エラー: ${event.error}`);
            setIsListening(false);
        };

        recognition.onend = () => {
            setIsListening(false);
        };

        recognitionRef.current = recognition;

        return () => {
            if (recognitionRef.current) {
                recognitionRef.current.stop();
            }
        };
    }, []);

    // コマンドを処理
    const processCommand = (text: string) => {
        let matchedCommand: string | null = null;

        // コマンドパターンにマッチするか確認
        for (const [command, patterns] of Object.entries(COMMAND_PATTERNS)) {
            for (const pattern of patterns) {
                if (pattern.test(text)) {
                    matchedCommand = command;
                    break;
                }
            }
            if (matchedCommand) break;
        }

        const newCommand: VoiceCommand = {
            command: matchedCommand || 'unknown',
            timestamp: new Date(),
            recognized: text,
            executed: matchedCommand !== null
        };

        setCommands([newCommand, ...commands].slice(0, 10)); // 最新10件を保持

        if (matchedCommand) {
            // 音声フィードバック
            speak(`${COMMAND_DESCRIPTIONS[matchedCommand]}を実行します`);

            // コマンドを実行
            onCommand?.(matchedCommand);
        } else {
            speak('コマンドが認識できませんでした');
        }
    };

    // 音声フィードバック
    const speak = (text: string) => {
        if (typeof window === 'undefined') return;

        const utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = 'ja-JP';
        utterance.rate = 1.2; // 少し速めに
        window.speechSynthesis.speak(utterance);
    };

    // 音声認識の開始/停止
    const toggleListening = () => {
        if (!recognitionRef.current) return;

        if (isListening) {
            recognitionRef.current.stop();
            setIsListening(false);
        } else {
            setTranscript('');
            setError(null);
            recognitionRef.current.start();
            setIsListening(true);
        }
    };

    return (
        <div className="fixed top-20 right-4 z-30 w-80 bg-white rounded-lg shadow-xl border border-gray-200">
            {/* ヘッダー */}
            <div className="p-3 border-b border-gray-200 bg-gradient-to-r from-purple-50 to-blue-50 rounded-t-lg">
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <Volume2 className="w-5 h-5 text-purple-600" />
                        <h3 className="font-semibold text-gray-800">🎤 音声操作</h3>
                    </div>
                    <div className="flex gap-1">
                        <button
                            onClick={() => setShowCommands(!showCommands)}
                            className="p-1 text-gray-600 hover:text-purple-600 rounded hover:bg-white"
                            title="コマンド一覧"
                        >
                            <List className="w-4 h-4" />
                        </button>
                        {onClose && (
                            <button
                                onClick={onClose}
                                className="p-1 text-gray-600 hover:text-red-500 rounded hover:bg-white"
                            >
                                ×
                            </button>
                        )}
                    </div>
                </div>
            </div>

            {/* コンテンツ */}
            <div className="p-4">
                {/* エラー表示 */}
                {error && (
                    <div className="mb-3 p-3 bg-red-50 border border-red-200 rounded text-sm text-red-700">
                        {error}
                    </div>
                )}

                {/* 音声認識ボタン */}
                <button
                    onClick={toggleListening}
                    disabled={!!error}
                    className={`w-full p-4 rounded-lg transition-all ${isListening
                            ? 'bg-red-500 hover:bg-red-600 text-white animate-pulse'
                            : 'bg-purple-600 hover:bg-purple-700 text-white'
                        } disabled:bg-gray-300 disabled:cursor-not-allowed`}
                >
                    <div className="flex items-center justify-center gap-2">
                        {isListening ? (
                            <>
                                <MicOff className="w-6 h-6" />
                                <span className="font-medium">停止</span>
                            </>
                        ) : (
                            <>
                                <Mic className="w-6 h-6" />
                                <span className="font-medium">音声入力を開始</span>
                            </>
                        )}
                    </div>
                </button>

                {/* 認識結果 */}
                {transcript && (
                    <div className="mt-3 p-3 bg-blue-50 border border-blue-200 rounded">
                        <p className="text-sm text-gray-600 mb-1">認識結果:</p>
                        <p className="text-sm font-medium text-gray-800">{transcript}</p>
                    </div>
                )}

                {/* コマンド一覧 */}
                {showCommands && (
                    <div className="mt-3 p-3 bg-gray-50 border border-gray-200 rounded">
                        <h4 className="text-sm font-semibold text-gray-700 mb-2">利用可能なコマンド:</h4>
                        <div className="space-y-1 text-xs text-gray-600">
                            {Object.entries(COMMAND_DESCRIPTIONS).map(([cmd, desc]) => (
                                <div key={cmd} className="flex justify-between">
                                    <span className="text-purple-600">「{desc}」</span>
                                </div>
                            ))}
                        </div>
                    </div>
                )}

                {/* コマンド履歴 */}
                {commands.length > 0 && (
                    <div className="mt-3">
                        <h4 className="text-sm font-semibold text-gray-700 mb-2">履歴:</h4>
                        <div className="space-y-1 max-h-40 overflow-y-auto">
                            {commands.map((cmd, index) => (
                                <div
                                    key={index}
                                    className={`p-2 rounded text-xs ${cmd.executed
                                            ? 'bg-green-50 border border-green-200'
                                            : 'bg-red-50 border border-red-200'
                                        }`}
                                >
                                    <div className="flex justify-between items-start">
                                        <span className="text-gray-700">{cmd.recognized}</span>
                                        <span className={cmd.executed ? 'text-green-600' : 'text-red-600'}>
                                            {cmd.executed ? '✓' : '✗'}
                                        </span>
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                )}
            </div>

            {/* ヒント */}
            <div className="p-3 bg-gray-50 border-t border-gray-200 rounded-b-lg text-xs text-gray-500">
                💡 「CSVをエクスポート」「集計を表示」などと話しかけてください
            </div>
        </div>
    );
};

export default VoiceCommandPanel;
