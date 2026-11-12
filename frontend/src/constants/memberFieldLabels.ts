/**
 * 部材の項目の日本語名と値の見せ方（確認画面と取り消しの通知で使う）
 * 生の項目名や内部の値（列挙・UUID・座標の文字列）を利用者に見せない。
 */
const FIELD_LABELS: Record<string, string> = {
    type: '部材種別', name: '名称', width: '幅', depth: '奥行', height: '高さ',
    pos_x: 'X', pos_y: 'Y', pos_z: 'Z',
    offset_x: 'X 偏心', offset_y: 'Y 偏心', offset_z: 'Z 偏心',
    grid_id_x: '通り芯 X', grid_id_y: '通り芯 Y',
    geometry: '輪郭', is_locked: 'ロック', is_deleted: '削除', is_confirmed: '入力確認',
    formwork_type: '仕上げ', location_type: '部位', bottom_face_policy: '底面型枠',
    side_class: '側面の区分', bottom_class: '底面の区分',
    needs_review: '要確認の印', review_reason: '要確認の理由',
    source_drawing_id: '図面', source_page: '図面の頁', source_bbox: '図面上の枠',
    input_fingerprint: '入力の内容',
};

const PROPERTY_LABELS: Record<string, string> = {
    step_count: '段数', riser: '蹴上', tread: '踏面', side_depth: '側板のせい',
    landing_width: '踊り場 幅', landing_depth: '踊り場 奥行',
    slope_rise: '立ち上がり', slope_run: '水平長さ', slope_faces: '面数',
    input_review: '原図照合の内容',
};

const METER_FIELDS = new Set(['width', 'depth', 'height', 'pos_x', 'pos_y', 'pos_z', 'offset_x', 'offset_y', 'offset_z']);
const METER_PROPERTIES = new Set(['landing_width', 'landing_depth']);
const MILLIMETER_PROPERTIES = new Set(['riser', 'tread', 'side_depth', 'slope_rise', 'slope_run']);

const ENUM_LABELS: Record<string, Record<string, string>> = {
    formwork_type: { NORMAL: '普通', EXPOSED: '打放' },
    location_type: { FOUNDATION: '基礎', ABOVE_GROUND: '地上', EQUIPMENT_FOUNDATION: '設備' },
    bottom_face_policy: { exclude: '計上しない', include: '計上する', base: '底盤' },
    // 面ごとの区分のうち、最初からある 2 つ。案件で足した区分の名前は案件の一覧にしか無いので、ここでは引けない
    side_class: { NORMAL: '普通型枠', EXPOSED: '打放型枠' },
    bottom_class: { NORMAL: '普通型枠', EXPOSED: '打放型枠' },
};

/** 値が空の時の見せ方。空が「未入力」でなく、意味のある選択の項目 */
const EMPTY_VALUE_TEXT: Record<string, string> = {
    bottom_face_policy: '自動', side_class: '指定なし', bottom_class: '指定なし',
};

export function memberFieldLabel(field: string, propertyKey?: string | null): string {
    if (field === 'properties') {
        return propertyKey ? (PROPERTY_LABELS[propertyKey] ?? propertyKey) : '詳細';
    }
    return FIELD_LABELS[field] ?? field;
}

export function memberFieldValueText(field: string, propertyKey: string | null | undefined, value: unknown): string {
    if (value === null || value === undefined || value === '') {
        return EMPTY_VALUE_TEXT[field] ?? '未入力';
    }
    if (typeof value === 'boolean') return value ? 'はい' : 'いいえ';
    if (field === 'geometry') return '輪郭の座標（値は省略）';
    if (field === 'grid_id_x' || field === 'grid_id_y' || field === 'source_drawing_id') return '指定あり';
    if (field === 'input_fingerprint') return '変更あり';
    if (typeof value === 'object') return field === 'properties' ? '入力あり（内容は省略）' : '指定あり';
    const enumLabel = ENUM_LABELS[field]?.[String(value)];
    if (enumLabel) return enumLabel;
    if (typeof value === 'number') {
        if (METER_FIELDS.has(field)) return `${value} m`;
        if (field === 'properties' && propertyKey) {
            if (METER_PROPERTIES.has(propertyKey)) return `${value} m`;
            if (MILLIMETER_PROPERTIES.has(propertyKey)) return `${value} mm`;
        }
    }
    return String(value);
}
