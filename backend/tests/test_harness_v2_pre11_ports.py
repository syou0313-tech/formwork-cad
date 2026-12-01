"""読取の通常の受け口で、監査の指摘 3〜11 を確かめる。"""

import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from src.services import anthropic_service
from src.services.harness_v2 import ai_roles, pipeline, s0_intake, s2_grid, s2_notes, s4_stage, s6_stage
from src.services.harness_v2.pipeline_ai import PipelineAI
from test_harness_v2_s1 import SIZE, block, members, w
from test_harness_v2_s2 import plan
from test_harness_v2_s4 import fixture as symbol_fixture, span


def issue(number):
    return pytest.mark.xfail(reason=f"T-V2-AIPORT1-A 指摘 {number}", strict=True, raises=AssertionError)


def stream_reply(raw, *, complete=True):
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 100}}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": raw}},
    ]
    if complete:
        events += [
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 20}},
            {"type": "message_stop"},
        ]
    return httpx.Response(200, text="".join(f"data: {json.dumps(event)}\n\n" for event in events))


def wire_json(value):
    return json.dumps(value, ensure_ascii=False)


@pytest.fixture
def fake_http(monkeypatch):
    """差し替えるのは通信層。提供元の応答検査とハーネスの受理はそのまま実行する。"""
    client = httpx.AsyncClient
    boundary = SimpleNamespace(requests=[], replies=[], handler=None)

    async def handle(request):
        payload = json.loads(request.content)
        boundary.requests.append(payload)
        if boundary.handler:
            return await boundary.handler(payload)
        if not boundary.replies:
            raise RuntimeError("予定していない擬似通信")
        return boundary.replies.pop(0)

    monkeypatch.setattr(
        anthropic_service.httpx, "AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(handle), **options),
    )
    return boundary


@pytest.fixture
def send(fake_http):
    service = anthropic_service.AnthropicService(api_key="local-test", model_flash=pipeline.MODEL)

    async def transport(question, attempt, image, system, user, **options):
        return await service.analyze_with_prompt(image, system, user, **options)

    return transport


def port(send, *, ledger=None):
    return PipelineAI(send, lambda _: Image.new("RGB", (120, 120)), {1: (120, 120)}, ledger=ledger)


def request_text(payload):
    return payload["messages"][0]["content"][-1]["text"]


def intake_snapshot(tmp_path, pages):
    original = tmp_path / "intake"
    original.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    pdf = tmp_path / "synthetic.pdf"
    content = b"synthetic saved intake"
    pdf.write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    truth = {
        "source": pdf.name, "source_sha256": sha,
        "pages": [{"page": p, "size_pt": SIZE, "figures": []} for p in pages],
    }
    saved = s0_intake.save_truth(truth, original)
    (original / "questions.json").write_text("[]")
    (original / "records.jsonl").write_text("")
    return pdf, original / saved["path"], out


def run_pages_through_pipeline(tmp_path, monkeypatch, pages):
    inputs = intake_snapshot(tmp_path, pages)
    monkeypatch.setattr(s0_intake, "default_word_reader", lambda *args: pages)
    pipeline.run_stage("S0", *inputs)
    return inputs


@issue(3)
def test_grid_disagreement_reaches_human_with_both_readings(fake_http, send):
    first = {"名前": "X5", "根拠": "丸の内側"}
    second = {"名前": "X2", "根拠": "外側に続く線"}
    fake_http.replies.extend(stream_reply(wire_json(answer)) for answer in (first, second))
    drawing = plan(x_names=("X1", "?", "X3"), decided=True)
    with PipelineAI(send, lambda _: Image.new("RGB", (420, 420)), {1: (420, 420)}) as ai:
        result = s2_grid.read_grids(drawing, "p1", reader=ai.for_stage("S2"))
    assert len(fake_http.requests) == 2
    assert first["名前"] not in request_text(fake_http.requests[1])
    assert second["名前"] not in {g["名前"] for g in result["grids"]}
    [human] = [q for q in result["questions"] if q["手"] == "2-3"]
    assert human["状態"] == "開いている"
    assert set(human["候補"]) >= {first["名前"], second["名前"]}
    evidence = wire_json(human)
    assert all(value in evidence for answer in (first, second) for value in answer.values())


