"""保存した前段から検算・質問・帳票の通常入口をつなぐ。"""

import hashlib
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from src.services.harness_v2 import gates, pipeline, pipeline_s8, pipeline_s11, s0_intake


def test_saved_stages_through_both_report_editions(tmp_path):
    # 部材を置かない合成の受付。未計算のまま仮帳票を発行できることも調べる。
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"synthetic drawing")
    fingerprint = hashlib.sha256(pdf.read_bytes()).hexdigest()
    pipeline_s8._bind_provider(tmp_path, "normal", None, {})
    truth = s0_intake.save_truth({"source_sha256": fingerprint, "pages": []}, tmp_path)
    for stage in pipeline.STAGES[:9]:
        previous = {"records": [], "questions": [], "gate": {"門": gates.GO}, "原本の指紋": fingerprint}
        if stage == "S0":
            previous["受付の写し"] = Path(truth["path"]).name
        pipeline.save_json(tmp_path / f"{stage}.json", previous)

    for stage in ("S9", "S10", "S11"):
        result = pipeline_s11.measure_stage(stage, pdf, tmp_path)
        assert result["門"] != gates.STOP
        assert result["代役への呼び出し"]["Q12"] >= 1
        saved = pipeline.read_json(tmp_path / f"{stage}.json")
        assert saved["審査"]["AI の答え"]["ありえない"] == []
        assert saved["審査"]["出どころ"] == "AI:Q12"
        assert result["内訳"]["Q12"]["段の記録に入った答え"] == 1
        assert not result["原図を切り出した呼び出し"]

    check = result["帳票の検証"]
    assert check["状態"] == "発行確認"
    assert set(check["帳票"]) == {"社内向け", "提出用"}
    for report in check["帳票"].values():
        assert report["Excel"]["明細行数"] == 0
        assert report["PDF"]["頁数"] >= 1
        assert report["PDF"]["仮の印を確認した頁数"] == report["PDF"]["頁数"]
    assert check["合計の照合"] == {"㎡": "未計算", "m³": "未計算"}

    damaged = tmp_path / "damaged"
    shutil.copytree(tmp_path / "S11-帳票", damaged / "S11-帳票")
    (damaged / "S11-帳票" / "S11-提出用.pdf").write_bytes(b"broken")
    with pytest.raises(ValueError, match="提出用.*PDF"):
        pipeline_s11.inspect_reports(damaged, result)


def test_withheld_report_cannot_reuse_old_files(tmp_path):
    result = {"門": gates.STOP, "計算と帳票の測定": {"帳票のファイル": {}, "帳票の発行行": 0}}
    assert pipeline_s11.inspect_reports(tmp_path, result) == {"状態": "発行保留", "帳票": {}}
    folder = tmp_path / "S11-帳票"
    folder.mkdir()
    (folder / "S11-社内向け.xlsx").touch()
    with pytest.raises(ValueError, match="発行保留"):
        pipeline_s11.inspect_reports(tmp_path, result)


def test_partial_manifest_does_not_count_as_report_issue(tmp_path):
    result = {"門": gates.PROVISIONAL, "計算と帳票の測定": {
        "帳票のファイル": {"社内向け": {"Excel": "S11-社内向け.xlsx"}}, "帳票の発行行": 0,
    }}
    with pytest.raises(ValueError, match="二種類"):
        pipeline_s11.inspect_reports(tmp_path, result)


