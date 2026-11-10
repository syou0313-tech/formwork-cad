import { describe, expect, it } from 'vitest';
import { independentReviewPreviewEnabled } from './independentReviewGate';
import { displayReviewValue, reviewDisplay } from './independentReviewModel';
import { makeSyntheticReviewFixture, syntheticIdentity } from './independentReviewFixture';
const input = () => ({ envelope: makeSyntheticReviewFixture(), currentIdentity: { ...syntheticIdentity }, loadedIdentity: { ...syntheticIdentity }, phase: 'loaded' as const, syntheticOnly: true });
describe('independent preview guards', () => {
    it('allows explicit synthetic display without independent confirmation', () => {
        const result = reviewDisplay(input());
        expect(result.state).toBe('visible');
        expect(result.envelope?.confirmation).toBe('unconfirmed');
        expect(result.envelope?.independent_rereading_verified).toBe(false);
    });
    it.each(['idle', 'loading', 'error'] as const)('withholds old detail while %s', phase => {
        expect(reviewDisplay({ ...input(), phase }).preview).toBeNull();
    });
    it.each(['production', 'test', undefined])('does not enable the route in %s', environment => {
        expect(independentReviewPreviewEnabled(environment, '1')).toBe(false);
    });
    it.each([undefined, '', 'true', '0'])('does not enable without exact opt-in %s', flag => {
        expect(independentReviewPreviewEnabled('development', flag)).toBe(false);
    });
    it('enables only explicit development opt-in', () => expect(independentReviewPreviewEnabled('development', '1')).toBe(true));
    it('does not treat fixture source checks as real checks', () => expect(reviewDisplay({ ...input(), syntheticOnly: false }).preview).toBeNull());
    it.each(['sessionId', 'viewRevision'] as const)('invalidates a changed %s', field => {
        const props = input(); props.currentIdentity[field] = 'changed';
        expect(reviewDisplay(props).state).toBe('stale');
    });
    it('invalidates parent version and pause state', () => {
        const props = input(); props.currentIdentity.sessionVersion++;
        expect(reviewDisplay(props).preview).toBeNull();
        props.currentIdentity = { ...syntheticIdentity, paused: true };
        expect(reviewDisplay(props).preview).toBeNull();
    });
    it.each(['authority', 'confirmation', 'adoption_permitted', 'requires_review', 'independent_rereading_verified'] as const)('rejects unsafe %s at runtime', field => {
        const props = input();
        Object.assign(props.envelope, { [field]: field === 'adoption_permitted' || field === 'independent_rereading_verified' ? true : false });
        expect(reviewDisplay(props).preview).toBeNull();
    });
    it('preserves absent comparison count as null', () => {
        const props = input(); props.envelope.preview!.summary.review_instances = null;
        expect(reviewDisplay(props).preview?.summary.review_instances).toBeNull();
    });
    it('fails closed for missing real source binding', () => {
        const props = input(); props.envelope.source_check = 'verified_before_and_after_preview';
        expect(reviewDisplay(props).preview).toBeNull();
    });
    it('never substitutes unknown or invalid values with zero', () => {
        expect(displayReviewValue(null)).toContain('不明');
        expect(displayReviewValue(NaN)).toContain('不明');
        expect(displayReviewValue(0)).toBe('0');
    });
});
