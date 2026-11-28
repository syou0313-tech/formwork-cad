"""1 つの PDF の全部の頁に、製品の頁の行き先の台帳（backend/src/services/reading/page_ledger.py）をそのまま当てて数える
（答えの棚の道具・2026-11-29・板 T-A1 の (1)。読むだけ・網なし・AI を使わない・DB を使わない）。

製品の図面の文字の記録（watches/drawing_words.py の document_words・page_record・read_figures）を PDF から作り、
保存した頁の仕分けが無い図面（取り込んだ直後の新しい図面と同じ）として page_ledger に渡す。部材は渡さない
（部材の頁の突き合わせはしない）。壁の帯・網掛け・軸組図の壁は読まない（頁の行き先には効かない）。

使い方（図面の置き場を読むだけで置く・製品の backend を /app に読むだけで置いた使い捨てのコンテナで）:
  docker run --rm --network none --memory 3g --entrypoint python -v <作業ツリー>/backend:/app:ro \\
    -v <作業ツリー>/docs/verification/answer-shelf:/tool:ro -v <出力>:/work -v <図面の置き場>:/pdf:ro -w /work \\
    <backend の image> /tool/drawing_page_ledger.py /pdf/<図面>.pdf out.json [--no-figures]
出力: 頁ごとの図名・役割・意匠図の種類・行き先と、行き先ごとの数・行き先の決まっていない頁の数。
"""
import argparse
import collections
import json
import sys
import time

sys.path.insert(0, "/app")
from src.services.reading.page_ledger import page_ledger, summarize  # noqa: E402
from src.services.drawing_preprocess_service import DrawingPreprocessService  # noqa: E402
from src.services.watches.drawing_words import document_words, page_record, read_figures  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("out")
    parser.add_argument("--no-figures", action="store_true", help="頁の中の図の検出を読まない（速い）")
    args = parser.parse_args()
    content = open(args.pdf, "rb").read()
    count = DrawingPreprocessService.pdf_page_count(content)
    started = time.monotonic()
    words = document_words(content, count)
    pages, unreadable = {}, []
    for page in range(1, count + 1):
        record = page_record(words.get(page))
        if record is None:
            unreadable.append(page)
        elif record:
            pages[str(page)] = record
    record = {"pages": pages, "unreadable": unreadable}
    if not args.no_figures:
        record.update(read_figures(content, words, unreadable, count))
    drawing = {"id": "drawing", "filename": args.pdf.rsplit("/", 1)[-1], "page_count": count, "page_roles": None}
    ledger = page_ledger([drawing], {"drawing": record})
    summary = summarize(ledger)
    rows = [{key: row.get(key) for key in ("page", "title", "role", "role_from", "architectural_kind",
                                           "destination", "settled", "reason")} for row in ledger]
    out = {"pdf": drawing["filename"], "pages": count, "seconds": round(time.monotonic() - started, 1),
           "figures_read": not args.no_figures, "summary": summary,
           "architectural_kinds": dict(collections.Counter(r["architectural_kind"] for r in rows
                                                           if r.get("architectural_kind"))),
           "rows": rows}
    json.dump(out, open(args.out, "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("pdf", "pages", "seconds", "architectural_kinds")}, ensure_ascii=False))
    print(json.dumps({"destinations": summary["destinations"], "unsettled": summary["unsettled"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
