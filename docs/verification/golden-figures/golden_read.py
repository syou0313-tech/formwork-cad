"""黄金の図の組に、製品の読取（backend/src/services/reading/sections.py の read_document_async・図ごとの読み）を
実際の AI で流す（板 T-G0 の (3)・2026-11-29）。採点は別の道具（golden_score.py・AI も製品も使わない）。

- 流すのは、正解を付けた図（「規則で付けた」）のある頁だけ。頁ごとに製品の入口をそのまま呼ぶ（図の検出・種類の
  振り分け・通りの切り出し・縮尺・読取担当 SectionReader〈軽いモデル〉・共通の知識は、すべて製品のまま）。
- 費用: 製品の AnthropicService の費用の番（reserve → settle）に、この道具の番を付けて、要求ごとの使用量と額を残す。
  使った額と送っている要求の上限の和が CAP_USD を超える要求は送らない（製品の上限の断りと同じ形で失敗にする）。
- 失敗が 2 回続いたら止める（以後の要求は送らず、読めなかった通りとして製品が質問に残す。結果に stopped を残す）。
- DB を使わない。網は Anthropic へ出るためだけ（compose の網に入れない）。キーは環境から（値を書き出さない）。

使い方（重い処理の鍵の中で・使い捨てのコンテナ。作業ツリーの backend を読むだけで置く）:
  docker run --rm --memory 3g --user $(id -u):$(id -g) -e HOME=/tmp --env-file <本体>/backend/.env.anthropic \\
    --entrypoint python -v <作業ツリー>/backend:/app:ro -v <作業ツリー>/docs/verification/golden-figures:/tool:ro \\
    -v <棚>:/golden -w /tmp <backend の image> /tool/golden_read.py /golden/truth-v1.json /golden/pdf /golden/reads/read-v1.json
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.ai_spend import CostLimitReached, rate_for  # noqa: E402
from src.services.ai_usage_budget import Usage, rated_cost  # noqa: E402
from src.services.anthropic_service import AnthropicService  # noqa: E402
from src.services.drawing_preprocess_service import DrawingPreprocessService  # noqa: E402
from src.services.reading import knowledge  # noqa: E402
from src.services.reading.figure_reading import SectionReader  # noqa: E402
from src.services.reading.sections import read_document_async  # noqa: E402
from src.services.watches.drawing_words import document_words  # noqa: E402

CAP_USD = Decimal(os.environ.get("GOLDEN_CAP_USD", "20"))
PAGE_CONCURRENCY = int(os.environ.get("GOLDEN_PAGE_CONCURRENCY", "3"))
STOP_AFTER_FAILURES = 2


class ToolSpend:
    """要求ごとの使用量と額を残す番。CAP_USD を超える要求は断る"""

    def __init__(self, cap: Decimal):
        self.cap, self.spent, self.in_flight, self.rows = cap, Decimal(0), Decimal(0), []

    async def reserve(self, model: str, bound: Decimal):
        if self.spent + self.in_flight + bound > self.cap:
            # 製品の CostLimitReached は message が要る（無いと KeyError になり、製品が E_AI_PARSE として返していた・
            # 第 215・216 回の 39 頁の「失敗 2 回」の原因。1 要求の取り置き 約 1.30 米ドル × 3 頁の同時で上限 5 に当たった）
            raise CostLimitReached({"code": "E_AI_COST_LIMIT", "limit": "golden_cap", "cap_usd": str(self.cap),
                                    "message": f"黄金の図の組の道具の上限 {self.cap} 米ドルに達するので送らない"})
        self.in_flight += bound
        return _Attempt(self, model, bound)


class _Attempt:
    def __init__(self, guard: ToolSpend, model: str, bound: Decimal):
        self.guard, self.model, self.bound, self.closed = guard, model, bound, False

    async def _close(self, state: str, charged: Decimal, usage: dict | None = None):
        if self.closed:
            return
        self.closed = True
        self.guard.in_flight -= self.bound
        self.guard.spent += charged
        self.guard.rows.append({"model": self.model, "state": state, "usd": str(charged), "usage": usage})

    async def settle(self, usage: dict):
        try:
            amount = rated_cost(Usage(**usage), rate_for(self.model))
        except (TypeError, ValueError):
            return
        await self._close("settled", amount, usage)

    async def release(self):
        await self._close("released", Decimal(0))

    async def unknown(self):
        await self._close("unknown", self.bound)


class StoppedRun(RuntimeError):
    pass


class GuardedReader:
    """製品の読取担当を包み、失敗の続きを数える（2 回続いたら以後を送らない）"""

    def __init__(self, reader):
        self.reader, self.streak, self.failures, self.calls, self.stopped = reader, 0, [], 0, None

    async def __call__(self, **request):
        if self.stopped:
            raise StoppedRun(self.stopped)
        self.calls += 1
        try:
            answer = await self.reader(**request)
        except Exception as exc:  # noqa: BLE001 — 製品は通りごとの質問に残す。ここでは数えて投げ直す
            self.streak += 1
            self.failures.append({"page": request.get("page"), "grid": request.get("grid"), "stage": request.get("stage"),
                                  "error": f"{type(exc).__name__}: {exc}"[:300]})
            if self.streak >= STOP_AFTER_FAILURES:
                self.stopped = f"失敗が {self.streak} 回続いた（最後: {type(exc).__name__}）"
            raise
        self.streak = 0
        return answer


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return None
    return value


def import_grids(spec: str | None) -> dict[str, dict]:
    """環境の GOLDEN_IMPORT_TRIALS（「岐阜=/trial-gifu,イエローハット=/trial-yh」・reimport.sh の置き場の案件の段）の
    取込の記録（trial-p*.json の部材が残した通り芯の名前と位置）から、案件ごとの通り芯の位置を作る（板 T-M0）。
    決め方は製品の取込の入口（sections.import_grid_lines）と同じ grid_positions（人の登録した通り芯の表は記録に無い）"""
    import glob

    from src.services.grid_positions import grids_from_placements, project_lines, with_borrowed_lines

    out: dict[str, dict] = {}
    for part in (spec or "").split(","):
        if "=" not in part:
            continue
        case, directory = (x.strip() for x in part.split("=", 1))
        rows = []
        for trial in sorted(glob.glob(str(Path(directory) / "trial-p*.json"))):
            for floor, members in (json.loads(Path(trial).read_text()).get("members") or {}).items():
                for m in members:
                    placement = ((m.get("ai_extracted") or {}).get("input_evidence") or {}).get("placement")
                    rows.append({**m, "floor_id": floor, "placement": placement})
        lines = project_lines(with_borrowed_lines(grids_from_placements(rows)))
        if any(lines.values()):
            out[case] = lines
    return out


async def run(truth_path: Path, pdf_dir: Path, out: Path) -> dict:
    truth = json.loads(truth_path.read_text())
    case_of = {f["source"]: f.get("case") for f in truth["figures"]}
    grids = import_grids(os.environ.get("GOLDEN_IMPORT_TRIALS"))
    pages: dict[str, set[int]] = {}
    for figure in truth["figures"]:
        if figure.get("status") == "規則で付けた":
            pages.setdefault(figure["source"], set()).add(int(figure["page"]))
    service = AnthropicService()
    spend = ToolSpend(CAP_USD)
    service.spend = spend
    if os.environ.get("GOLDEN_DRY"):
        # 費用の見積もり用: AI を呼ばず、挙げる段で形 0 を返す（送るはずの切り出しの数だけを数える）
        async def fake(**request):
            return []
        reader = GuardedReader(fake)
    else:
        if not service.is_ready:
            raise SystemExit("AI のキーが無い")
        reader = GuardedReader(SectionReader(service))
    gate = asyncio.Semaphore(PAGE_CONCURRENCY)
    reads: dict[str, dict[str, dict]] = {}
    timings: dict[str, dict[str, float]] = {}
    started = time.monotonic()

    async def one(source: str, path: Path, page: int, words: dict):
        async with gate:
            if reader.stopped:
                return
            t0 = time.monotonic()
            try:
                result = await read_document_async(path, visual_reader=reader, pages=[page], words_by_page=words,
                                                   known_grids=grids.get(case_of.get(source)))
            except Exception as exc:  # noqa: BLE001
                result = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            reads[source][str(page)] = _jsonable(result)
            timings[source][str(page)] = round(time.monotonic() - t0, 1)
            print(json.dumps({"source": source, "page": page, "seconds": timings[source][str(page)],
                              "usd": str(spend.spent), "calls": reader.calls}, ensure_ascii=False), flush=True)

    jobs = []
    for source, wanted in sorted(pages.items()):
        path = pdf_dir / f"{source}.pdf"
        content = path.read_bytes()
        words = document_words(content, DrawingPreprocessService.pdf_page_count(content))
        reads[source], timings[source] = {}, {}
        jobs += [one(source, path, page, words) for page in sorted(wanted)]
    await asyncio.gather(*jobs)
    usage_total: dict[str, int] = {}
    for row in spend.rows:
        for key, value in (row.get("usage") or {}).items():
            if isinstance(value, int):
                usage_total[key] = usage_total.get(key, 0) + value
    run_info = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seconds": round(time.monotonic() - started, 1),
        "model": service.model_flash_name, "knowledge": knowledge.stamp(), "cap_usd": str(CAP_USD),
        "cost_usd": str(spend.spent), "requests": len(spend.rows),
        "requests_by_state": {s: sum(1 for r in spend.rows if r["state"] == s) for s in {r["state"] for r in spend.rows}},
        "usage_total": usage_total, "reader_calls": reader.calls, "failures": reader.failures,
        "stopped": reader.stopped, "pages": {s: sorted(int(p) for p in v) for s, v in reads.items()},
        "page_seconds": timings, "concurrency": PAGE_CONCURRENCY,
        "import_grids": {case: {axis: len(v) for axis, v in lines.items()} for case, lines in grids.items()},
        "import_trials": os.environ.get("GOLDEN_IMPORT_TRIALS"),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"run": run_info, "reads": reads}, ensure_ascii=False, indent=1))
    return run_info


def main() -> int:
    info = asyncio.run(run(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
    print(json.dumps({k: info[k] for k in ("seconds", "model", "cost_usd", "requests", "requests_by_state",
                                           "reader_calls", "stopped")}, ensure_ascii=False))
    print(json.dumps({"failures": len(info["failures"])}, ensure_ascii=False))
    return 0 if not info["stopped"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
