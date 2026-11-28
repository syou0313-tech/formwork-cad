"""黄金の図の組の枠の候補: 1 つの PDF の全部の頁に、製品の図の検出（backend/src/services/reading/figures.py の
figures_on_page）をそのまま当て、図ごとの枠（pt＝72dpi の画素）・種類・題を書き出す（板 T-G0 の (1)・2026-11-29）。

読むだけ・網なし・AI を使わない・DB を使わない。文字の層の無い頁（画像の図面）も、範囲だけを出す検出に当てる
（取込の read_figures は文字の無い頁を飛ばすが、黄金の図の組は画像の図面の図も選ぶため）。
ここで出した枠は選ぶ道具（golden_select.py）が 1 回だけ凍結して組に写す。図の種類・題の正は、選ぶ道具が製品の
コードを使わずに文字の層から決める（枠だけを製品の検出から借りる）。

使い方（製品の backend を /app に読むだけで置いた使い捨てのコンテナで）:
  docker run --rm --network none --memory 3g --entrypoint python -v <作業ツリー>/backend:/app:ro \\
    -v <作業ツリー>/docs/verification/golden-figures:/tool:ro -v <出力>:/work -v <図面の置き場>:/pdf:ro -w /work \\
    <backend の image> /tool/detector_frames.py /pdf/<図面>.pdf <出力>.json
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.drawing_preprocess_service import DrawingPreprocessService  # noqa: E402
from src.services.reading.figures import READER_VERSION, figures_on_page  # noqa: E402
from src.services.watches.drawing_words import document_words  # noqa: E402


def main() -> int:
    pdf, out = Path(sys.argv[1]), Path(sys.argv[2])
    content = pdf.read_bytes()
    count = DrawingPreprocessService.pdf_page_count(content)
    started = time.monotonic()
    words = document_words(content, count)
    pages = {}
    for page in range(1, count + 1):
        result = figures_on_page(pdf, page, words.get(page) or [])
        pages[str(page)] = {
            "status": result.get("status"), "reason": result.get("reason"), "size": result.get("size"),
            "text_words": len(words.get(page) or []),
            "figures": [{"kind": f.get("kind"), "title": f.get("title"), "titles": f.get("titles"),
                         "bbox": list(f["bbox"]) if f.get("bbox") else None} for f in result.get("figures") or []],
        }
    json.dump({"pdf": pdf.name, "pages": count, "reader_version": READER_VERSION,
               "seconds": round(time.monotonic() - started, 1), "by_page": pages},
              out.open("w"), ensure_ascii=False, indent=1)
    print(json.dumps({"pdf": pdf.name, "pages": count, "figures": sum(len(p["figures"]) for p in pages.values()),
                      "errors": sum(1 for p in pages.values() if p["status"] != "ok"),
                      "seconds": round(time.monotonic() - started, 1)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
