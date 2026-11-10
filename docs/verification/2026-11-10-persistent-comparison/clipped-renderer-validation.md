# Offline clipped renderer proof

## Result

19 synthetic unittest tests pass. No customer PDF was opened, copied, rendered, or changed in this task. No network/AI/database/API/public service operation, new software installation, or product integration occurred. The Python prototype exists only in this verification directory.

`python3 -B -m unittest -v test_clipped_renderer test_windows_clip_bridge` from this directory reproduces the tests with existing WSL Python, Pillow 12.2.0, and Poppler 24.02.0. Final source SHA256, complete test output and a synthetic manifest example are in `clipped-renderer-results.json`.

## Verified

- Same DPI with no resize flags; lossless PNG. Synthetic known-exact CropBox (nonzero origin), 0/90/180/270-degree rotation, and right/bottom 1px windows match whole-page Poppler renders byte-for-byte in RGB pixels. PNG byte hash and decoded-pixel hash are recorded separately.
- Synthetic 4525.5 x 4833.44pt page at 200dpi yields expected 12571 x 13427px. Rendering only its final 1px succeeds under the child memory limit. This does not prove a complete real drawing is readable at that DPI.
- Source before/after SHA, caller-supplied page affine, rounded reported MediaBox, rotation, DPI, annotation inclusion, RGB/white background, renderer version and binary SHA, integer windows, crop SHA, and union coverage are explicit. Rectangle union does not count overlap twice; holes remain incomplete.
- Reject noninteger/bool DPI/windows, invalid geometry, supplied geometry mismatch, out-of-page windows, more than 12 windows (no automatic batching/truncation), source >64MiB, clip side >4096px, clip >16,777,216px, aggregate >20,000,000px, corrupt PDFs and detected source changes. Page extent is capped at 1,000,000px, DPI at 600, and only one unencrypted page is supported.
- Child limits: 512MiB address space, 15 CPU seconds, 80MiB output file, no core dump; per-command wall timeout <=30s (default20), aggregate subprocess deadline30s. Actual allocation failure and actual sleeping-child timeout tests pass. Diagnostics use bounded temporary files and only 64KiB per stream are read into the parent. Temp PNGs are cleaned automatically, including failures.

## Important limits and live gate

This is not a production or safe-untrusted-file sandbox. OS/process isolation and decompression/parser vulnerability protection need separate product design. Resource limits are proof limits, not measured optimal production limits. The parent retains at most20M rendered pixels worth of PNG inputs and no raster full-page buffer; the synthetic whole-page comparator is deliberately small.

`pdfinfo -box` rounds coordinates to two decimals. Its consistency check CANNOT certify arbitrary source geometry or the true page extent. `expected_extent_coverage` records only coverage of the supplied expected extent. `full_page_coverage` is false unless a small same-DPI full raster independently verifies actual dimensions. Known-exact synthetic fixtures compare against independently obtained full-raster dimensions. Page affine is a caller assertion for arbitrary inputs, not an exact parser result. No actual customer crop was attempted on rounded assumptions. Existing backend image has no pypdf, PyMuPDF/fitz, pdfplumber, or PyPDF2 (checked in disposable read-only, network-none container). No package was installed.

Coverage union is not core ownership: this clip prototype does not import or execute the pure planner and does not certify core uniqueness. Planner core-half-pixel metadata and complete approved run plan still need an integrated verifier. Source hashes detect before/after changes, not a transient modification restored before final hashing; immutable source snapshot/version locking remains required.

All manifests remain `offline_only`, `executable=false`, `model_cap_verified=false`. Model resize/patch/token behavior is not established. The real 3072px/320px overlap plan needs25 tiles, exceeding the unchanged12-tile limit. Sending12, loweringDPI, silently batching, or treating a partial crop as page coverage is prohibited. Exact parser/geometry, actual full-page extent evidence, independently bound truth/revision/orientation, model/version caps, whole-run authorization/budget and checkpoint coverage must be resolved before live use. A4 versus large foundation orientation/version questions remain unchanged.