def test_grid_matching_reads_still_require_a_valid_position(fake_http, send):
    fake_http.replies.extend([
        stream_reply(wire_json({"名前": "A5", "根拠": "一回目"})),
        stream_reply(wire_json({"名前": "A5", "根拠": "二回目"})),
    ])
    with port(send) as ai:
        result = s2_grid.ask_q3(
            ai.for_stage("S2"),
            {"型": "Q3", "番号": "Q3-mark", "頁": 1, "両隣": ["A1", "A3"],
             "切り出し_pt": [10, 10, 20, 20]},
            "A1", "A3",
        )
    assert len(fake_http.requests) == 2
    assert result["名前"] is None


def floor_pages():
    return {
        1: block(name="1階伏図", number="S-01") + members(),
        2: block(name="中層床伏図", number="S-02") + members() + [
            w("2FL+50", 0.2, 0.2), w("2SL-30", 0.3, 0.3),
        ],
        3: block(name="3階伏図", number="S-03") + members(),
    }


@issue(4)
def test_invalid_floor_name_gets_one_independent_text_reread(tmp_path, monkeypatch, fake_http, send):
    inputs = run_pages_through_pipeline(tmp_path, monkeypatch, floor_pages())

    async def answer(payload):
        user = request_text(payload)
        if "中層床伏図" not in user:
            return stream_reply('{"ありえない": []}')
        number = sum("中層床伏図" in request_text(row) for row in fake_http.requests)
        return stream_reply(wire_json({
            "言い回し": "中層", "階": "高さ不詳" if number == 1 else "2階",
            "根拠": "高さの文字",
        }))

    fake_http.handler = answer
    pipeline.run_stage("S1", *inputs, transport=send)
    saved = pipeline.read_json(inputs[-1] / "S1.json")
    floor = next(q for q in saved["questions"] if q["種類"] == "階" and q["頁"] == 2)
    assert floor["状態"] == "開いている"
    requests = [request_text(row) for row in fake_http.requests if "中層床伏図" in request_text(row)]
    assert len(requests) == 2
    assert requests[0] != requests[1] and "高さ不詳" not in requests[1]
    assert next(page for page in saved["pages"] if page["page"] == 2)["階"] == []


@issue(5)
def test_floor_evidence_includes_original_level_marks_and_neighbouring_titles(
    tmp_path, monkeypatch, fake_http, send,
):
    inputs = run_pages_through_pipeline(tmp_path, monkeypatch, floor_pages())

    async def answer(payload):
        if "中層床伏図" in request_text(payload):
            return stream_reply('{"言い回し":"中層","階":"2階","根拠":"高さの文字"}')
        return stream_reply('{"ありえない": []}')

    fake_http.handler = answer
    pipeline.run_stage("S1", *inputs, transport=send)
    [request] = [request_text(row) for row in fake_http.requests if "中層床伏図" in request_text(row)]
    assert all(s in request for s in ("S-01", "S-03", "1階伏図", "3階伏図", "2FL+50", "2SL-30"))
    saved = pipeline.read_json(inputs[-1] / "S1.json")
    [receipt] = [r for r in saved["質問の記録"] if r["指示文"]["型"] == "Q16"]
    # 字面と座標が対応した資料を検証する。欄名や紙面座標の表現には依存しない。
    def carries_position(value, text):
        if isinstance(value, dict):
            fields = value.values()
            if text in fields and any(
                isinstance(field, (tuple, list)) and len(field) == 4
                and all(type(n) in (int, float) for n in field) for field in fields
            ):
                return True
            return any(carries_position(field, text) for field in fields)
        return isinstance(value, list) and any(carries_position(field, text) for field in value)

    assert all(carries_position(receipt["資料"], text) for text in ("2FL+50", "2SL-30"))


