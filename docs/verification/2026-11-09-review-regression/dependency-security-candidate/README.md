# Dependency security candidate (not adopted)

Historical candidate record: the minimal package/lock changes were subsequently adopted on 2026-11-10 while completing the local-trial workflow and its CI checks. See [the adoption and current verification](../../2026-11-10-trial-workflow/README.md). The sections below preserve the original candidate-only observations; they do not describe the current repository or a deployment.

## Scope and status

This is an isolated candidate only. Repository frontend source, package.json, package-lock.json, node_modules, .next, and running services were not updated. No commit, push, restart, deployment, customer database request, real drawing upload, exploit request, or authentication-value transmission was performed.

Workspace: `/tmp/formwork-security-fix-gqq7a9xu`. Candidate frontend, npm cache, node_modules, .next, and Vitest caches are independent, with no source node_modules symlinks. A separate `lifecycle-install` / `lifecycle-npm-cache` checks ordinary npm ci with scripts enabled. Source files were copied without .env files.

Next and eslint-config-next: 15.5.27 -> 15.5.29. Transitive follow-redirects: 1.16.1 -> 1.16.3 within Axios existing dependency range. Axios remains 1.20.0. No broad npm audit fix or major upgrade. Official registry metadata and integrity URLs are retained.

## Advisory and actual exposure are different

- [Next image optimization RCE](https://github.com/advisories/GHSA-2464-fhr4-w9xw): first patched Next 15.5.28. The advisory requires glibc-based Linux and identifies sharp >=0.35.5 as workaround. Existing repository lock already has sharp 0.35.5. Running frontend was read-only verified as Alpine with ld-musl-x86_64.so.1 and no glibc runtime. sharp was not resolvable from app root or Next package; that does not prove every file in the image is absent. Source has no next/image import and no custom image settings. Middleware excludes /_next/image, so absence of component usage is not treated as endpoint authentication or a universal mitigation. The observed running configuration does not meet the advisory's stated glibc condition. No exploit was run and no broad non-exploitability claim is made.
- [Server Actions DoS](https://github.com/advisories/GHSA-p3m5-59mp-jv5r): first patched Next 15.5.28. Requires App Router and at least one Server Action; advisory says applications without Server Actions are not vulnerable. The project uses App Router but source scan found no use server directive. Running server-reference manifest has node=0 and edge=0. This observed build does not meet the Server Action condition; future code changes could change exposure.
- [follow-redirects cross-realm sensitiveHeaders](https://github.com/advisories/GHSA-mrwp-f3q8-3g9p): affected 1.16.0-1.16.1, first patched 1.16.2; candidate uses current compatible 1.16.3. Dependency path is Axios -> follow-redirects. Source uses central Axios API client with cookie credentials; no direct follow-redirects or sensitiveHeaders use found. Advisory explicitly says exact Axios 1.20.0 normalized the array and did not reproduce, and built-in Authorization/Proxy-Authorization/Cookie protection remained effective. This is not evidence of credentials having leaked here. Browser Axios requests do not use the Node HTTP redirect implementation. No third-party credential-bearing request was sent.

Even with reduced observed exploitability, the old declared Next version fails the CI production audit. Updating the candidate removes the audit blocker and avoids relying on present deployment-specific conditions.

## Verification

Initial independent npm ci --ignore-scripts, next typegen, tsc --noEmit, lint, full suite, production build, npm audit --omit=dev all passed (results.json). Suite: 845 passed, 5 skipped, 60 files passed / 1 skipped. Production audit: zero findings. Lint passed with existing warnings. Build emitted network retry notices before success.

npm 10.9.9 removed libc metadata from otherwise unchanged platform dependency lock entries. These existing libc arrays were restored from the original lock; no package integrity/version/resolved metadata was fabricated. A second clean install and complete validation run on this minimal candidate is recorded separately in final-results.json. Ordinary lifecycle-enabled npm ci is separately recorded in lifecycle-ci-result.json. Final result: all eight minimal-candidate steps passed, including 845 tests passed / 5 skipped, build, and production audit with zero findings. Lifecycle-enabled ordinary npm ci also passed (664 packages); its lock is byte-identical to the final candidate. Original frontend 254 file SHA values are unchanged, with no added files. All six running service start timestamps remained unchanged. See lifecycle-lock-unchanged.json and service-preservation.json.

No browser/HTTP end-to-end test, Docker Alpine rebuild, image-optimizer functional test, live deployment verification, or backend regression was performed for this dependency-only candidate. The full frontend suite deliberately skips five integration cases. The audit is only a point-in-time production dependency audit, not a guarantee that all vulnerabilities are absent.

## Artifacts

- Advisory/registry JSON: official source responses.
- final-results.json and final-*.log: minimal-candidate verification.
- package.json.candidate / package-lock.json.candidate and *.patch: proposed artifacts only, not applied.
- lock-changes.json: package/version/field changes.
- normalization.json: unchanged dependency libc metadata restored from original.
- source-preservation.json: before/after original frontend source file SHA check.
- service-state-observed.json: running service timestamps (all precede this validation).
- running-container-readonly.json / running-runtime-confirmation.json: dependency/platform/action-count observations only.

Adoption requires a separate authorized repository change and eventual deployment approval; the publicly running version remains 15.5.27.
