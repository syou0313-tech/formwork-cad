# Provider input-bound evidence (non-billing preparation)

Verified: 2026-11-09 UTC. Repository folder date is the work-plan date, not the verification date.
Scope: public Anthropic documentation only; no customer drawings, credentials, inference API, token-count API, model API, installation, or live configuration were used. Existing source and the previous cost plan are unchanged.

## Decision

- **16,384 total input tokens per request is NOT proved.** The 1,792 x 1,792 image has 4,096 visual tokens, but this does not bound system/user text, JSON schema, wrappers, or other input. This review found no documented finite worst-case counting error that makes an arbitrary local estimate a proof.
- **Reserving the exact provider context maximum could be a defensible alternative**, but the public pages found here display only 1M for the selected models. This review did not establish their exact integer maximum. The arithmetic below assumes C=1,000,000; that conversion remains UNVERIFIED. Do not silently substitute 1,048,576 or another guessed value. The alternative's hard-bound status is therefore NOT VERIFIED and it remains blocked.
- This alternative does **not** make the current adapter or run safe by itself. Runtime enforcement, request identity, account pricing, consent, and accounting integration remain unverified here. Both alternatives remain executable=false.
- If C=1,000,000 is later proved and the restricted profile is enforced, the four-ROI / 12-attempt arithmetic is **USD 91.358720 API subtotal**, not USD 6. This is a conservative reservation scenario, NOT an expected bill. Actual tokens, actual bill, and tax-inclusive total remain unknown.

## Verified facts and primary sources

