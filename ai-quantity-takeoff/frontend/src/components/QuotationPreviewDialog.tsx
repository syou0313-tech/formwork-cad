import React, { useRef } from 'react';
import { X, Printer } from 'lucide-react';
import { EstimationItem } from '../api/estimation';

interface QuotationPreviewDialogProps {
    isOpen: boolean;
    onClose: () => void;
    items: EstimationItem[];
    projectId: string; // 将来的にプロジェクト名などの取得に使用
}

export default function QuotationPreviewDialog({ isOpen, onClose, items, projectId }: QuotationPreviewDialogProps) {
    const contentRef = useRef<HTMLDivElement>(null);

    if (!isOpen) return null;

    const handlePrint = () => {
        window.print();
    };

    // 計算ロジック
    const subtotal = items.reduce((sum, item) => sum + (item.quantity * item.unit_price), 0);
    const taxRate = 0.10;
    const taxAmount = Math.floor(subtotal * taxRate);
    const total = subtotal + taxAmount;
    const today = new Date().toLocaleDateString('ja-JP', { year: 'numeric', month: '2-digit', day: '2-digit' });

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50 print:bg-white print:static print:block print:inset-auto print:h-auto">
            {/* モーダルコンテンツ (画面表示用ラッパー) */}
            <div className="relative bg-gray-100 p-8 rounded-lg shadow-xl w-full max-w-4xl h-[90vh] flex flex-col print:shadow-none print:p-0 print:w-full print:h-auto print:bg-white print:static">

                {/* ツールバー (画面のみ表示) */}
                <div className="flex justify-between items-center mb-4 print:hidden">
                    <h2 className="text-xl font-bold text-gray-800">印刷プレビュー</h2>
                    <div className="flex gap-2">
                        <button
                            onClick={handlePrint}
                            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded transition-colors"
                        >
                            <Printer className="w-4 h-4" />
                            <span>印刷</span>
                        </button>
                        <button
                            onClick={onClose}
                            className="p-2 hover:bg-gray-200 rounded text-gray-600 transition-colors"
                        >
                            <X className="w-5 h-5" />
                        </button>
                    </div>
                </div>

                {/* プレビューエリア (スクロール可能) */}
                <div className="flex-1 overflow-auto bg-gray-200 p-4 rounded print:overflow-visible print:bg-white print:p-0">

                    {/* A4用紙相当の印刷エリア */}
                    {/* tailwind A4 size approx: w-[210mm] min-h-[297mm] */}
                    <div
                        ref={contentRef}
                        className="bg-white shadow-lg mx-auto p-8 text-sm print-only print:shadow-none print:m-0 print:w-full"
                        style={{ width: '210mm', minHeight: '297mm' }}
                    >
                        {/* 帳票ヘッダー */}
                        <div className="border-b-2 border-gray-800 pb-4 mb-6">
                            <div className="flex justify-between items-start">
                                <div>
                                    <h1 className="text-2xl font-bold mb-2">御見積書</h1>
                                    <div className="mt-4">
                                        <div className="text-lg underline decoration-1 underline-offset-4">
                                            御中（顧客名称プレースホルダー）
                                        </div>
                                        <div className="mt-2 text-gray-600">件名： {projectId} 工事</div>
                                    </div>
                                </div>
                                <div className="text-right text-xs text-gray-600">
                                    <div>発行日： {today}</div>
                                    <div>見積No： {Date.now().toString().slice(-8)}</div>
                                    <div className="mt-4 font-bold text-sm text-gray-800">株式会社 AI建設</div>
                                    <div>〒100-0001</div>
                                    <div>東京都千代田区1-1-1</div>
                                    <div>TEL: 03-1234-5678</div>
                                </div>
                            </div>
                        </div>

                        {/* 合計金額表示 */}
                        <div className="mb-6 border-b border-gray-400 pb-2">
                            <div className="flex justify-between items-end">
                                <span className="text-sm">下記件名のお見積りを申し上げます。</span>
                                <div className="text-xl font-bold border-b-2 border-black px-4">
                                    御見積金額 ￥{total.toLocaleString()} -
                                </div>
                            </div>
                        </div>

                        {/* 明細テーブル */}
                        <table className="w-full border-collapse border border-gray-300 text-xs">
                            <thead>
                                <tr className="bg-gray-100">
                                    <th className="border border-gray-300 px-2 py-1.5 text-center w-10">No.</th>
                                    <th className="border border-gray-300 px-2 py-1.5 text-left">品名・項目</th>
                                    <th className="border border-gray-300 px-2 py-1.5 text-center w-16">数量</th>
                                    <th className="border border-gray-300 px-2 py-1.5 text-center w-12">単位</th>
                                    <th className="border border-gray-300 px-2 py-1.5 text-right w-20">単価</th>
                                    <th className="border border-gray-300 px-2 py-1.5 text-right w-24">金額</th>
                                </tr>
                            </thead>
                            <tbody>
                                {items.map((item, index) => (
                                    <tr key={item.id} className="border-b border-gray-300">
                                        <td className="border border-gray-300 px-2 py-1.5 text-center">{index + 1}</td>
                                        <td className="border border-gray-300 px-2 py-1.5">{item.name}</td>
                                        <td className="border border-gray-300 px-2 py-1.5 text-right">{item.quantity}</td>
                                        <td className="border border-gray-300 px-2 py-1.5 text-center">{item.unit}</td>
                                        <td className="border border-gray-300 px-2 py-1.5 text-right">{item.unit_price.toLocaleString()}</td>
                                        <td className="border border-gray-300 px-2 py-1.5 text-right">{(item.quantity * item.unit_price).toLocaleString()}</td>
                                    </tr>
                                ))}
                                {/* 空行埋め（見た目調整用：最低10行確保など） */}
                                {[...Array(Math.max(0, 10 - items.length))].map((_, i) => (
                                    <tr key={`empty-${i}`} className="border-b border-gray-300 text-transparent">
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                        <td className="border border-gray-300 px-2 py-1.5 select-none">-</td>
                                    </tr>
                                ))}
                            </tbody>
                            <tfoot>
                                <tr className="bg-gray-50 border-t-2 border-gray-400">
                                    <td colSpan={2} className="border border-gray-300 px-2 py-1.5 text-right font-bold">小計</td>
                                    <td colSpan={4} className="border border-gray-300 px-2 py-1.5 text-right">{subtotal.toLocaleString()}</td>
                                </tr>
                                <tr className="bg-gray-50">
                                    <td colSpan={2} className="border border-gray-300 px-2 py-1.5 text-right font-bold">消費税 (10%)</td>
                                    <td colSpan={4} className="border border-gray-300 px-2 py-1.5 text-right">{taxAmount.toLocaleString()}</td>
                                </tr>
                                <tr className="bg-gray-100 border-t-2 border-black font-bold">
                                    <td colSpan={2} className="border border-gray-300 px-2 py-2 text-right">合計</td>
                                    <td colSpan={4} className="border border-gray-300 px-2 py-2 text-right">{total.toLocaleString()}</td>
                                </tr>
                            </tfoot>
                        </table>

                        {/* 備考欄 */}
                        <div className="mt-8 border border-gray-400 p-2 min-h-[100px]">
                            <h3 className="text-xs font-bold mb-1 border-b border-gray-300">備考</h3>
                            <div className="text-xs text-gray-600">
                                ※ 本見積書の有効期限は発行日より1ヶ月とします。<br />
                                ※ 工事内容は図面の通りとします。
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    );
}