def test_totals_and_provisional_marks_in_actual_exports(tmp_path):
    from src.services.harness_v2 import s11_reports, s11_stage

    source = s0_intake.make_record("item", "柱", {}, "仮", "線", [], "合成")
    quantity = {**source, "番号": "amount", "値": {
        "部材の記録": "item", "符号": "C1", "種類": "柱", "㎡": 1.25, "m³": 0.0,
    }}
    models = s11_reports.format_reports([quantity], [source])
    models["社内向け"].update(段ごとの門の数=[], 質問と答え=[], 参考=[])
    folder = tmp_path / "S11-帳票"
    files = s11_stage._write_reports(models, folder)
    measurement = {"門": gates.PROVISIONAL, "計算と帳票の測定": {
        "帳票のファイル": files, "帳票の発行行": 1, "測定": {"仮": 1},
    }}
    checked = pipeline_s11.inspect_reports(tmp_path, measurement)
    assert checked["合計の照合"] == {"㎡": "一致", "m³": "一致"}

    changed = {**quantity, "値": {**quantity["値"], "㎡": 2.5}}
    replacement = s11_reports.format_reports([changed], [source])["提出用"]
    other = tmp_path / "different"
    shutil.copytree(folder, other / "S11-帳票")
    s11_stage._write_reports({"提出用": replacement}, other / "S11-帳票")
    with pytest.raises(ValueError, match="社内向けと提出用.*合計"):
        pipeline_s11.inspect_reports(other, measurement)

    path = folder / files["提出用"]["Excel"]
    book = load_workbook(path)
    book["Summary"]["B2"] = 99
    book.save(path)
    with pytest.raises(ValueError, match="合計"):
        pipeline_s11.inspect_reports(tmp_path, measurement)
    book["Summary"]["B2"] = 1.25
    book.save(path)
    book.close()

    path = folder / files["提出用"]["PDF"]
    extra = tmp_path / "missing-notice.pdf"
    pdf = canvas.Canvas(str(extra))
    pdf.drawString(50, 600, "appendix without provisional mark")
    pdf.save()
    writer = PdfWriter()
    writer.append(PdfReader(path))
    writer.append(PdfReader(extra))
    writer.write(path)
    writer.close()
    with pytest.raises(ValueError, match="提出用.*2 頁.*印"):
        pipeline_s11.inspect_reports(tmp_path, measurement)


@pytest.mark.parametrize("stage", ("S10", "S11"))
def test_late_stage_releases_intake_geometry_until_native_replay(tmp_path, monkeypatch, stage):
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"synthetic plan")
    fingerprint = hashlib.sha256(pdf.read_bytes()).hexdigest()
    original = {"source_sha256": fingerprint, "pages": [
        {"page": 1, "size_pt": [200, 400], "線": [[1, 2], [3, 4]]},
    ]}
    path = Path(s0_intake.save_truth(original, tmp_path)["path"])
    for name in pipeline.STAGES[:pipeline.STAGES.index(stage)]:
        saved = {"原本の指紋": fingerprint, "records": [], "questions": [], "gate": {"門": gates.GO}}
        if name == "S0":
            saved["受付の写し"] = path.name
        pipeline.save_json(tmp_path / f"{name}.json", saved)

    checked = []

    class Complete(Exception):
        pass

    actual_execute = pipeline._execute

    def inspect(name, truth, *args, **options):
        assert truth is None, "全受付図形を保ったまま質問・帳票を組んでいる"
        # 計算中に保管先が差し替わっても、再読は入口で照合した同じ写しで行う。
        path.write_bytes(b"unrelated replacement")
        return actual_execute(name, truth, *args, **options)

    def check_replay(name, history, previous, answers, **options):
        assert options["truth"] == original
        assert options["ai"].sizes == {1: (200, 400)}
        checked.append(name)
        raise Complete

    def recheck(before, previous, answers, run):
        return run("S6", {}, {}, {})

    def ask(*args, **options):
        return options["replay"]({}, {}, {}, {})

    def replay(before, plan, question, response, book, run, *options):
        return run("S6", {}, {}, {})

    monkeypatch.setattr(pipeline, "_execute", inspect)
    monkeypatch.setattr(pipeline, "_report_corrections", recheck)
    monkeypatch.setattr(pipeline.s10, "run_stage", ask)
    monkeypatch.setattr(pipeline.pipeline_replay, "apply_question", replay)
    monkeypatch.setattr(pipeline, "_saved_stage_execution", check_replay)
    with pytest.raises(Complete):
        pipeline.run_stage(stage, pdf, None, tmp_path)
    assert checked == ["S6"]