1. [Current pricing](https://claude.com/pricing), API section, and [pricing details](https://platform.claude.com/docs/en/about-claude/pricing), Model pricing / Long context pricing: Fable 5.1 input/output USD 10/50 per million; Sonnet 5.5 USD 2/10. Standard first-party global routing has no long-context premium for these models. US-only routing multiplies token prices by 1.1; cache writes cost more than ordinary input. Tool charges and other products must not be silently included. Search snippets can surface the cheaper Batch rows (5/25 and 1/5); these are not the standard request rates. The canonical standard table and both model pages agree on 10/50 and 2/10.

2. [Fable 5.1](https://platform.claude.com/docs/en/models/fable-5-1/overview) and [Sonnet 5.5](https://platform.claude.com/docs/en/models/sonnet-5-5/overview), Specifications: both list 1M context and 128K ordinary max output. Sonnet's separate Batch beta can allow 300K output; that mode is excluded. Fable thinking is always on. Proposed 8,192 / 2,048 output caps are application choices, not provider defaults.

3. [Vision](https://platform.claude.com/docs/en/build-with-claude/vision), Resolution and token cost: these models use the high-resolution tier, at most 2,576 px per edge and 4,784 visual tokens. Visual tokens are ceil(width/28) * ceil(height/28). Thus 1,792-square = 64 * 64 = 4,096, within both limits. 3,072-square fails. Normal oversized images can be downscaled. [Coordinates and bounding boxes](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates), Transformations: image-block transformations.oversized_image="error" rejects an image needing resize rather than silently reducing it. The actual outgoing payload must preserve this field. This review did not send an image.

4. [Token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting), FAQ: counting is an estimate, not cache execution. No numerical worst-case error bound was found. A search-index version also warned of a small count difference and system-optimization tokens, but its exact warning was not present in the canonical rendered section; no hard bound is inferred from that snippet. The endpoint is free but still transmits its inputs, so it was not called. [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), Prompt modification and token costs, is an additional reason to include generated schema instructions in total input, not just visible text.

5. [Context windows](https://platform.claude.com/docs/en/build-with-claude/context-windows), Context window overflow behavior: input alone over the model window returns HTTP 400 invalid_request_error. Input plus max_tokens can exceed the window on recent models: generation stops at the window. Therefore do not rely on rejection of input+max_tokens, and do not reduce the reservation to an unproved 16K input. Cached input also occupies context. The explicit input-alone rejection was verified by opening the official page section, including its query-string rendering, rather than treating a search snippet as proof.

6. [Create a Message](https://platform.claude.com/docs/en/api/messages/create), max_tokens / thinking, and [Thinking cost control](https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost), Cost control / Pricing: max_tokens caps combined thinking and response output. Effort is not a token guarantee; hidden thinking is billed and usage.output_tokens is the inclusive billing total. Each request in a loop has its own cap.

7. [API billing help](https://support.claude.com/en/articles/8977456-how-do-i-pay-for-my-claude-api-usage): failed calls are not charged, but a disconnect or client timeout during an otherwise successful request can still be charged. This does not justify releasing an uncertain reservation.

8. [Threshold compaction](https://platform.claude.com/docs/en/build-with-claude/compaction-threshold), Usage / Understanding usage: Messages compaction is opt-in; Managed Agents compaction is always on. A request can contain additional billable sampling iterations, omitted from top-level input/output usage. [Refusals and fallback](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback), Server-side fallback / Billing: opt-in fallback can run and bill multiple models within one HTTP request. A refusal itself may be billed. HTTP-count limits alone do not exclude these costs.

## Conditional derivation

Let C be the VERIFIED exact integer context maximum (not yet established here), M=request.max_tokens, p_i=published standard input USD/MTok, p_o=published standard output USD/MTok, and I/O=all billable input/output tokens for the one permitted sampling.

Assume the provider implements the cited contract and the profile below is enforced. If input alone exceeds C, the request is invalid and not chargeable under the cited error-billing rule. Otherwise I <= C, including every input component. For the single sampling O <= M, including internal thinking. No additional charge categories apply. Hence:

    token API subtotal <= (C * p_i + M * p_o) / 1,000,000

This is a conditional proof structure from public specifications, not a completed numeric proof, a provider invoice guarantee, or a verified bound on the present code. Substituting C=1,000,000 in the tables is an explicit unverified scenario. It does not depend on a local tokenizer, an estimate safety factor, or an observed successful sample. We deliberately do not subtract M from C. Unknown outcome retains the full reservation; it is not evidence of a free failure.

## Required restricted profile and fail-closed checks

Before any future paid trial, every condition must be checked against the final serialized request and transport, not merely a plan file:

- First-party Anthropic POST /v1/messages only; exact approved model and standard service/speed, global inference, known applicable account rates. No proxy or different platform pricing.
- One ordinary sampling per attempt. No tools of any kind, server tools, MCP, advisors, Managed Agents, Files/PDF processing, remote image fetch, plugins/skills/containers, message threads, background work, or unreviewed features. Use one approved local lossless PNG encoded in the request and fixed text/schema.
- No server/client compaction, context management/offload, retained compaction blocks, server-side fallback, fallback middleware, batch, continuation, repair, or tool runner. Reject these fields/headers rather than accepting arbitrary extra request options. Empty/absent cache_control everywhere; no caching premium.
- max_tokens fixed to the approved total output cap. No implicit increases after truncation. Check image dimensions/patch cost/transfer size and oversized_image:error separately; image quality controls do not prove total input tokens.
- Disable all SDK/HTTP/job automatic retries. An uncertain attempt is never repeated without a new explicit decision and reservation. Concurrency one; process-safe durable reservation before transmission; stop the entire run on unknown outcome. Other runs/users are outside this budget.
- Freeze and inspect payload, headers, model, API version, transport code, and pricing assumptions. A mismatch, unexplained usage category, multi-iteration response, or missing evidence blocks further sends. A post-response check cannot retroactively prevent already incurred cost.
- For the trial, retain reservations even for errors/refusals/timeouts/crashes; any later reconciliation must not create extra attempts. Never equate no visible answer or no usage response with zero charge.

The provider's unspecified internal implementation and future billing changes cannot be proved away locally. If policy requires a guarantee independent of those published provider contracts, neither 16K nor 1M meets it: stay blocked. The context-limit strategy has provider-contract support that the arbitrary 16K assumption lacks, but it cannot be marked proved until the exact integer C and all required enforcement are established.

## Pure arithmetic (not approval or observed cost)

| Reservation | Fable input cap / max output | Sonnet input cap / max output | Per Fable | Per Sonnet | 8 Fable + 4 Sonnet |
|---|---:|---:|---:|---:|---:|
| Unproved previous proposal | 16,384 / 8,192 | 16,384 / 2,048 | USD 0.573440 | USD 0.053248 | USD 4.800512 |
| C=1,000,000 scenario (integer unverified) | 1,000,000 / 8,192 | 1,000,000 / 2,048 | USD 10.409600 | USD 2.020480 | USD 91.358720 |

Under the C=1,000,000 scenario, the Fable reservation alone exceeds USD 6, so a USD 6 budget must reject even its first attempt. The 1M alternative requires a new cost decision, not automatic budget expansion. Taxes, exchange, payment fees, credit purchases, recurring charges, and account-wide spend are not included. Their applicability and total remain null until separately verified.

## Exact-integer evidence gap

The model-specific pages and the context guide state 1M, but this review found no explicit 1,000,000 or 1,048,576 value for either selected model. The [public Get a Model reference](https://platform.claude.com/docs/en/api/models/retrieve) shows max_input_tokens: 0 in its generic example; this is not a factual limit for the selected models. Its endpoint can report model metadata, but no authenticated endpoint or credential was used. A future permitted verification must establish the exact integer limit and its meaning; a cached observation alone would still need to be tied to the chosen model/API contract. Until then, the numeric reservation profile remains unverified and fail-closed.

For audit, two short exact excerpts from primary sources:
- Context windows, overflow section: “If the input alone already exceeds the model’s context window, the API returns a 400”
- API billing help, prepaid section: “Failed requests aren't charged.”

The context guide separately explains that all system/messages/image/tool input and generated output share the window. This supports I <= C for the restricted profile but does not supply the missing exact integer C.

## Smaller choices (unapproved arithmetic scenarios)

All rows below assume C=1,000,000, standard prices, zero added fees, and every restricted-profile condition. Neither the suggested caps nor the exact C conversion is approved or verified. These numbers are NOT expected actual spend.

| Scope | Attempts | Reservation scenario | Candidate API subtotal cap | Limitation |
|---|---:|---:|---:|---|
| One ROI: extract, independent reread, classify | Fable 2 + Sonnet 1 | USD 22.839680 | USD 25 | Local reading only; no whole-page recall claim |
| One extraction only | Fable 1 | USD 10.409600 | USD 11 | No independent comparison or classification |
| Four ROIs: original limited plan | Fable 8 + Sonnet 4 | USD 91.358720 | USD 100 | No whole-drawing completeness claim |

Candidate caps merely round the arithmetic up and confer no extra attempts. They exclude tax, currency conversion, payment fees, account-specific rate changes and all additional multipliers. Any uncertainty remains a stop condition, not a reason to spend a larger amount.

## Outcome

Provider-only research and arithmetic are complete. No paid/live request ran. This document does not attest implementation enforcement or authorize external transmission. Remaining decision: preserve a strict no-send state until a genuinely bounded smaller profile is proved, or explicitly propose and separately approve the conditional full-context reservation after adapter and billing checks.