@issue(6)
def test_beam_symbol_sends_list_width_and_each_coloured_pair_width(fake_http, send):
    fake_http.replies.append(stream_reply('{"答え":"A","根拠":"引出線"}'))
    mark = {"番号": "mark", "頁番号": 1, "符号": "B1", "bbox_紙pt": [14, 14, 19, 18]}
    options = [span("a", 0, 100, 0, 40), span("b", 0, 100, 50, 95)]
    with port(send) as ai:
        selected, _ = s4_stage.ask_q7(ai.for_stage("S4"), mark, options, [41], 3, lambda p: p)
    assert selected == options[0]
    [request] = fake_http.requests
    shown = request_text(request).split("このJSON Schema", 1)[0]
    assert all(str(width) in shown for width in (40, 41, 45))
    assert "幅" in shown


def ask_beam_end(send):
    job = {"頁番号": 1, "紙面に戻す": lambda p: (p[0] / 20, p[1] / 20),
           "raw": SimpleNamespace(size=(120, 120), words=[])}
    faces = [
        {"番号": "a", "面_mm": [(0, 0), (0, 100)]},
        {"番号": "b", "面_mm": [(50, 0), (50, 100)]},
    ]
    other = {"番号": "c", "面_mm": [(1000, 0), (1000, 100)]}
    with port(send) as ai:
        result = s6_stage._ask_end(
            "beam", job, {"符号": "B1"},
            [[(0, 0), (1000, 0)], [(0, 100), (1000, 100)]],
            faces, 0, other, 100, 1000, ai.for_stage("S6"), [0, 0, 52, 10],
        )
        return result, ai.receipts


@issue(6)
def test_beam_end_sends_length_and_candidate_faces(fake_http, send):
    fake_http.replies.append(stream_reply('{"端":"1","根拠":"端面"}'))
    (selected, _), _ = ask_beam_end(send)
    assert selected["番号"] == "a"
    [request] = fake_http.requests
    shown = request_text(request).split("このJSON Schema", 1)[0]
    assert "1000" in shown and "950" in shown and "端面" in shown


@issue(6)
def test_beam_end_rejects_third_choice_when_only_two_faces_exist(fake_http, send):
    fake_http.replies.extend([
        stream_reply('{"端":"3","根拠":"端面"}'),
        stream_reply('{"端":"不明","根拠":"端面"}'),
    ])
    (selected, _), receipts = ask_beam_end(send)
    assert selected is None
    trials = receipts["Q9-beam-0"]["試行"]
    assert [row["成功"] for row in trials] == [False, True]
    assert len(fake_http.requests) == 2


def joinery_parts():
    crop = {"頁": "p1", "bbox_紙pt": [5, 5, 45, 15]}
    table = [{"記号": "ZZ1", "名称": "特記", "幅_mm": 1000, "高さ_mm": 1000,
              "幅の原文": "1,000", "高さの原文": "1000", "個数": 1, "切り出し": crop}]
    marks = [{"記号": "ZZ1", "壁": "wall-S6-wall", "壁の切り出し": {"頁": 1, "bbox_紙pt": [8, 30, 65, 45]},
              "壁の端からの距離_mm": 500, "床からの開口下端_mm": 0}]
    return table, marks


def joinery_reply(kind, candidates=()):
    return stream_reply(wire_json({
        "種類": kind, "床まで届く": None, "幅": "1,000", "高さ": "1000",
        "記号の頭の字": "ZZ", "根拠": "姿図と名称", "読み方の候補": list(candidates),
    }))


def run_joinery(ai, answers):
    truth, roles, base, sections, raw = symbol_fixture()
    table, marks = joinery_parts()
    wall = {
        "番号": "wall", "状態": "確定", "根拠の位置": {"頁": "S-TEST"},
        "値": {"図": "plan", "床の階": "1階", "種類": "壁", "符号": "W1",
              "独立壁": True, "線の端_mm": [[(0, 0), (3000, 0)], [(0, 200), (3000, 200)]]},
    }
    sections["断面"].append({
        "番号": "wall-section", "状態": "確定",
        "値": {"符号": "W1", "部材の種類": "壁", "断面": {"厚さ": 200}},
    })
    result = s6_stage.run_stage(
        truth, roles, base, sections, {"符号": [wall]}, {}, raw,
        evidence={
            "建具表": table, "平面図の建具": marks,
            "壁の高さ": {"wall": {"下端_mm": 0, "上端_mm": 3000, "上に接する部材": "upper"}},
        },
        judge=ai.for_stage("S6"), answers=answers,
    )
    [ledger] = result["建具"]
    question = next(q for q in result["questions"] if q["番号"] == ledger["問いの番号"])
    [measured] = result["壁"]
    return ledger, question, measured["値"]


