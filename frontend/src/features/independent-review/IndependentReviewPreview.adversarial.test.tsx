import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { IndependentReviewPreview, type IndependentReviewPreviewProps } from './IndependentReviewPreview';
import { makeSyntheticReviewFixture, syntheticIdentity } from './independentReviewFixture';
import { independentReviewPreviewEnabled } from './independentReviewGate';
import { reviewDisplay } from './independentReviewModel';
import type { IndependentReviewEnvelope, ReviewViewIdentity } from './independentReviewTypes';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const SENTINEL = 'CUSTOMER_CONTENT_SENTINEL_DO_NOT_SHOW';
function setup(): IndependentReviewPreviewProps {
    const envelope = structuredClone(makeSyntheticReviewFixture());
    envelope.preview!.evidence[0].text = SENTINEL;
    return { envelope, currentIdentity: { ...syntheticIdentity }, loadedIdentity: { ...syntheticIdentity },
        phase: 'loaded', syntheticOnly: true };
}
function envelopeOf(props: IndependentReviewPreviewProps): IndependentReviewEnvelope {
    return props.envelope as IndependentReviewEnvelope;
}
function realEnvelope(props: IndependentReviewPreviewProps) {
    const envelope = envelopeOf(props);
    envelope.source_check = 'verified_before_and_after_preview';
    envelope.provenance_status = 'unverified_original_source_observations';
    envelope.preview!.provenance_status = 'unverified_original_source_observations';
    envelope.binding = { session_id: envelope.session_id, version: envelope.session_version, generation: 1,
        status: 'PENDING', checkpoint_status: 'UNCONFIRMED', request_digest: 'd'.repeat(64), payload_digest: 'e'.repeat(64) };
}
function hidden() {
    expect(screen.queryByText(SENTINEL)).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '選択した出典' })).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: '出典記録を選択' })).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toBeInTheDocument();
}

