#!/usr/bin/env python3
"""指定した保存図を一件だけ再生し、実送信または模擬応答で帳票を作る。"""

import argparse
import asyncio
import hashlib
import io
import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw
from pypdf import PdfReader
from src.config import settings
from src.services.ai_spend import CostLimitReached, rate_for, request_upper_bound
from src.services.ai_usage_budget import Usage, rated_cost
from src.services.anthropic_service import AnthropicService
from src.services.harness_v2 import ai_roles, q8_view, s0_intake
from src.services.harness_v2.column_replay import ColumnReplay, export_column
from src.services.harness_v2.question_flow import QuestionFlow, QuestionLedger

DEFAULT_OUTPUT_TOKENS = 4096
MOCK_INPUT_TOKENS = 5000
MOCK_OUTPUT_TOKENS = 400
GZIP_PATTERN = "s0-truth-*.json.gz"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _records(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class ReplayProvider:
    def __init__(self, answers, model, output_tokens, ledger):
        self.ledger = ledger
        self.answers = {key: iter(values) for key, values in answers.items()}
        self.model = model
        self.output_tokens = output_tokens
        self.count = 0
        self.bounds = []

    async def analyze_with_prompt(self, image, system, user, *, response_schema, **_):
        size = (0, 0)
        if image is not None:
            with Image.open(io.BytesIO(image)) as img:
                size = img.size
        # 送信用メッセージと構造化出力の包みの余裕。実送信時は作成済み要求そのものから予約する。
        text = len(
            (system + user + json.dumps(response_schema, ensure_ascii=False)).encode(
                "utf-8"
            )
        )
        bound = request_upper_bound(
            self.model,
            text_bytes=text + 2048,
            image_size=size,
            max_output_tokens=self.output_tokens,
        )
        try:
            attempt = await self.ledger.reserve(self.model, bound)
        except CostLimitReached:
            return {"success": False, "error_code": "E_AI_COST_LIMIT"}
        try:
            answer = self._answer(response_schema)
        finally:
            await attempt.release()
        self.bounds.append(bound)
        self.count += 1
        return {"success": True, **answer}

    def _answer(self, response_schema):
        fields = response_schema["properties"]
        if "ありえない" in fields:
            answer = {"ありえない": []}
        else:
            key = next(iter(fields))
            queue = self.answers.get(key)
            if queue is None:
                raise ValueError(f"再生用に「{key}」の答えを用意してください")
            answer = next(queue, None)
            if answer is None:
                raise ValueError(f"再生用に「{key}」の答えを追加してください")
        return answer


def _saved_images(truth, sizes):
    pages = {page["page"]: page for page in truth["pages"]}

    def draw(page, box, scale):
        x, y, right, bottom = box
        image = Image.new("RGB", (round((right - x) * scale), round((bottom - y) * scale)), "white")
        pen = ImageDraw.Draw(image)
        if page not in pages:
            pen.text((8, 8), "SIMULATION", fill="black")
            return image
        source = pages[page]
        for figure in [*source.get("figures", ()), *source.get("blocks", ())]:
            if not figure.get("data"):
                continue
            ratio = (
                figure.get("mm_per_pt")
                if not figure.get("data_unit")
                else s0_intake.PT_MM
            )
            if not ratio:
                continue
            for line in figure["data"]["lines"]:
                pen.line([
                    (value / ratio - offset) * scale
                    for value, offset in zip(line[:4], (x, y, x, y))
                ], fill="black")
        return image

    @lru_cache(maxsize=4)
    def render(page):
        return draw(page, (0, 0, *sizes[page]), 2)

    def region(page, box, pixels):
        return draw(page, box, pixels / max(box[2] - box[0], box[3] - box[1]))

    render.region = region
    return render


def _pdf_images(pdf, supplements, truth, sizes):
    content = pdf.read_bytes()
    if hashlib.sha256(content).hexdigest() != truth["source_sha256"]:
        raise ValueError("PDF と保存済みの受付記録の指紋が異なります")
    sources = {page: (content, page) for page in sizes}
    for number, path, page in supplements:
        number, page = int(number), int(page)
        if number in sources or number <= 0 or page <= 0:
            raise ValueError("補足 PDF の頁番号が不正か既存の頁と重複します")
        supplement = Path(path).read_bytes()
        info = PdfReader(io.BytesIO(supplement)).pages[page - 1]
        width, height = float(info.mediabox.width), float(info.mediabox.height)
        sizes[number] = (height, width) if info.rotation % 180 else (width, height)
        sources[number] = (supplement, page)

    @lru_cache(maxsize=4)
    def render(number):
        document, page = sources[number]
        return ai_roles.render_pdf_page(document, sizes[number])(page)

    def region(number, box, pixels):
        document, page = sources[number]
        return q8_view.render_region(document, page, box, pixels)

    render.region = region
    return render


def run(args):
    truth = s0_intake.load_truth(args.intake)
    scenario = _load(args.scenario)
    pages = _load(args.roles / "pages.json")
    records = _records(args.intake.with_name("records.jsonl")) + _records(
        args.roles / "records.jsonl"
    )
    sizes = {page["page"]: tuple(page["size_pt"]) for page in truth["pages"]}
    ledger = QuestionLedger(args.cap)
    model = settings.ANTHROPIC_MODEL_FLASH
    if args.simulate:
        if not scenario.get("simulated"):
            raise ValueError("再生は simulated を付けた試験用の入力を指定してください")
        sizes.update(
            {
                int(page): tuple(size)
                for page, size in scenario.get("mock_page_sizes", {}).items()
            }
        )
        render = _saved_images(truth, sizes)
        service = ReplayProvider(
            scenario["mock_answers"], model, args.output_tokens, ledger
        )
    else:
        if (
            scenario.get("simulated")
            or "mock_answers" in scenario
            or "mock_page_sizes" in scenario
        ):
            raise ValueError("実送信に試験用の入力を使えません")
        render = _pdf_images(args.pdf, args.supplement, truth, sizes)
        settings.ANTHROPIC_MAX_OUTPUT_TOKENS = args.output_tokens
        service = AnthropicService()
        service.spend = ledger
    flow = QuestionFlow(service, ledger, render, sizes, use_pro=False)
    result = asyncio.run(
        ColumnReplay(flow, truth, pages, records, simulated=args.simulate).run(scenario)
    )
    if args.simulate:
        rough = (
            rated_cost(Usage(MOCK_INPUT_TOKENS, MOCK_OUTPUT_TOKENS), rate_for(model))
            * service.count
        )
        result["実行した模擬呼出し"] = service.count
        result["見込み米ドル"] = str(rough)
        result["通常経路の予約見積米ドル"] = str(sum(service.bounds, Decimal(0)))
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (args.out / "trace.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if result["明細"]:
        excel, pdf = export_column(result)
        (args.out / "column.xlsx").write_bytes(excel)
        (args.out / "column.pdf").write_bytes(pdf)
    print(
        json.dumps(
            {
                "段": len(result["段"]),
                "明細": len(result["明細"]),
                "止まった手": result["止まった手"],
                "呼出し": sum(not row.get("呼ばなかった") for row in ledger.calls),
                "見込み米ドル": result.get("見込み米ドル"),
                "実行費用": result["費用"]["実額の米ドル"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if result["明細"] else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--simulate", action="store_true")
    mode.add_argument(
        "--real", action="store_true", help="送信・費用が明示承認された図面に使う"
    )
    parser.add_argument("--intake", type=Path, required=True, help=GZIP_PATTERN)
    parser.add_argument(
        "--roles", type=Path, required=True, help="頁と図の役目の保存先"
    )
    parser.add_argument(
        "--scenario", type=Path, required=True, help="対象と独立に確認した証拠の記録"
    )
    parser.add_argument("--pdf", type=Path, help="保存済み受付記録と同じ原図 PDF")
    parser.add_argument(
        "--supplement",
        nargs=3,
        action="append",
        default=[],
        metavar=("番号", "PDF", "頁"),
    )
    parser.add_argument("--out", type=Path, required=True, help="まだ無い結果の置き場")
    parser.add_argument("--cap", type=Decimal, default=ai_roles.COST_CAP_USD)
    parser.add_argument("--output-tokens", type=int, default=DEFAULT_OUTPUT_TOKENS)
    args = parser.parse_args()
    if args.real and args.pdf is None:
        parser.error("--real には --pdf が必要です")
    if args.output_tokens <= 0 or args.out.exists():
        parser.error("出力トークンは正の値、出力先はまだ無い場所を指定してください")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