@issue(7)
def test_wall_deducts_one_square_metre_per_face_only_after_joinery_confirmation(fake_http, send):
    fake_http.replies.append(joinery_reply("窓"))
    with port(send) as ai:
        ledger, question, before = run_joinery(ai, {})
        confirmed, closed, after = run_joinery(ai, {question["番号"]: {"選んだ": "窓"}})
    assert question["状態"] == "開いている" and closed["状態"] == "閉じた"
    assert len(fake_http.requests) == 1
    assert before["両面の外形の面積_mm2"] == 18_000_000
    assert before["厚さの状態"] == "確定"
    assert before.get("開口の控除_mm2", before.get("開口の控除候補_mm2")) == 0
    assert ledger["状態"] == "仮"
    assert after["開口の控除_mm2"] == 2_000_000
    assert after["開口控除後の両面の面積_mm2"] == 16_000_000
    assert confirmed["出どころ"] == "人"


@issue(8)
def test_joinery_unknown_keeps_two_candidates_and_table_evidence_for_human(fake_http, send):
    choices = ("窓", "ドア・出入口")
    fake_http.replies.append(joinery_reply("不明", choices))
    with port(send) as ai:
        ledger, question, _ = run_joinery(ai, {})
    assert len(fake_http.requests) == 1
    assert question["状態"] == "開いている" and ledger["状態"] == "仮"
    kinds = ai_roles.spec("Q14")["choices"]
    assert set(question["候補"]) & set(kinds) == set(choices)
    material = wire_json(question)
    assert all(value in material for value in ("ZZ1", "1,000", "1000"))
    [trial] = ledger["AI の試行"]
    assert trial["答え"]["種類"] == "不明"
    assert trial["検算"] in (None, "未", "通った")


@issue(9)
def test_hidden_solid_pair_stays_provisional_and_is_sent_to_line_audit(fake_http, send):
    fake_http.replies.append(stream_reply(wire_json({
        "意味": s2_notes.HIDDEN, "2本線": True, "近くの符号": "B5", "根拠": "並んだ線",
    })))
    source = {
        "番号": "pair", "頁": "p1", "種類": "実線", "2本線": True, "文字": ["B5"],
        "理由": "梁符号がリストに無い", "線": [1, 2],
        "範囲_紙pt": [10, 10, 40, 20], "線の端点_紙pt": [[(10, 11), (39, 11)], [(10, 18), (39, 18)]],
    }
    with port(send) as ai:
        result = s2_notes.read_legend([], [source], set(), ai.for_stage("S2"))
    assert len(fake_http.requests) == 1
    assert result["候補"][0]["状態"] == "仮"
    assert result["候補"][0]["リストにある"] is False
    assert [row["仮置き"]["使う段の手"] for row in result["棚"]] == ["8-2"]


@issue(10)
def test_intake_review_keeps_numberless_finding_only_in_original_response(
    tmp_path, fake_http, send,
):
    inputs = intake_snapshot(tmp_path, [1])
    findings = [
        {"行": "行A", "数字": "不明", "合わない相手": "未分類", "理由": "数字なし"},
        {"行": "行B", "数字": "120", "合わない相手": "未分類", "理由": "比較資料なし"},
    ]
    raw = wire_json({"ありえない": findings})
    fake_http.replies.append(stream_reply(raw))
    pipeline.run_stage("S0", *inputs, transport=send)
    saved = pipeline.read_json(inputs[-1] / "S0.json")
    [receipt] = saved["質問の記録"]
    assert receipt["試行"][0]["原文"] == raw
    assert [q["番号"] for q in saved["questions"] if q["入力の型"] == "I6"] == [
        p["問いの番号"] for p in saved["gate"]["審査"]["指摘"] if p["行"] == "行B"
    ]
    assert [p["行"] for p in saved["gate"]["審査"]["指摘"]] == ["行B"]