describe('Independent read-only rendering: independent adversarial cases', () => {
    it('shows literal evidence only with an explicit synthetic fixture identity', () => {
        const props = setup();
        render(<IndependentReviewPreview {...props} />);
        expect(screen.getByText(SENTINEL)).toBeInTheDocument();
        expect(screen.getByText(/原図をAIが独立再読したことは検証していません/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /^(保存|承認|確認|採用|再計算)$/ })).not.toBeInTheDocument();
    });

    it.each(['idle', 'loading', 'error'] as const)('immediately removes every old detail during %s', phase => {
        const props = setup();
        const view = render(<IndependentReviewPreview {...props} />);
        expect(screen.getByText(SENTINEL)).toBeInTheDocument();
        view.rerender(<IndependentReviewPreview {...props} phase={phase} />);
        hidden();
    });

    it.each([
        { sessionId: 'another-project-session' }, { sessionVersion: syntheticIdentity.sessionVersion + 1 },
        { viewRevision: 'inputs-edited' }, { paused: true },
    ])('removes old details when current identity changes: %j', change => {
        const props = setup();
        const view = render(<IndependentReviewPreview {...props} />);
        view.rerender(<IndependentReviewPreview {...props} currentIdentity={{ ...syntheticIdentity, ...change }} />);
        hidden();
    });

    it('rejects a late response for an old input revision even after loading ended', () => {
        const props = setup();
        props.currentIdentity.viewRevision = 'new-source';
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it('rejects null or malformed identities without crashing', () => {
        const props = setup();
        props.currentIdentity = null as unknown as ReviewViewIdentity;
        expect(() => render(<IndependentReviewPreview {...props} />)).not.toThrow();
        hidden();
    });

    it.each([
        ['confirmation', 'confirmed'], ['adoption_permitted', true], ['authority', 'approved'],
        ['requires_review', false], ['independent_rereading_verified', true],
        ['status', 'stale'], ['status', 'ready_for_review'], ['checkpoint_status', 'INVALIDATED'],
        ['source_check', 'verified_current_operation'], ['source_check', null],
    ])('withholds an unsafe outer flag %s=%s', (key, value) => {
        const props = setup();
        (props.envelope as Record<string, unknown>)[key as string] = value;
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it.each([
        ['confirmation', 'confirmed'], ['adoption_permitted', true], ['authority', 'approved'],
        ['requires_review', false], ['independent_rereading_verified', true],
        ['status', 'stale'], ['status', 'ready_for_review'],
    ])('withholds an unsafe inner flag %s=%s despite safe outer flags', (key, value) => {
        const props = setup();
        (envelopeOf(props).preview as unknown as Record<string, unknown>)[key as string] = value;
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it('never renders a non-synthetic payload under the synthetic-only privacy banner', () => {
        const props = setup();
        realEnvelope(props);
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it.each([
        undefined, null, {},
        { session_id: 'wrong', version: 3, generation: 1, status: 'PENDING', checkpoint_status: 'UNCONFIRMED', request_digest: 'd'.repeat(64), payload_digest: 'e'.repeat(64) },
        { session_id: syntheticIdentity.sessionId, version: 3, generation: 1, status: 'APPLIED', checkpoint_status: 'UNCONFIRMED', request_digest: 'd'.repeat(64), payload_digest: 'e'.repeat(64) },
        { session_id: syntheticIdentity.sessionId, version: 3, generation: 1, status: 'PENDING', checkpoint_status: 'UNCONFIRMED', request_digest: 'not-a-sha', payload_digest: 'e'.repeat(64) },
    ])('requires a usable real source binding: %j', binding => {
        const props = setup();
        props.syntheticOnly = false;
        realEnvelope(props);
        (props.envelope as Record<string, unknown>).binding = binding;
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it.each([
        (e: IndependentReviewEnvelope) => { e.preview = null; },
        (e: IndependentReviewEnvelope) => { e.preview!.summary.issue_count = 999; },
        (e: IndependentReviewEnvelope) => { e.preview!.summary.candidate_instances = -1; },
        (e: IndependentReviewEnvelope) => { e.preview!.summary.review_instances = Number.NaN; },
        (e: IndependentReviewEnvelope) => { e.preview!.evidence[0].page = 0; },
        (e: IndependentReviewEnvelope) => { e.preview!.evidence[0].page = 1.5; },
        (e: IndependentReviewEnvelope) => { e.preview!.evidence[0].source_sha256 = 'invalid'; },
        (e: IndependentReviewEnvelope) => { e.preview!.evidence[0].bbox = [0.8, 0.2, 0.1, 0.7]; },
        (e: IndependentReviewEnvelope) => { e.preview!.evidence[0].bbox = [0, 0, 1, Number.NaN]; },
    ])('fails closed on malformed summary/evidence instead of using previous data', change => {
        const props = setup();
        change(envelopeOf(props));
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it('does not silently resolve a missing evidence reference to the other origin', () => {
        const props = setup();
        const envelope = envelopeOf(props);
        envelope.preview!.evidence = envelope.preview!.evidence.filter(e => e.origin !== 'review' || e.evidence_id !== 'e-plan');
        render(<IndependentReviewPreview {...props} />);
        expect(screen.getByRole('button', { name: '比較観測側の出典 不明 / e-plan' })).toBeDisabled();
    });

    it('keeps identical evidence IDs in candidate and review origins distinct', () => {
        const props = setup();
        render(<IndependentReviewPreview {...props} />);
        fireEvent.click(screen.getByRole('button', { name: '比較観測側の出典 p.2 / e-plan' }));
        expect(screen.getByText('合成 F3。候補一覧には観測なし。')).toBeInTheDocument();
        expect(screen.queryByText(SENTINEL)).not.toBeInTheDocument();
    });

    it('shows unknown values and no total even if a quantity object is supplied', () => {
        const props = setup();
        envelopeOf(props).preview!.quantity_preview = { totals: { formwork_area_m2: 987654321, concrete_volume_m3: 123456789 } };
        render(<IndependentReviewPreview {...props} />);
        expect(screen.getAllByText('不明・未読（値なし）').length).toBeGreaterThan(0);
        expect(screen.getByText('未確定・合計未表示')).toBeInTheDocument();
        expect(screen.queryByText(/987654321|123456789/)).not.toBeInTheDocument();
    });

    it('renders source text as text, never executable markup or links', () => {
        const props = setup();
        envelopeOf(props).preview!.evidence[0].text = '<img src="https://invalid.example/leak" onerror="alert(1)">';
        const { container } = render(<IndependentReviewPreview {...props} />);
        expect(screen.getByText(/<img src=/)).toBeInTheDocument();
        expect(container.querySelector('img')).toBeNull();
        expect(container.querySelector('a')).toBeNull();
    });

    it('evidence selection has no HTTP, store mutation, or submission side effect', () => {
        const fetch = vi.fn();
        vi.stubGlobal('fetch', fetch);
        const props = setup();
        const { container } = render(<IndependentReviewPreview {...props} />);
        screen.getAllByRole('button').forEach(button => {
            if (!button.hasAttribute('disabled')) fireEvent.click(button);
        });
        expect(fetch).not.toHaveBeenCalled();
        expect(container.querySelector('form')).toBeNull();
        expect(container.querySelector('button[type="submit"]')).toBeNull();
    });

    it.each([
        ['production', '1'], ['test', '1'], [undefined, '1'],
        ['development', undefined], ['development', 'true'], ['development', '0'],
    ])('does not expose the development route for environment %s / flag %s', (environment, flag) => {
        expect(independentReviewPreviewEnabled(environment, flag)).toBe(false);
    });

    it('allows only the explicit local development opt-in', () => {
        expect(independentReviewPreviewEnabled('development', '1')).toBe(true);
    });

    it('model never exposes unknown phase or missing envelope', () => {
        const props = setup();
        expect(reviewDisplay({ ...props, phase: 'unexpected' as 'loaded' }).preview).toBeNull();
        expect(reviewDisplay({ ...props, envelope: null }).preview).toBeNull();
    });
});


describe('Python-to-TypeScript backend contract and exact runtime types', () => {
    it('accepts a valid source-checked envelope outside synthetic-only mode', () => {
        const props = setup();
        props.syntheticOnly = false;
        realEnvelope(props);
        expect(reviewDisplay(props).state).toBe('visible');
        render(<IndependentReviewPreview {...props} />);
        expect(screen.getByText(SENTINEL)).toBeInTheDocument();
        expect(screen.queryByText(/合成デモです/)).not.toBeInTheDocument();
    });

    it.each(['request_digest', 'payload_digest'])('rejects coercible non-string SHA binding: %s', field => {
        const props = setup();
        props.syntheticOnly = false;
        realEnvelope(props);
        (envelopeOf(props).binding as unknown as Record<string, unknown>)[field] = ['f'.repeat(64)];
        render(<IndependentReviewPreview {...props} />);
        hidden();
    });

    it('shows all owners of one source record without duplicating the record', () => {
        const props = setup();
        envelopeOf(props).preview!.evidence[0].observation_id = null;
        envelopeOf(props).preview!.evidence[0].observation_ids = ['observation-A', 'observation-B'];
        render(<IndependentReviewPreview {...props} />);
        expect(screen.getByText(/observation-A.*observation-B/)).toBeInTheDocument();
    });

    it.each(['shared', 'absent'] as const)('consumes actual backend serializer output: %s', key => {
        const path = resolve(process.cwd(), '../docs/verification/2026-11-09-independent-review-ui/synthetic-backend-envelopes.json');
        const fixture = JSON.parse(readFileSync(path, 'utf8')) as Record<string, unknown>;
        const envelope = fixture[key] as IndependentReviewEnvelope;
        const identity = { sessionId: envelope.session_id, sessionVersion: envelope.session_version,
            viewRevision: 'synthetic-contract-revision', paused: false };
        const props: IndependentReviewPreviewProps = { envelope, currentIdentity: identity,
            loadedIdentity: { ...identity }, phase: 'loaded', syntheticOnly: false };
        const display = reviewDisplay(props);
        expect(display.state).toBe('visible');
        expect(display.preview).not.toBeNull();
        expect(display.preview!.summary.independent_rereading_verified).toBe(false);
        render(<IndependentReviewPreview {...props} />);
        expect(screen.queryByText('照合結果を表示できません')).not.toBeInTheDocument();
        expect(screen.queryByText('この照合結果は失効しています')).not.toBeInTheDocument();
        expect(screen.getByText('未確定・合計未表示')).toBeInTheDocument();
        if (key === 'absent') {
            expect(display.preview!.summary.review_instances).toBeNull();
            expect(screen.getByText(/候補 2 \/ 比較 不明・未読/)).toBeInTheDocument();
        } else {
            expect(display.preview!.summary.comparison_status).toBe('matched');
            fireEvent.change(screen.getByRole('combobox', { name: '出典記録を選択' }),
                { target: { value: JSON.stringify(['candidate', 'c-e2']) } });
            expect(screen.getByText(/c-instance.*c-instance-other/)).toBeInTheDocument();
        }
    });
});

