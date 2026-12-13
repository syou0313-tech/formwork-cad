"""中断した流し直しの画面表示と再試行の受付条件が一致すること。"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.api.reading_v2_view import _rerun_body
from src.services.harness_v2 import rerun


@pytest.mark.parametrize("began", [False, True])
@pytest.mark.parametrize("expired", [False, True])
def test_rerun_view_and_worker_use_the_same_deadline(tmp_path, began, expired):
    now = datetime.now(timezone.utc)
    limit = rerun.STALE if began else rerun.QUEUE_STALE
    stamp = (now - limit + timedelta(minutes=-1 if expired else 1)).isoformat()
    state = {"状態": rerun.RUNNING, "回": "first", "流す段": "S5",
             "始めた時刻": (now - timedelta(days=1)).isoformat() if began else stamp,
             "処理を始めた時刻": stamp if began else None}
    result = {rerun.KEY: state, "view_answers": [{"番号": "q"}],
              rerun.SOURCE_KEY: {"通しの出力先": str(tmp_path), "再生元": str(tmp_path)}}
    before = deepcopy(result)
    body = _rerun_body(SimpleNamespace(result=result))
    shown = body[rerun.KEY]
    assert body[rerun.SOURCE_KEY]["使える"]
    assert shown["回"] == "first" and shown["流す段"] == "S5"
    if expired:
        assert shown["状態"] == rerun.FAILED and "もう一度" in shown["理由"]
        assert not rerun.is_running(result)
    else:
        assert shown == state and rerun.is_running(result)
    assert (rerun.mark_started(result, "first") is None) == (expired or began)
    assert result == before


@pytest.mark.parametrize("status", [rerun.DONE, rerun.FAILED])
def test_old_terminal_state_preserves_its_outcome(status):
    state = {"状態": status, "回": "past", "始めた時刻": "2000-01-01T00:00:00+00:00", "理由": "元の理由"}
    assert _rerun_body(SimpleNamespace(result={rerun.KEY: state}))[rerun.KEY] == state
