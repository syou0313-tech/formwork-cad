# Closed synthetic HTTP comparison boundary

## Implemented scope

New `fake_http_comparison.py` connects every frozen comparison arm to the synthetic preflight service, persistent reservation, committed single-winner claim, and a fixed local data-only recorder. It does not accept URLs, transport objects, provider SDK clients, keys, callbacks, or configurable response bodies. The only response choices are success, 429, 529, timeout, and simulated unknown commit acknowledgement. A successful response contains an empty synthetic fixture and explicitly says extraction was not run.

The exact four-arm contract digest is bound to the gate and its fixture approval. The complete document manifest (ID, hash, page count, revision and scope) must match the gate manifest. Provider/model/rate and budget caps match the ledger; the frozen digest additionally binds model parameters, all four arms, prompts, schemas, rules, preprocessing, extraction semantics, oracle and review/trial conditions. Inputs are detached before the first await. Missing conditions are not inferred.

Reservation and claim each recheck the gate. Only a successful committed claim reaches the fixed recorder. Parallel/repeated use of one attempt has at most one record. A changed response scenario on an existing attempt is a conflicting replay, not a retry. An explicit new attempt consumes another reservation under the retry/cost limits.

429, 529 and timeout preserve unknown usage and the entire upper-bound reservation. They never trigger an automatic retry or zero-cost settlement. Simulated unknown commit acknowledgement consumes a claim, records no fake send, and preserves unknown accounting. This is an explicit scenario simulation, not injected evidence of a real database commit failure. Actual service exceptions propagate before recording; the adapter never guesses that a failed or uncertain claim succeeded.

Success settles fixed Usage(100,20), which is a test assertion and not measured token usage or billed cost. Actual billed USD and real comparison metrics remain null. No formal harness progression, quantity persistence, adoption, real extraction or network call occurs.

## Limits

Run only with a disposable database on an internal Docker network (or a network-none environment for pure tests). Importing the module does not sandbox a Python process. The approvals are synthetic fixture records, not user consent or production authorization.

Source bytes are verified by the linked-source gate but never attached to a transport or reread after claim. A returned claim cannot recall revocation/expiry/filesystem changes after its transaction boundary. Real immutable byte capture, provider payload construction, credentials, actual transport, actual commit-ack failure injection, usage reconciliation and real four-arm extraction quality remain unimplemented. The recorder is intentionally not a general HTTP mocking client.

## Tests

`test_fake_http_comparison.py` covers four arms, fixed trace order, HTTP-shaped failures, unknown holds, explicit retries, parallel same-attempt claims, approval revocation/expiry, linked source replacement, parent pause, alternate valid contracts and non-enum transport-like inputs. Parent isolated runner output is the authoritative pass/fail record, not this implementation description. Independent adversarial tests are recorded separately.
