
import { EstimationItem } from '../api/estimation';

/**
 * EstimationItem配列をCSV形式の文字列に変換する
 * @param items 積算項目リスト
 * @returns CSV文字列 (BOM付き)
 */
export const generateEstimationCSV = (items: EstimationItem[]): string => {
    // ヘッダー定義
    const headers = [
        'ID',
        'コード',
        '名称',
        '区分', // shape_type or custom
        '単位',
        '数量',
        '単価',
        '材料費',
        '労務費',
        '経費',
        '合計金額',
        '作成日時'
    ];

    const rows = items.map(item => {
        const total = (item.material_cost || 0) + (item.labor_cost || 0) + (item.expense_cost || 0) + ((item.quantity || 0) * (item.unit_price || 0));
        // Note: Logic for 'total' depends on whether costs are per unit or total. 
        // Usually unit_price * quantity. 
        // But api defines material_cost separately?
        // Let's assume unit_price is composite, and material_cost etc are breakdowns OR totals.
        // For CSV, we verify data. 
        // If unit_price exists, use that.
        // Let's stick to simple fields for now.

        // Safe value handling
        const q = item.quantity || 0;
        const p = item.unit_price || 0;
        const calcTotal = q * p;

        return [
            item.id,
            item.code || '',
            item.name,
            item.shape_type || '手入力',
            item.unit,
            q.toFixed(2),
            p.toFixed(0),
            item.material_cost || 0,
            item.labor_cost || 0,
            item.expense_cost || 0,
            calcTotal.toFixed(0),
            new Date(item.created_at).toLocaleString('ja-JP')
        ].map(escapeCSV).join(',');
    });

    return '\ufeff' + [headers.join(','), ...rows].join('\n'); // Add BOM
};

/**
 * CSVフィールドのエスケープ処理
 */
const escapeCSV = (field: any): string => {
    if (field === null || field === undefined) return '';
    const str = String(field);
    if (str.includes(',') || str.includes('"') || str.includes('\n')) {
        return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
};

/**
 * ブラウザでCSVダウンロードをトリガーする
 */
export const downloadCSV = (content: string, filename: string) => {
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);

    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    link.style.visibility = 'hidden';

    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
};
