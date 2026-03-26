export type MemberType = 'column' | 'beam' | 'wall' | 'slab' | 'other';

export interface MemberMaster {
    id: string;
    project_id: string;
    member_code: string; // 符号 (C1, G1 etc.)
    type: MemberType;

    // 寸法情報 (共通化のため全てオプショナルだが、タイプにより必須)
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;

    // 階層情報
    floor_id?: string;
    floor_name?: string; // 表示用

    // コンクリート仕様
    concrete_fc?: number;
    concrete_slump?: number;
    concrete_type?: string;

    // 鉄筋仕様
    rebar_spec?: {
        main?: string;
        hoop?: string;
        stirrup?: string;
        distribution?: string;
        top?: string;
        bottom?: string;
        [key: string]: any;
    };

    // 詳細仕様 (JSON) - Legacy or Additional
    specifications?: {
        notes?: string;
        [key: string]: any;
    };

    created_at?: string;
    updated_at?: string;
}

export interface MemberMasterCreate {
    project_id: string;
    member_code: string;
    type: MemberType;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    floor_id?: string;
    specifications?: any;
}

export interface MemberMasterUpdate {
    member_code?: string;
    type?: MemberType;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    floor_id?: string;
    specifications?: any;
}
