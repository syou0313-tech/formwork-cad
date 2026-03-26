// Validation utilities for form inputs

export interface ValidationResult {
    isValid: boolean;
    error?: string;
}

/**
 * 数値バリデーション
 */
export function validateNumber(value: any, fieldName: string = '値'): ValidationResult {
    if (value === null || value === undefined || value === '') {
        return { isValid: false, error: `${fieldName}を入力してください` };
    }

    const num = Number(value);
    if (isNaN(num)) {
        return { isValid: false, error: `${fieldName}は数値である必要があります` };
    }

    return { isValid: true };
}

/**
 * 範囲チェック
 */
export function validateRange(
    value: number,
    min: number,
    max: number,
    fieldName: string = '値'
): ValidationResult {
    if (value < min || value > max) {
        return {
            isValid: false,
            error: `${fieldName}は${min}から${max}の範囲で入力してください`
        };
    }
    return { isValid: true };
}

/**
 * 正の数チェック
 */
export function validatePositive(value: number, fieldName: string = '値'): ValidationResult {
    if (value <= 0) {
        return { isValid: false, error: `${fieldName}は正の数である必要があります` };
    }
    return { isValid: true };
}

/**
 * 必須項目チェック
 */
export function validateRequired(value: any, fieldName: string = '値'): ValidationResult {
    if (value === null || value === undefined || value === '') {
        return { isValid: false, error: `${fieldName}は必須項目です` };
    }
    return { isValid: true };
}

/**
 * 複合バリデーション: 数量
 */
export function validateQuantity(value: any): ValidationResult {
    // 必須チェック
    const requiredCheck = validateRequired(value, '数量');
    if (!requiredCheck.isValid) return requiredCheck;

    // 数値チェック
    const numberCheck = validateNumber(value, '数量');
    if (!numberCheck.isValid) return numberCheck;

    // 正の数チェック
    const positiveCheck = validatePositive(Number(value), '数量');
    if (!positiveCheck.isValid) return positiveCheck;

    return { isValid: true };
}

/**
 * 複合バリデーション: 単価
 */
export function validateUnitPrice(value: any): ValidationResult {
    // 必須チェック
    const requiredCheck = validateRequired(value, '単価');
    if (!requiredCheck.isValid) return requiredCheck;

    // 数値チェック
    const numberCheck = validateNumber(value, '単価');
    if (!numberCheck.isValid) return numberCheck;

    // 0以上チェック
    if (Number(value) < 0) {
        return { isValid: false, error: '単価は0以上である必要があります' };
    }

    return { isValid: true };
}

/**
 * 複合バリデーション: スケール情報
 */
export function validateScale(pixelsPerMeter: number): ValidationResult {
    // 正の数チェック
    const positiveCheck = validatePositive(pixelsPerMeter, 'ピクセル/メートル');
    if (!positiveCheck.isValid) return positiveCheck;

    // 範囲チェック (1-10000)
    const rangeCheck = validateRange(pixelsPerMeter, 1, 10000, 'ピクセル/メートル');
    return rangeCheck;
}
