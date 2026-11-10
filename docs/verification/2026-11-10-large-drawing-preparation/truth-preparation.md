# Large drawing local reference preparation

## Scope and result
Two original PDFs were read locally without external AI calls, network transmission, database changes, installation or service changes. The SHA256 values match the earlier audit and were checked again after rendering and annotations. Existing dirty files were untouched.

The existing Windows Python 3.12 / pypdf 6.6.0 resolved MediaBox and CropBox to [0, 0, 4525.50167, 4833.44384] pt for both one-page documents. Rotate=0 and UserUnit=1; resolved Annots arrays have zero entries. Numeric precision is pypdf numeric representation, not arbitrary original-token precision. The first metadata attempt failed because Annots was indirect; resolving get_object completed the read without any source write. PDF metadata records Matplotlib creation times 2026-10-22 07:09:13Z and 07:09:19Z, titles 図面1 and 図面2. These timestamps do not prove drawing revision or authoritative equivalence.

## Local clip evidence
source-metadata.json binds exact parser metadata to source SHA. local-clip-evidence.json records four successful lossless PNG clips at 200 dpi, no resampling. Each is 1792 x 1792 pixels. Both documents use two half-open top-left raster windows:
- ROI 0: [4500, 5700, 6292, 7492], lower X1/X2 plan and section.
- ROI 1: [8300, 1300, 10092, 3092], X4 corner and adjacent plan/detail.

The raster extent expected from the decimal CropBox is 12571 x 13427. PDF coordinates use bottom-left origin; pixel coordinates use top-left origin. At Rotate=0, PDF x=px*0.36 and PDF y=4833.44384-py*0.36. Annotation boxes are manually approximate and bound only the visible text, not member geometry.

Existing clipped_renderer.py was reused with its 512 MiB address-space, 15-second CPU, 20-second per-command and 30-second per-render-run limits. Only two ROIs per source were rendered, 6,422,528 aggregate pixels per run, below its 20M cap. No full 200dpi raster was created. 1400px overview images were made solely to choose locations, never to read tiny text or establish truth. Four native-resolution clips were inspected with view_image. PNG/RGB hashes and pre/post source hashes are in the manifest. Full page coverage remains false; a successful ROI is not full-page evidence. The inherited renderer live_block_reason is generic; source geometry is now SHA-bound but provider limits and full extent remain unverified.

Images reside only outside the repository in C:\Users\syou\AppData\Local\Temp\cad-large-truth-proof, with names large_foundation-0.png, large_foundation-1.png, large_slab-0.png and large_slab-1.png. Do not upload or commit these customer images. Temporary files are review aids, not durable artifacts; source plus ROI and hash provide regeneration coordinates.

## Independent-reference boundary
annotation-manifest.json records eight literal-text observations with original SHA, page, ROI, PNG hash, pixel bbox and PDF bbox. annotation-schema.json deliberately requires business-truth adoption false and semantic values null. These observations were read directly from the crops without importing stored extraction candidates or past truth. They are AI visual references, not human-approved or exhaustive independent ground truth. An independent reviewer should re-open the local crop and compare each transcription before using it for a limited literal-reading test.

Examples visible in the crops include F1 / 450 / -900, FG1 / 400 / -80(-200) / 150+600, FG12 / 400 / -50(-200) / 150+600, and X1/X4 grid labels. The raw rows intentionally do not assign units, member dimensions, level meanings, physical identities or quantities. Their spacing is normalized and boxes approximate. Clear numerals do not prove field semantics or a member match. A locally visible 8,500 dimension may be transcribed without claiming its construction meaning. No count of 13 saved records was used as truth.

## Unverified
Authoritative revision/relationship, complete inventory, units and symbol semantics, Y-axis identity, cardinal orientation, ROI-edge contents, other fine text, contact/geometry/construction conditions and all quantities remain unverified. The paired ROIs visually share X-grid labels but semantic equivalence is not established. Four hand-selected readable regions are not a representative whole-page accuracy benchmark. Fee planning may count 4 ROI only as a small reading pilot, never as proof of full extraction quality.

No source file, product source, database, running stack, commit or push was changed. External transmission and paid execution remain unapproved.
