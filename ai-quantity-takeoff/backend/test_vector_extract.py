from app.services.vector_extractor import VectorExtractor

# 実際のextract_structural_linesを実行
extractor = VectorExtractor()
vectors = extractor.extract_structural_lines(
    '/app/uploads/pdfs/新栄1丁目　構造図.pdf',
    page_num=0,
    filter_layers=True
)

print(f'Extracted vectors: {len(vectors)}')

if len(vectors) > 0:
    print(f'First vector: {vectors[0]}')
else:
    print('No vectors extracted!')
    
    # デバッグ: パスのitemsを確認
    import fitz
    doc = fitz.open('/app/uploads/pdfs/新栄1丁目　構造図.pdf')
    page = doc[0]
    paths = page.get_drawings(extended=True)
    
    print(f'\nDebug: Total paths = {len(paths)}')
    
    # 最初の5個のパスのitemsを確認
    for i, path in enumerate(paths[:5]):
        items = path.get('items', [])
        print(f'Path {i}: {len(items)} items')
        if items:
            print(f'  First item: {items[0]}')
