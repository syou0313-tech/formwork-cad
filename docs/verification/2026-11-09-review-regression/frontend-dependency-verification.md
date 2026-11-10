# Frontend dependency diagnosis

## Minimal resolution

The repository already declares `@testing-library/user-event: ^14.6.8` in devDependencies and locks version 14.6.8 with its official npm URL and SHA-512 integrity. The original `frontend/node_modules/@testing-library/user-event` is absent. This is installed-environment drift, not a source or manifest defect. No package.json or package-lock.json changes are appropriate for this finding.

An isolated dependency overlay fetched only `@testing-library/user-event@14.6.8` from the official npm registry using `npm pack --ignore-scripts` with a separate cache. The archive's SHA-512 matches the lockfile exactly. Existing packages are reused through symlinks without package writes; only the missing package is extracted into the isolated overlay. Original dependency packages, deployed services, containers, original .next and environment secrets were not changed. The initial overlay also symlinked the original .vite results cache, so Vitest updated its results.json. This cache-only side effect was identified, reported and fixed by replacing only the temporary overlay cache link with a local directory; original cache contents were not deleted or restored. The original development environment remains unrepaired; this exercise proves the missing dependency resolves the two type errors in isolation.

## Checks before final freeze

With explicit Node v22.23.4: Next typegen passed; full TypeScript `--noEmit --incremental false` passed; EditableCell and SpreadsheetCellEditing suites passed (145 tests). Existing React act warnings remain. An initial attempt used the Python subprocess environment's older default Node and Vitest failed at startup; rerunning with the required absolute Node22 path resolved that harness issue.

The first aggregate baseline had 830 passed, 5 skipped and 2 failed. Both failures were absent synthetic backend JSON fixtures because the temporary layout copied frontend only. The final harness preserves frontend plus its sibling docs fixture at the correct repository-relative path, without changing product tests.

## Production dependency audit: separate unresolved finding

`npm audit --omit=dev --audit-level=moderate --json --registry=https://registry.npmjs.org` returned exit 1, reporting two vulnerable packages: next (critical; lock version 15.5.27, suggested fix 15.5.29) and follow-redirects (high). See dependency-production-audit.json for exact advisories. The request transmitted dependency metadata, not source code, secrets or customer content. No audit fix, dependency upgrades or deployments were performed. This blocks any claim of all CI checks passing and requires separate review/remediation; audit reports do not alone establish exploitability in this deployment.

## Evidence

- dependency-workspace.json: isolated overlay path.
- dependency-verification.json and dependency-node22-*-output.txt: integrity, required Node22 checks and preservation checks.
- dependency-pack-output.txt: exact official archive metadata.
- baseline-full-suite-output.txt: initial suite and fixture-copy failures.
- run_frontend_final.py: frozen-source validation script with source hash comparison and repository-relative fixture transfer.
- frontend-final-verification.json and final-*-output.txt: generated after final source freeze.

No real API, external AI, customer data, commit, push, deployment, service restart or original dependency installation occurred. This overlay is not a clean npm ci validation. The production dependency audit remains a failure independently of test/typecheck results.

## Final frozen-source aggregate checks

Node22 Next typegen, full tsc, full lint (existing warnings), full Vitest (845 passed, 5 skipped, 60 passed files / 1 skipped file) and production build all passed. Original source hashes and copied source hashes stayed unchanged throughout the aggregate checks. These successes do not override the separate production npm audit failure.
