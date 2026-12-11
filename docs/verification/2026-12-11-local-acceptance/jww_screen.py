# 実JWW図面を前処理（検証と描画）にかけ、通るか・止まる理由を出す。図面の中身は出さない。
import sys, pathlib, json
from src.services.jww_preprocess_service import JwwPreprocessService as J
for p in sorted(pathlib.Path("/jww").rglob("*")):
    if p.suffix.lower() != ".jww": continue
    rel = str(p.relative_to("/jww"))
    try:
        png, meta = J.render_png(p.read_bytes(), enable_large_jww_tiling=True)
        print(json.dumps({"file": rel, "ok": True, "entities": meta.get("entity_count"), "png_kb": len(png)//1024}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"file": rel, "ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False))
