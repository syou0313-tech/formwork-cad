export const MASTER_DEFINITIONS = {
    // 柱 (Columns)
    "C1": { width: 0.6, depth: 0.6 },
    "C2": { width: 0.6, depth: 0.6 },
    "C3": { width: 0.7, depth: 0.7 },
    "C4": { width: 0.8, depth: 0.8 },

    // 大梁 (Girders)
    "G1": { width: 0.4, depth: 0.8 },
    "G2": { width: 0.45, depth: 0.9 },

    // 特定の壁
    "W11": { width: 0.18, depth: null },
    "W12": { width: 0.18, depth: null },
    "W15": { width: 0.15, depth: null },
    "W20": { width: 0.20, depth: null },
} as const;

export const TYPE_DEFAULTS = {
    "COL": { width: 0.6, depth: 0.6 },
    "GIR": { width: 0.4, depth: 0.8 },
    "BEM": { width: 0.3, depth: 0.6 },
    "WAL": { width: 0.2, depth: null }, // 壁は厚みのみデフォルト
    "SLB": { width: null, depth: null, height: 0.2 }, // スラブは厚み(height)
} as const;

export const getMasterDimensions = (name: string, type: string) => {
    // 1. 名前による完全一致
    if (name in MASTER_DEFINITIONS) {
        return MASTER_DEFINITIONS[name as keyof typeof MASTER_DEFINITIONS];
    }

    // 2. Prefix Matching (Smart Defaults)
    if (name.startsWith("W") && !isNaN(Number(name.slice(1)))) {
        return { width: 0.18, depth: null };
    }
    if (name.startsWith("C") && !isNaN(Number(name.slice(1)))) {
        return { width: 0.6, depth: 0.6 };
    }

    // 3. タイプデフォルト
    if (type in TYPE_DEFAULTS) {
        return TYPE_DEFAULTS[type as keyof typeof TYPE_DEFAULTS];
    }
    return {};
};
