"""ベンチマークの計測対象がパイプラインの実体とズレていないことを固定する（段階2-4）

なぜ要るか:
    scripts/benchmark_strict_calc.py は「本物のパイプラインを回して段階ごとの秒数を測る」
    ために SpatialCalculationServiceV2 のメソッドを計測用に包む。包む対象の名前が
    サービス側の改名で消えると、**計測だけが静かにゼロ秒になる**（合計は出るのに
    内訳が全部 0 秒＝どこが重いか分からない状態のまま数字を信じてしまう）。
    ここで名前の存在と、包んだ後に必ず元へ戻ることを固定する。

DB を使わないテスト（純粋に属性とラッパの検証のみ）。
"""
import asyncio
import inspect

from scripts.benchmark_strict_calc import STAGES, StageTimer, aggregate_runs
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


def test_全ての計測対象がサービスに存在し非同期関数である():
    """STAGES の名前がサービス側に無ければベンチの内訳は無意味になる"""
    for name, label in STAGES:
        fn = getattr(SpatialCalculationServiceV2, name, None)
        assert fn is not None, f"{name} が SpatialCalculationServiceV2 に無い（{label}）"
        assert inspect.iscoroutinefunction(fn), f"{name} が async でない（{label}）"


def test_計測対象は本番タスクが通る経路に含まれる():
    """本番の積算タスクは run_optimized_pipeline を呼ぶ。
    そこから呼ばれない段階を測っても「全体の内訳」にならないため、
    パイプライン本体のソースに名前が現れることを確認する。
    （compute_formwork_breakdown は calculate_formwork_areas 経由で呼ばれる）"""
    src = inspect.getsource(SpatialCalculationServiceV2.run_optimized_pipeline)
    nested = inspect.getsource(SpatialCalculationServiceV2.calculate_formwork_areas)
    # 体積の照合は、照合と失敗の記録をまとめた部品の中で呼ぶ（2026-11-15・取込・別の経路と同じ部品）
    assert "verify_or_record_failure" in src
    nested += inspect.getsource(SpatialCalculationServiceV2.verify_or_record_failure)
    for name, label in STAGES:
        assert name in src or name in nested, (
            f"{name}（{label}）が run_optimized_pipeline / calculate_formwork_areas から"
            "呼ばれていない。ベンチの段階定義が本番経路とズレている"
        )


def test_計測ラッパは秒数を積み上げ元のメソッドへ必ず戻す():
    """包んだまま戻し忘れると、以降の同一プロセス内の呼び出しが計測器を通り続ける"""
    class Dummy:
        @staticmethod
        async def stage_a(value):
            await asyncio.sleep(0.01)
            return value * 2

    original = Dummy.stage_a
    stages = (("stage_a", "テスト段階"),)

    with StageTimer(Dummy, stages) as timer:
        assert asyncio.run(Dummy.stage_a(3)) == 6
        assert asyncio.run(Dummy.stage_a(4)) == 8

    assert timer.calls["stage_a"] == 2
    assert timer.elapsed["stage_a"] >= 0.02
    assert Dummy.stage_a is original


def _run(total, contact):
    return {"floors": 1, "members": 157, "total_seconds": total,
            "face_contacts": {"seconds": contact, "contact_pairs": 2244, "rows": 2404,
                              "faces": 721, "undetermined": 0, "ms_per_pair": 0.0},
            "adopted_total": 3460.96}


def test_繰り返し計測は中央値に畳まれ幅が残る():
    """線形判定は基準（1階）の秒数で決まる。実測で同じデータが ±25% 動くため、
    速い側の外れ値がそのまま基準になると判定が反転する"""
    agg = aggregate_runs([_run(61.6, 48.5), _run(72.3, 63.2), _run(69.1, 55.3)])

    assert agg["total_seconds"] == 69.1           # 61.6 でも 72.3 でもなく中央値
    assert agg["face_contacts"]["seconds"] == 55.3
    assert agg["run_count"] == 3
    spread = agg["samples"]["total_seconds"]
    assert spread["min"] == 61.6 and spread["max"] == 72.3
    assert spread["runs"] == [61.6, 72.3, 69.1]   # 生の実測値を捨てない


def test_畳んでも元の実測値を書き換えない():
    """中央値の書き戻しが1回目の実測値を潰すと、後から生データを見直せなくなる"""
    runs = [_run(61.6, 48.5), _run(72.3, 63.2), _run(69.1, 55.3)]
    aggregate_runs(runs)

    assert runs[0]["total_seconds"] == 61.6
    assert runs[0]["face_contacts"]["seconds"] == 48.5


def test_1回だけの計測でも壊れずその回の値を返す():
    agg = aggregate_runs([_run(61.6, 48.5)])
    assert agg["total_seconds"] == 61.6
    assert agg["run_count"] == 1


def test_probe_onlyは全体秒が無くても畳める():
    """--probe-only は積算を回さないので total_seconds が存在しない"""
    runs = []
    for contact in (48.5, 63.2, 55.3):
        r = _run(0.0, contact)
        del r["total_seconds"]
        runs.append(r)

    agg = aggregate_runs(runs)
    assert "total_seconds" not in agg
    assert agg["face_contacts"]["seconds"] == 55.3


def test_存在しない段階名は起動時に落ちる():
    """名前を間違えたまま黙って0秒を報告しないこと"""
    class Dummy:
        pass

    try:
        with StageTimer(Dummy, (("no_such_stage", "存在しない"),)):
            pass
    except AttributeError as e:
        assert "no_such_stage" in str(e)
    else:
        raise AssertionError("存在しない段階名なのに例外が出なかった")


