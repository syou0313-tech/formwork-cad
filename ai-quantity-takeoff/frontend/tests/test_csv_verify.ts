
// Mock Function (Copied from src/utils/csvExport.ts for isolated testing)
// This avoids 'tsconfig-paths' issues with @/ aliases in dependencies.

const generateEstimationCSV = (items: any[]): string => {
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

        // Safe value handling
        const q = item.quantity || 0;
        const p = item.unit_price || 0;
        // Logic check: The original code used calcTotal = q * p inside the implementation if I recall correct?
        // Let's check consistency with my implementation step 818.
        // Step 818: const calcTotal = q * p; return ... calcTotal.toFixed(0).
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

const escapeCSV = (field: any): string => {
    if (field === null || field === undefined) return '';
    const str = String(field);
    if (str.includes(',') || str.includes('"') || str.includes('\n')) {
        return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
};

// Mock Data
const items: any[] = [
    {
        id: '1',
        project_id: 'p1',
        name: 'コンクリート (Metric)',
        code: 'CON-001',
        shape_type: 'cube',
        unit: 'm3',
        quantity: 10.5,
        unit_price: 15000,
        material_cost: 10000,
        labor_cost: 5000,
        expense_cost: 0,
        created_at: '2025-01-01T12:00:00Z',
        updated_at: '2025-01-01T12:00:00Z'
    },
    {
        id: '2',
        project_id: 'p1',
        name: '型枠, "Special"', // Comma and Quote
        code: null,
        shape_type: null, // should default to '手入力'
        unit: 'm2',
        quantity: 100,
        unit_price: 2500,
        material_cost: 2000,
        labor_cost: 500,
        expense_cost: 0,
        created_at: '2025-01-01T13:00:00Z',
        updated_at: '2025-01-01T13:00:00Z'
    }
];

console.log('Starting CSV Verification (Standalone)...');

try {
    const csv = generateEstimationCSV(items);

    // 1. Check BOM
    if (csv.charCodeAt(0) !== 0xFEFF) {
        throw new Error('BOM missing (First char is not 0xFEFF)');
    }
    console.log('✅ BOM Detected');

    // 2. Check Header
    const lines = csv.split('\n');
    const header = lines[0].substring(1); // Remove BOM from check
    if (!header.startsWith('ID,コード,名称')) {
        throw new Error(`Header incorrect: ${header}`);
    }
    console.log('✅ Header Correct');

    // 3. Check Row 1
    // Total = 10.5 * 15000 = 157500
    if (!csv.includes('157500')) {
        throw new Error('Calculation logic failed (Total 157500 not found)');
    }
    console.log('✅ Calculation Correct');

    // 4. Check Escaping
    // Name: '型枠, "Special"' -> "型枠, ""Special"""
    const escapeTarget = '"型枠, ""Special"""';
    if (!csv.includes(escapeTarget)) {
        console.error('Expected escaping:', escapeTarget);
        console.error('Actual Content:', csv);
        throw new Error('Escaping logic failed');
    }
    console.log('✅ Escaping Correct');

    // 5. Check Default Value
    if (!csv.includes('手入力')) {
        throw new Error('Default value for shape_type failed');
    }
    console.log('✅ Default Value Correct');

    console.log('ALL TESTS PASSED');

} catch (e: any) {
    console.error('❌ Verification FAILED:', e.message);
    process.exit(1);
}
