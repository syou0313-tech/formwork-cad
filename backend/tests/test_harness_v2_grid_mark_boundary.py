"""伏図の切り出しの境目にある通り芯の丸を、元の頁の曲線で確認する。"""
from src.services.harness_v2 import s0_intake, s3_stage, s4_stage


def test_clipped_circle_excludes_only_its_grid_label_in_sections_and_marks():
    raw = s0_intake.PageRaw(page=1, size=(100, 100))
    raw.words = [{"text": "YA28", "bbox": [19, y - 1, 21, y + 1], "dir": "h"}
                 for y in (10, 50)]
    raw.words.append({"text": "YA28", "bbox": [39, 9, 41, 11], "dir": "h"})
    ends = [(20, 7), (23, 10), (20, 13), (17, 10)]
    raw.curves = [(a, a, b, b, 0.2, False, "black")
                  for a, b in zip(ends, ends[1:] + ends[:1])]
    # 同じ名前で図の境目に丸があっても、対応する芯を通らない位置は残す。
    raw.curves += [((a[0] + 20, a[1]), (a[0] + 20, a[1]), (b[0] + 20, b[1]),
                    (b[0] + 20, b[1]), 0.2, False, "black")
                   for a, b in zip(ends, ends[1:] + ends[:1])]
    fig = {"number": "plan", "bbox_pt": [0, 10, 100, 90], "data": {"grid_marks": []}}
    truth = {"source_sha256": "fixture", "pages": [{"page": 1, "figures": [fig]}]}
    floors = [{"床の階": "2階", "支える柱": "1階"}]
    role = {"読む": True, "役目": "床伏図・梁伏図", "階の対応": floors, "記録番号": "role"}
    placement = {**role, "縮尺_mm_per_紙pt": 10, "通り芯_mm": {"X": {"YA28": 200, "YA29": 400}, "Y": {"XA28": 500, "XA29": 600}},
                 "建物の座標": {"軸": {axis: {"向き": 1, "ずらし_mm": 0, "図の向き": axis.lower()}
                                      for axis in ("X", "Y")}}}
    base = {"図の役目": {"plan": role}, "図の土台": {"渡す図": {"plan": placement}}}
    roles = {"pages": [{"page": 1, "役目": role["役目"]}]}
    evidence = []
    observations, _ = s3_stage._plan_records(truth, roles, base, {1: raw}, {}, grid_records=evidence)
    assert [r["原文の位置"] for r in observations] == [1, 2]
    assert [r["値"]["範囲_紙pt"] for r in evidence] == [[17, 7, 23, 13]]
    jobs, _, _, _ = s4_stage._plans(truth, roles, base, {1: raw}, {})
    assert [w["番号"] for w in jobs[0]["図別"][0]["字"]] == [
        "S4-plan-2階-word-2-YA28", "S4-plan-2階-word-3-YA28",
    ]
