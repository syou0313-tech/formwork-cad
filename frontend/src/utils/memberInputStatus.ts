import type { Member } from '@/store/useProjectStore';

export const isInputConfirmed = (member: Member) => member.input_status?.is_confirmed ?? !!member.is_confirmed;

export const needsInputReview = (member: Member, confidenceThreshold = 0.7) => {
    if (member.is_deleted || isInputConfirmed(member)) return false;
    if (member.input_status) return member.input_status.confirmation_required
        || member.input_status.missing_fields.length > 0 || member.input_status.issues.length > 0;
    return !!member.ai_extracted || !!member.needs_review
        || (member.confidence_score ?? member.confidence ?? 1) < confidenceThreshold;
};

/** 必要なのに未入力の寸法か。0 が正当な部材型もあるので、判定はサーバーの input_status に任せる */
export const isMissingDimension = (member: Member, field: 'width' | 'depth' | 'height') =>
    !!member.input_status?.missing_fields?.includes(field);