## Additional existing-tool check

The repository frontend node_modules (depth4) has no pdfjs-dist, pdf-lib, pdfkit, or mupdf directories, and package.json/package-lock.json contain no references to these packages. Optional installed utilities mutool, qpdf, and Ghostscript are absent. pdftocairo is installed, but is a rendering/conversion tool rather than an exact page dictionary API. No existing exact page.view/rotate library was found in the checked repository or backend image. This absence applies to the checked WSL/repository/backend environments; the subsequent Windows check below found existing parser support. Nothing was installed, and no customer PDF was opened for this check.

## Existing Windows parser found (supersedes environment-wide absence assumption)

A limited check of the already installed Windows Python312 found pypdf6.6.0, PyMuPDF1.26.7, and pdfplumber0.10.3. No installation was needed. The PDF skill lists these as normal supported read tools; document-control supports Excel/Word/PowerPoint/Sheets, not a PDF surface.

An in-memory valid synthetic PDF was parsed with strict pypdf. CropBox strings [0.00001,0.00002,4525.50001,4833.44002], rotation90, MediaBox and UserUnit1 were preserved without pdfinfo's two-decimal formatting loss. No input or output file was opened in this check. This establishes a viable existing-library route to inspect customer source boxes read-only, but no customer file was actually opened and the Windows parser was subsequently integrated for synthetic-only validation as described below. pypdf numeric objects use floating representation, so this is preserved precision for the tested fixture, not arbitrary-precision proof for every PDF numeric token. UserUnit, inherited boxes, intersected/out-of-media CropBox, parser-vs-renderer conventions and actual pixel extents still require bounded cross-parser validation. Linux child resource limits do not automatically constrain the Windows Python process. The current offline/live gate is unchanged.

## Synthetic Windows-to-Linux bridge completion

`windows_pdf_metadata.py` runs with the existing Windows Python312 and receives only base64 synthetic PDF bytes through stdin (2MiB PDF limit,10s subprocess timeout). It opens no files or network connections. It rejects encrypted/multi-page inputs, nonorthogonal rotation, CropBox outside MediaBox and UserUnit other than1. Parser metadata includes original byte SHA, decimal-string box coordinates, rotation, UserUnit and parser version. The Linux renderer rejects metadata whose SHA/geometry/page differs. This is a trusted internal prototype contract, not signed third-party attestation.

The test runner generates PDFs only in repo-external disposable temporary directories. Fractional nonzero CropBox to5decimal places and all four rotations are passed through Windows pypdf then rendered by Linux Poppler. Independent same-DPI full-page raster dimensions and RGB crop bytes match. UserUnit2 is explicitly refused. A true width100.001pt vs rounded100pt at72dpi exercises the earlier false-coverage risk: pdfinfo round-trip consistency alone passes, but full raster width101 rejects expected100. Metadata SHA mismatch and unverified-expected-only coverage also reject or stay unverified.

Actual full raster verification is opt-in and limited to expected page area <=1,000,000px with the existing renderer subprocess memory/time limits. It does not attempt the full giant customer image. `actual_page_px` and `actual_full_page_extent_verified` record verification, and only this plus rectangle-union coverage may make `full_page_coverage=true`. Without verification, even complete expected coverage is not reported as complete actual-page coverage. Model execution remains false in all cases. Pixel extents use Decimal input parsing followed by exact integer-ratio subtraction/multiplication/ceil, independent of ambient Decimal precision. An independent-review finding exposed the earlier Decimal-context dependency; the corrected prec2 regression passes.

This demonstrates an installed-tool integration path, not broad PDF or production conformance. Arbitrary precision beyond pypdf numeric representation, non1UserUnit, unusual inherited/intersected boxes, parser discrepancies, adversarial customer documents, Windows process resource sandboxing and huge-page actual-extent verification remain outside scope. The Windows process does not inherit Linux memory/CPU rlimits; only tiny generated fixtures are used here. No customer PDFs were read, copied or rendered. No package installation or product/service changes occurred.
