"""反映 1 回目（統合の枝）の帳票の確かめ（2026-11-14）。公開環境の写しの隔離環境で、数えすぎの恐れの側の欄がある案件の
Excel と PDF を製品の API から実際に出し、文を読む。`run_condition1.py up <版>` と `watch` の後・`down` の前に流す。

確かめる事（案件ごと）:
- 数えすぎの欄がある案件: Excel と PDF の両方に「数えすぎの恐れ」の行と、未確定の文の数えすぎの句がある
- 底盤の候補の量が 1 枚も分からない案件: 量を「約0〜0㎡」と出さず「量は不明」と出す（2026-11-14 レビューの指摘 1）
- 承認済みの案件: 未確定の文も未回答の前提も出さない（写しに承認済みの案件が無ければ「無し」と残す）
帳票の中身は製品のイメージの中の openpyxl・pypdf で読む（網なし・読み取り専用）。帳票と読んだ文は非公開の置き場にだけ置き、
この道具の結果（案件の番号の頭 8 文字・合否・件数）だけを標準出力に出す。

使い方: FWC1_* を run_live_watch.sh と同じにして `python3 export_check.py <版>`。保存した文で判定だけをやり直す時は
`python3 export_check.py recheck <版>`（2026-11-14 の初回は判定の作りが製品の書き方と合わず、帳票は正しいのに落ちた）
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("engine", HERE.parent / "completion-condition-1" / "run_condition1.py")
assert _spec is not None and _spec.loader is not None
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

READ_FILES = r'''
import json, sys
from openpyxl import load_workbook
from pypdf import PdfReader
out = {}
for name in sys.argv[1:]:
    path = "/data/" + name
    if name.endswith(".xlsx"):
        out[name] = [" | ".join("" if c is None else str(c) for c in row)
                     for sheet in load_workbook(path, data_only=True).worksheets
                     for row in sheet.iter_rows(values_only=True) if any(c is not None for c in row)]
    else:
        out[name] = [line for page in PdfReader(path).pages for line in (page.extract_text() or "").splitlines()
                     if line.strip()]
print(json.dumps(out, ensure_ascii=False))
'''


def judge(contents, approved, unknown_only):
    """帳票の文の判定。PDF は行が途中で折り返されるので、行をつないでから探す。Excel は 1 行が 1 つの表の行（升目を「 | 」でつなぐ）。
    製品の書き方（2026-11-14 の初回の流しで読んだ物）:
    - 未確定の文: 「未確定：…・数えすぎの恐れ 約0〜97㎡…（別紙「見張り」）」か、量が分からなければ「…・量の分からない底盤の候補 5枚…」
    - 見張りの別紙: PDF は「数えすぎの恐れ：<題>（<量>…）未回答。…」、Excel の見張りの表は「数えすぎの恐れの側 | <題> |  | 未回答 | <量> | …」
    - 積算の扱いの注記: 「未回答の前提（数えすぎの恐れの側）：…」"""
    import re

    checks = {}
    for name, lines in contents.items():
        pdf = name.endswith(".pdf")
        kind = "pdf" if pdf else "excel"
        flat = "".join(lines) if pdf else "\n".join(lines)
        notices = re.findall(r"未確定：(.*?)（別紙「見張り」）", flat)
        if pdf:
            rows = re.findall(r"数えすぎの恐れ：.*?）未回答", flat)   # 題の「（底面の扱いが未回答）」で切らない
        else:
            rows = [line for line in lines if line.startswith("数えすぎの恐れの側 |")]
        if approved:
            checks[f"{kind}_no_unconfirmed_notice"] = not notices
            checks[f"{kind}_no_overcount_premise"] = "未回答の前提（数えすぎの恐れの側）" not in flat and not rows
            continue
        checks[f"{kind}_overcount_row"] = bool(rows)
        checks[f"{kind}_notice_has_overcount"] = bool(notices) and all(
            "数えすぎの恐れ" in n or "量の分からない底盤の候補" in n for n in notices)
        checks[f"{kind}_premise_note"] = "未回答の前提（数えすぎの恐れの側）" in flat
        if unknown_only:
            zero = "約0〜0㎡" in flat or any("| 0〜0 |" in row for row in rows)
            unknown = any("量は不明" in row for row in rows) if pdf else any("| 未回答 | 不明 |" in row for row in rows)
            checks[f"{kind}_unknown_is_not_zero"] = (not zero) and unknown
    return checks


def recheck(label):
    """保存した帳票の文（非公開の置き場）で判定だけをやり直す（隔離環境を立て直さない）"""
    out = E.PRIVATE / f"exports-{label}"
    result = json.loads((out / "export-check.json").read_text())
    for short, item in result["projects"].items():
        contents = json.loads((out / f"{short}-text.json").read_text())
        item["checks"] = judge(contents, item["approved"], bool(item["unknown_only"]))
        item["passed"] = bool(item["checks"]) and all(item["checks"].values()) and all(
            f["status"] == 200 for f in item["files"].values())
        print(short, "合否", item["passed"], item["checks"], flush=True)
    result["rechecked_at_utc"] = E.now()
    result["passed"] = all(i["passed"] for i in result["projects"].values()) and bool(result["projects"])
    E.write_private(out / "export-check.json", result)
    return finish(label, result)


def finish(label, result):
    summary = {k: result.get(k) for k in ("commit", "approved_projects", "passed", "started_at_utc", "finished_at_utc",
                                          "rechecked_at_utc") if result.get(k) is not None}
    summary["projects"] = {k: {"passed": v["passed"], "overcount_items": v["overcount_items"],
                               "unknown_only": len(v["unknown_only"]), "approved": v["approved"],
                               "checks": v["checks"]}
                           for k, v in result["projects"].items()}
    (HERE / f"export-check-{label}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


def main(label):
    state = E.load_state()
    E.guard()
    out = E.PRIVATE / f"exports-{label}"
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    pids = E.psql("select id::text from projects where organization_id is not null order by 1").splitlines()
    code = E.TOKEN_CODE.replace("PROJECT_IDS", json.dumps(pids))
    auth = json.loads(E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # メモリにだけ置く
    url = state["api_url"]
    result = {"commit": state["commit"], "started_at_utc": E.now(), "projects": {}, "approved_projects": 0}
    for pid in pids:
        token = tokens[auth["project_org"][pid]]
        approved = E.psql(f"select coalesce(settings->>'status', '') = 'approved' from projects where id = '{pid}'") == "t"
        status, body = E.call(url, token, "GET", f"/api/projects/{pid}/watch", timeout=900)
        assert status == 200, body[:300]
        over = (json.loads(body).get("overcount") or {}).get("items") or []
        result["approved_projects"] += int(approved)
        if not over and not approved:
            continue
        files = {f"{pid[:8]}.xlsx": f"/api/projects/{pid}/export/excel", f"{pid[:8]}.pdf": f"/api/projects/{pid}/export/pdf"}
        item = {"approved": approved, "overcount_items": len(over),
                "unknown_only": [i["kind"] for i in over if i.get("over_high_m2") is None], "files": {}}
        for name, path in files.items():
            code_, payload = E.call(url, token, "GET", path, timeout=900)
            item["files"][name] = {"status": code_, "bytes": len(payload)}
            if code_ == 200:
                target = out / name
                target.write_bytes(payload)
                target.chmod(0o600)
        names = [n for n, f in item["files"].items() if f["status"] == 200]
        text = subprocess.run(
            ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp",
             "-v", f"{out}:/data:ro", "-i", "--entrypoint", "python", E.IMAGE, "-", *names],
            input=READ_FILES, capture_output=True, text=True, check=True).stdout
        contents = json.loads(text.splitlines()[-1])
        (out / f"{pid[:8]}-text.json").write_text(json.dumps(contents, ensure_ascii=False, indent=1))
        (out / f"{pid[:8]}-text.json").chmod(0o600)
        checks = judge(contents, approved, bool(item["unknown_only"]))
        item["files_read"] = sorted(contents)
        item["checks"] = checks
        item["passed"] = bool(checks) and all(checks.values()) and len(names) == len(files)
        result["projects"][pid[:8]] = item
        print(pid[:8], "数えすぎの欄", len(over), "承認済み" if approved else "", "合否", item["passed"], checks, flush=True)
    result["finished_at_utc"] = E.now()
    result["passed"] = all(i["passed"] for i in result["projects"].values()) and bool(result["projects"])
    E.write_private(out / "export-check.json", result)
    return finish(label, result)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "recheck":
        sys.exit(recheck(sys.argv[2]))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "check"))
