/**
 * 部材の種類の日本語名（プロパティ欄の選択肢と、型枠の区分の決まりで使う）
 *
 * 正典: backend calculation_constants.py / special_formwork_service.py と一致させる
 * （DOM=土間 / EVE=庇。旧表記の逆転は 2026-06-11 監査で是正済み）。
 * 並び順はプロパティ欄の「部材種別」の選択肢の順。
 */
export const MEMBER_TYPE_LABELS: Record<string, string> = {
    COL: '柱',
    GIR: '大梁',
    BEM: '小梁',
    WAL: '壁',
    SLB: 'スラブ',
    STR: '階段',
    FND: '基礎',
    FGB: '地中梁',
    RWL: '擁壁',
    PAR: 'パラペット',
    PIT: 'ピット',
    DOM: '土間',
    EVE: '庇',
    HRW: '手摺壁',
    // 特殊型枠7種（檀社長社内フォーマット・ここから入力できる）
    MIZ: '溝型枠',
    KMB: '釜場型枠',
    JTK: '人通孔型枠',
    YDS: '床段差型枠',
    LAS: 'ラス型枠',
    UCH: '打継止め型枠',
    SUC: 'スラブ打継型枠',
    OTH: 'その他',
};

// プロパティ欄では選べないが、部材や断面リストに残っている種類
// （SLA はスラブの旧表記、STL は断面リストの鉄骨。backend の calculation_constants・member_schedule_service）
const OTHER_MEMBER_TYPE_LABELS: Record<string, string> = {
    SLA: 'スラブ（旧表記）',
    STL: '鉄骨',
};

/** 種類の名前。どちらの一覧にも無いコードはそのまま見せる（別の種類に読み替えない） */
export function memberTypeLabel(type: string): string {
    return MEMBER_TYPE_LABELS[type] ?? OTHER_MEMBER_TYPE_LABELS[type] ?? type;
}
