from app.services.vector_extractor import VectorExtractor
import fitz

# PDFを開く
doc = fitz.open('/app/uploads/pdfs/新栄1丁目　構造図.pdf')
page = doc[0]
paths = page.get_drawings(extended=True)

print(f'Total paths: {len(paths)}')

# 最初の20個のパスを詳細に調査
extractor = VectorExtractor()
passed = 0
failed = 0

for i, path in enumerate(paths[:20]):
    is_structural = extractor._is_structural_path(path)
    width = path.get('width', 0)
    color = path.get('color', [0, 0, 0])
    opacity = path.get('stroke_opacity', 0)
    
    if is_structural:
        passed += 1
        print(f'PASS {i}: w={width:.3f}, c={color}, o={opacity}')
    else:
        failed += 1
        if failed <= 10:
            print(f'FAIL {i}: w={width:.3f}, c={color}, o={opacity}')

print(f'\nSummary: {passed} passed, {failed} failed out of 20')
