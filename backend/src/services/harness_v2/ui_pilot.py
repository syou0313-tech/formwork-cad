"""開発用の合成図面と、柱1本の確認・積算の接続。"""

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.config import settings

from . import s0_intake as s0
from .s11_calculation import calculate_member, product_input
from .s11_reports import format_reports

MAX_PDF_BYTES = 1024 * 1024
READ_TASK_PREFIX = "reading-v2-pilot-"
CALC_TASK_PREFIX = "reading-v2-pilot-calc-"
Dimension = Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class StandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str
    symbol: Text
    source_text: Text
    width_mm: Dimension | None
    depth_mm: Dimension | None
    height_mm: Dimension | None
    x_mm: Annotated[float, Field(allow_inf_nan=False)]
    y_mm: Annotated[float, Field(allow_inf_nan=False)]
    bottom_mm: Annotated[float, Field(allow_inf_nan=False)]
    isolated: Literal[True]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    action: Literal["confirm", "unknown", "correct"]
    reason: Text | None = None
    width_mm: Dimension | None = None
    depth_mm: Dimension | None = None
    height_mm: Dimension | None = None


def enabled(project_id: UUID) -> bool:
    return bool(settings.DEBUG and settings.MIGRATION_ENV == "development"
                and settings.READING_V2_PILOT_REPLY
                and settings.READING_V2_PILOT_PROJECT == project_id)


def saved_enabled(project_id: UUID) -> bool:
    return bool(settings.DEBUG and settings.MIGRATION_ENV == "development"
                and settings.READING_V2_PILOT_PROJECT == project_id
                and Path(settings.READING_V2_SAVED_RUN).is_absolute()
                and Path(settings.READING_V2_SAVED_WORK).is_absolute())


def calculation_job_name(read_id: UUID, revision: int) -> str:
    return f"{CALC_TASK_PREFIX}{uuid5(read_id, str(revision))}"


def read_column(filename: str, content: bytes, reply_path: Path, floor: str) -> dict:
    if not content.startswith(b"%PDF-") or len(content) > MAX_PDF_BYTES:
        raise ValueError("開発用の1頁PDFを選んでください")
    digest = sha256(content).hexdigest()
    reply = StandIn.model_validate_json(reply_path.read_bytes())
    if reply.sha256 != digest:
        raise ValueError("この図面に対応する開発用の回答がありません")
    entry = s0.ledger_entry(filename, content)
    if entry.get("broken") or entry["pages"] != 1:
        raise ValueError("開発用の1頁PDFを選んでください")

    words = s0.default_word_reader(content, 1)
    intake = s0.run_inputs([(filename, content)], word_reader=lambda *_: words)["items"][0]["result"]
    if not intake["truth"] or intake["summary"]["page_errors"]:
        raise ValueError("図面の頁を読み取れませんでした")

    tokens = reply.source_text.split()
    page_words = s0.words_in_pt(words.get(1, []), tuple(intake["truth"]["pages"][0]["size_pt"]))
    matches = [page_words[i:i + len(tokens)] for i in range(len(page_words))
               if [word["text"] for word in page_words[i:i + len(tokens)]] == tokens]
    if len(matches) != 1:
        raise ValueError("柱の根拠となる文字を図面の1か所に結び付けられません")
    match = matches[0]
    box = [min(w["bbox"][0] for w in match), min(w["bbox"][1] for w in match),
           max(w["bbox"][2] for w in match), max(w["bbox"][3] for w in match)]
    evidence = s0.make_record(
        f"S0-{digest[:12]}-pilot-text", "柱の注記", reply.source_text, "確定", "文字",
        ["D16"], "保管図面から取得した文字", page=f"{filename}#p1", bbox_pt=box, check="通った",
    )
    missing = [label for label, value in (
        ("幅", reply.width_mm), ("奥行", reply.depth_mm), ("高さ", reply.height_mm),
    ) if value is None]
    number = f"{evidence['番号']}-column"
    source = s0.make_record(
        f"{number}-r1", f"{floor}の柱 {reply.symbol}", {
            "種類": "柱", "符号": reply.symbol, "階識別子": floor,
            "断面_mm": [reply.width_mm, reply.depth_mm], "高さ_mm": reply.height_mm,
            "位置_mm": [reply.x_mm, reply.y_mm], "下端_階相対_mm": reply.bottom_mm,
            "接続部材の記録": [],
        },
        "不明" if missing else "仮", "開発用の回答", ["D16", "D59", "D73"],
        "図面で確かめてください" if not missing else "寸法が不明です（" + "・".join(missing) + "）",
        page=evidence["根拠の位置"]["頁"], bbox_pt=box,
        depends=[evidence["番号"]], question=f"Q-{number}",
    )
    source["段"] = "S10"
    source["AI の答え"] = {"提供元": "代役", "図面の指紋": digest, "孤立柱": reply.isolated}
    return {"revision": 1, "source": source, "evidence": evidence, "history": [],
            "sha256": digest, "filename": filename, "page": 1}


def answer(pilot: dict, body: Answer, actor: str) -> dict:
    revision = pilot["revision"]
    if body.revision != revision:
        raise ValueError("確認内容が更新されました。開き直して確かめてください")
    before = pilot["source"]
    source = {**before, "値": dict(before["値"]), "出どころ": "人の確認", "確かめ": "未",
              "差し替え": before["番号"], "番号": before["番号"].rsplit("-r", 1)[0] + f"-r{revision + 1}"}
    if body.action == "confirm":
        if before["状態"] != "仮":
            raise ValueError("寸法を訂正してから確かめてください")
        source.update({"状態": "確定", "理由": "図面と柱の寸法・取り合いを照合済み", "確かめ": "通った"})
        product_input(source)
    else:
        if not body.reason:
            raise ValueError("理由を入力してください")
        source.update({"状態": "不明", "理由": body.reason})
        if body.action == "correct":
            if None in (body.width_mm, body.depth_mm, body.height_mm):
                raise ValueError("幅・奥行・高さをすべて入力してください")
            source["値"].update({"断面_mm": [body.width_mm, body.depth_mm], "高さ_mm": body.height_mm})
            source["状態"] = "仮"
            product_input(source)
    receipt = {"action": body.action, "actor": actor, "at": datetime.now(timezone.utc).isoformat(),
               "reason": source["理由"], "source": before}
    return {**pilot, "revision": revision + 1, "source": source, "history": [*pilot["history"], receipt]}


def calculate(pilot: dict) -> dict:
    source = pilot["source"]
    result, _ = calculate_member(source)
    if source["状態"] == "不明":
        result["理由"] = source["理由"]
    return result


def can_submit(pilot: dict, quantity: dict | None) -> bool:
    source = pilot["source"]
    return bool(quantity and quantity["状態"] == source["状態"] == "確定"
                and quantity["値"]["部材の記録"] == source["番号"]
                and all(quantity["値"][unit] is not None for unit in ("㎡", "m³")))


def reports(pilot: dict, quantity: dict) -> dict:
    return format_reports([quantity], [pilot["source"]])
