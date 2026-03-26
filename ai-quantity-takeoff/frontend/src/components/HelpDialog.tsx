import React from 'react';
import { X, HelpCircle, Keyboard, MousePointer } from 'lucide-react';

interface HelpDialogProps {
    isOpen: boolean;
    onClose: () => void;
}

export default function HelpDialog({ isOpen, onClose }: HelpDialogProps) {
    if (!isOpen) return null;

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
            <div className="bg-white rounded-lg shadow-xl w-full max-w-2xl p-6 animate-in fade-in zoom-in-95 duration-200 max-h-[90vh] overflow-y-auto">
                <div className="flex justify-between items-center mb-6 border-b pb-4">
                    <div className="flex items-center gap-2 text-gray-800">
                        <HelpCircle className="w-6 h-6 text-blue-600" />
                        <h2 className="text-xl font-bold">ヘルプ & ショートカット</h2>
                    </div>
                    <button onClick={onClose} className="text-gray-500 hover:text-gray-700 transition-colors" title="閉じる" aria-label="ヘルプを閉じる">
                        <X className="w-6 h-6" />
                    </button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
                    {/* Keyboard Shortcuts */}
                    <div>
                        <div className="flex items-center gap-2 mb-4 text-gray-700 font-semibold">
                            <Keyboard className="w-5 h-5" />
                            <h3>キーボードショートカット</h3>
                        </div>
                        <div className="space-y-3">
                            <ShortcutItem k="Ctrl+S" desc="プロジェクトを保存" />
                            <ShortcutItem k="Esc" desc="選択解除 / ツールキャンセル" />
                            <ShortcutItem k="Space" desc="一時的にパンモード（押している間）" />
                            <ShortcutItem k="1" desc="選択ツールに切り替え" />
                            <ShortcutItem k="2" desc="矩形ツールに切り替え" />
                            <ShortcutItem k="3" desc="ポリゴンツールに切り替え" />
                            <ShortcutItem k="4" desc="測定ツールに切り替え" />
                            <ShortcutItem k="5-9" desc="その他のツールに切り替え" />
                            <ShortcutItem k="Del" desc="選択した図形の削除" />
                        </div>
                    </div>

                    {/* Mouse Operations */}
                    <div>
                        <div className="flex items-center gap-2 mb-4 text-gray-700 font-semibold">
                            <MousePointer className="w-5 h-5" />
                            <h3>マウス操作 (JW_CAD風)</h3>
                        </div>
                        <ul className="space-y-3 text-sm text-gray-600">
                            <li className="flex items-start gap-2">
                                <span className="font-bold min-w-[60px] text-right">左クリック</span>
                                <span>任意点 (Free Point) 指示 / 選択</span>
                            </li>
                            <li className="flex items-start gap-2">
                                <span className="font-bold min-w-[60px] text-right">右クリック</span>
                                <span>読取点 (Snap Point) 指示</span>
                            </li>
                            <li className="flex items-start gap-2">
                                <span className="font-bold min-w-[60px] text-right">両押し</span>
                                <span>拡大ズーム (現在の位置を中心に)</span>
                            </li>
                            <li className="flex items-start gap-2">
                                <span className="font-bold min-w-[60px] text-right">Wクリック</span>
                                <span>ポリゴン描画の完了 / 編集モード</span>
                            </li>
                            <li className="flex items-start gap-2">
                                <span className="font-bold min-w-[60px] text-right">ドラッグ</span>
                                <span>パン操作 (ホイール押し込みも可)</span>
                            </li>
                        </ul>
                    </div>
                </div>

                <div className="mt-8 border-t pt-6">
                    <h3 className="text-sm font-semibold text-gray-700 mb-2">ヒント</h3>
                    <ul className="list-disc list-inside text-sm text-gray-600 space-y-1">
                        <li>図面上の交点や端点を右クリックすると、正確にスナップできます。</li>
                        <li>ポリゴン・矩形には「控除」属性を設定して、面積計算から除外できます（右クリックメニュー）。</li>
                        <li>距離キャリブレーションを行ってから計測してください。</li>
                    </ul>
                </div>

                <div className="mt-6 flex justify-end">
                    <button
                        onClick={onClose}
                        className="px-6 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-md shadow transition-colors"
                    >
                        閉じる
                    </button>
                </div>
            </div>
        </div>
    );
}

const ShortcutItem = ({ k, desc }: { k: string, desc: string }) => (
    <div className="flex items-center justify-between p-2 bg-gray-50 rounded border border-gray-100">
        <kbd className="px-2 py-1 bg-white border border-gray-300 rounded text-xs font-mono font-bold text-gray-800 shadow-sm min-w-[32px] text-center">
            {k}
        </kbd>
        <span className="text-sm text-gray-600">{desc}</span>
    </div>
);