# ---------------------------------------------------------------------------
# 2026-08-02 敵対検証で見つかった穴の回帰（是正後の不変条件を固定する）
# ---------------------------------------------------------------------------

def _run_full(total, pipeline, estimation, contact, stage_a, adopted=3460.96):
    """段階内訳まで含む1回ぶんの計測結果（--repeat の集約対象すべてを持つ）"""
    return {
        "floors": 1, "members": 157,
        "total_seconds": total,
        "pipeline_seconds": pipeline,
        "estimation_seconds": estimation,
        "stages": {
            "generate_solids": {"label": "ソリッド再生成", "seconds": stage_a, "calls": 1},
            "calculate_formwork_areas": {"label": "型枠面積", "seconds": pipeline - stage_a,
                                         "calls": 1},
        },
        "face_contacts": {"seconds": contact, "contact_pairs": 2000, "rows": 2404,
                          "faces": 721, "undetermined": 0,
                          "ms_per_pair": contact / 2000 * 1000},
        "adopted_total": adopted,
        "estimation_total_formwork": 3460.96,
    }


def test_内訳の秒数も中央値に畳まれる():
    """全体秒だけを中央値にすると「合計＝内訳の和」が静かに破れる

    旧実装は total_seconds と face_contacts.seconds の2つだけを畳み、
    pipeline_seconds / estimation_seconds / stages[*].seconds は1回目のまま
    残していた。表とJSONで「全体秒は中央値・内訳は1回目」が混ざる。
    """
    runs = [
        _run_full(61.6, 50.0, 11.6, 48.5, 20.0),
        _run_full(72.3, 60.0, 12.3, 63.2, 30.0),
        _run_full(69.1, 57.0, 12.1, 55.3, 25.0),
    ]
    agg = aggregate_runs(runs)

    assert agg["total_seconds"] == 69.1
    assert agg["pipeline_seconds"] == 57.0
    assert agg["estimation_seconds"] == 12.1
    assert agg["stages"]["generate_solids"]["seconds"] == 25.0
    # 30.0 / 30.0 / 32.0 の中央値。1回目(30.0)と一致するのは偶然なので、
    # generate_solids 側（20/30/25 → 25.0＝1回目と違う）で「畳んでいる」ことが分かる
    assert agg["stages"]["calculate_formwork_areas"]["seconds"] == 30.0


def test_1回あたりの単価は畳んだ秒数から計算し直される():
    """ms_per_pair だけ1回目の値が残ると、秒数と単価が食い違う"""
    runs = [
        _run_full(61.6, 50.0, 11.6, 48.5, 20.0),
        _run_full(72.3, 60.0, 12.3, 63.2, 30.0),
        _run_full(69.1, 57.0, 12.1, 55.3, 25.0),
    ]
    agg = aggregate_runs(runs)
    fc = agg["face_contacts"]
    assert fc["seconds"] == 55.3
    assert abs(fc["ms_per_pair"] - 55.3 / 2000 * 1000) < 1e-9


def test_数量が回ごとに違ったら警告として残す():
    """繰り返し計測で採用値が動いたら黙って捨てない（数量の再現性が生命線）"""
    runs = [
        _run_full(61.6, 50.0, 11.6, 48.5, 20.0, adopted=3460.96),
        _run_full(69.1, 57.0, 12.1, 55.3, 25.0, adopted=9999.0),
    ]
    agg = aggregate_runs(runs)
    assert agg.get("warnings"), "採用値が実行ごとに変わったのに警告が出ていない"
    assert any("adopted_total" in w for w in agg["warnings"])


def test_数量が同じなら警告は出ない():
    runs = [_run_full(61.6, 50.0, 11.6, 48.5, 20.0),
            _run_full(69.1, 57.0, 12.1, 55.3, 25.0)]
    assert "warnings" not in aggregate_runs(runs)


def test_差し替えの途中で失敗しても元のメソッドへ戻す():
    """__enter__ が例外を出すと with 文は __exit__ を呼ばない。

    自分で戻さないと、それ以前に差し替えたメソッドが計測ラッパのまま
    プロセスに残り、以降の呼び出し（同一 pytest プロセスの後続テスト等）が
    計測器越しに動く。
    """
    class Dummy:
        @staticmethod
        async def ok_stage():
            return "本物"

    original = Dummy.ok_stage
    try:
        with StageTimer(Dummy, (("ok_stage", "有効"), ("no_such_stage", "存在しない"))):
            pass
    except AttributeError:
        pass
    else:
        raise AssertionError("存在しない段階名なのに例外が出なかった")

    assert Dummy.ok_stage is original, \
        "差し替えたメソッドが計測ラッパのまま残っている（元へ戻していない）"
    assert asyncio.run(Dummy.ok_stage()) == "本物"


def test_ベンチは基準プロジェクトを破壊モードで測らせない():
    """基準プロジェクトは回帰比較の土台。数量を上書きするモードでは弾く"""
    import pytest

    from scripts.benchmark_strict_calc import BASELINE_PROJECT_ID, main

    with pytest.raises(SystemExit):
        asyncio.run(_call_main(main, ["--project", str(BASELINE_PROJECT_ID)]))


async def _call_main(main, argv):
    import sys
    saved = sys.argv
    sys.argv = ["benchmark_strict_calc.py", *argv]
    try:
        return await main()
    finally:
        sys.argv = saved