@issue(10)
def test_review_port_passes_independent_comparison_to_receipt(fake_http, send):
    point = {"行": "row", "数字": "100", "合わない相手": "梁の長さ", "理由": "20 mm を超える差"}
    fact = {**point, "何": "梁の長さ", "計算値": 100, "照合値": 125, "許容差": 20}
    fake_http.replies.append(stream_reply(wire_json({"ありえない": [point]})))
    with port(send) as ai:
        ai.for_stage("S4")({"型": "Q12", "番号": "review", "検算": [fact]})
        [finding] = ai.receipts["review"]["指摘"]
    assert finding["確かめ"] == "通った"
    assert finding["検算"]["照合値"] == 125
    assert not ai.receipts["review"]["人への問い"]


@issue(10)
def test_symbol_review_discards_a_claim_refuted_by_its_own_comparison(fake_http, send):
    point = {"行": "row", "数字": "100", "合わない相手": "梁の長さ", "理由": "20 mm を超える差"}
    fact = {**point, "何": "梁の長さ", "計算値": 100, "照合値": 115, "許容差": 20}
    fake_http.replies.append(stream_reply(wire_json({"ありえない": [point]})))
    with port(send) as ai:
        review, questions, _ = s4_stage._review(ai.for_stage("S4"), [], {}, [fact], {})
    assert len(fake_http.requests) == 1
    assert not questions
    assert not any(row["確かめ"] == "通った" for row in review["値"])


@pytest.mark.parametrize(("stage", "qid", "field", "material"), [
    ("S3", "Q6", "既定", {"資料": {"頁": "p1", "原文": "注記", "範囲_紙pt": [1, 1, 10, 10]}}),
    ("S0", "Q12", "ありえない", {"表": [], "門の数": {}}),
])
@issue(11)
def test_provider_accepts_legacy_empty_list_in_one_send(fake_http, send, stage, qid, field, material):
    raw = wire_json({field: [], "状態": "不明"})
    fake_http.replies.extend(stream_reply(raw) for _ in range(2))
    with port(send) as ai:
        answer = ai.for_stage(stage)({"番号": "list", "型": qid, **material})
        saved = ai.receipts["list"]
    schema = fake_http.requests[0]["output_config"]["format"]["schema"]
    assert set(schema["required"]) == set(schema["properties"]) == {field}
    assert field in answer and answer[field] == [] and "失敗" not in answer
    assert len(fake_http.requests) == 1
    assert saved["試行"][0]["原文"] == raw
    assert saved["人への問い"] == []


@pytest.mark.parametrize("raw", [
    pytest.param("{broken", id="broken-json"),
    pytest.param("{}", id="missing-required"),
    pytest.param('{"ありえない": [], "余分": true}', id="extra-field"),
])
def test_provider_rejects_invalid_answers_after_two_sends(fake_http, send, raw):
    fake_http.replies.extend(stream_reply(raw) for _ in range(2))
    with port(send) as ai:
        answer = ai.for_stage("S0")({"番号": "review", "型": "Q12", "表": []})
        saved = ai.receipts["review"]
    assert len(fake_http.requests) == 2
    assert "失敗" in answer and saved["記録"]["状態"] == "不明"


@pytest.mark.parametrize("raw", [
    pytest.param("{broken", id="broken-json"),
    pytest.param("{}", id="missing-required"),
    pytest.param('{"ありえない": [], "余分": true}', id="extra-field"),
])
@issue(11)
def test_provider_keeps_raw_text_for_each_rejected_answer(fake_http, send, raw):
    fake_http.replies.extend(stream_reply(raw) for _ in range(2))
    with port(send) as ai:
        ai.for_stage("S0")({"番号": "review", "型": "Q12", "表": []})
        saved = ai.receipts["review"]
    assert [row["原文"] for row in saved["試行"]] == [raw, raw]
