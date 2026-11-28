"""Read-only pytest observer, loaded explicitly; never changes fixtures or order."""
import json
import os
import time
from pathlib import Path

import pytest
from _pytest.junitxml import bin_xml_escape, mangle_test_address

_started = time.monotonic()
_collected = []
_reports = []
_collection_errors = []


def pytest_collection_finish(session):
    for item in session.items:
        names = mangle_test_address(item.nodeid)
        _collected.append({"nodeid": item.nodeid, "file": item.nodeid.split("::", 1)[0],
                           "identity": bin_xml_escape(".".join(names[:-1])) + "::" + bin_xml_escape(names[-1])})


def pytest_collectreport(report):
    if report.failed:
        _collection_errors.append(report.nodeid)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    result = yield
    report = result.get_result()
    _reports.append({"nodeid": report.nodeid, "when": report.when,
                     "outcome": report.outcome, "wasxfail": hasattr(report, "wasxfail"),
                     "seconds": report.duration})


def pytest_sessionfinish(session, exitstatus):
    Path(os.environ["FW_GROUP_EVIDENCE"]).write_text(json.dumps({
        "collected": _collected, "reports": _reports, "collection_errors": _collection_errors,
        "exit_code": int(exitstatus), "seconds": time.monotonic() - _started,
        "pytest_version": pytest.__version__,
    }, ensure_ascii=False, indent=2) + "\n")
