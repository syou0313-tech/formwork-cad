#!/usr/bin/env python3
"""合成した部材について、隔離環境の通常の再計算と保存された根拠を記録する。"""
import argparse
import csv
import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
from urllib import request
from uuid import UUID


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def member(kind, name, width, depth, height, x, y, z, **extra):
    return dict(type=kind, name=name, width=width, depth=depth, height=height,
                pos_x=x, pos_y=y, pos_z=z, **extra)


COLUMN = member("COL", "C", .5, .5, 3, 0, 0, 1.5)


class Audit:
    def __init__(self, iso, oracle, record):
        self.iso = iso
        self.oracle = oracle
        self.record = record
        credentials = json.loads(iso.credentials_path().read_text())
        self.state = iso.load_state()
        assert credentials["stack_id"] == self.state["stack_id"]
        self.api = oracle.Api(credentials["base"])
        login = self.api.must("POST", "/api/auth/login", {
            "email": credentials["email"], "password": credentials["password"]})
        self.api.token = login.get("access_token")

    def scene(self, label, members):
        pid = self.api.must("POST", "/api/projects", {"name": f"synthetic-audit-{label}"})["id"]
        floors = self.api.must("GET", f"/api/projects/{pid}")["floors"]
        floor = next(f["id"] for f in floors if f["name"] == "1F" and f["elevation"] == 0)
        ids = {m["name"]: self.api.must("POST", f"/api/floors/{floor}/members", m)["id"]
               for m in members}
        return pid, floor, ids

    def reasons(self, project, ids):
        names = {str(UUID(value)): key for key, value in ids.items()}
        sql = f"""
            SELECT coalesce(json_agg(row_to_json(latest)), '[]'::json)
            FROM (
                SELECT DISTINCT ON (member_id, calculation_type)
                    member_id, calculation_type, created_at, reasoning,
                    input_values->'contacts' AS contacts
                FROM calculation_reasons
                WHERE project_id = '{UUID(project)}'
                ORDER BY member_id, calculation_type, created_at DESC, id DESC
            ) latest
        """
        rows = json.loads(self.iso.sh(["docker", "exec", self.state["names"]["db"], "psql",
                                      "-U", "postgres", "-d", self.iso.DB_NAME, "-Atc", sql]))
        for row in rows:
            row["member"] = names.get(row.pop("member_id"))
            for contact in row["contacts"] or []:
                contact["other_name"] = names.get(contact.get("other_id"))
        return rows

    def run(self, label, pid, ids):
        before = {(r["member"], r["calculation_type"]): r["created_at"]
                  for r in self.reasons(pid, ids)}
        seconds = self.oracle.recalculate(self.api, pid)
        report = self.api.must("GET", f"/api/projects/{pid}/calculation")
        _, diagnostics = self.oracle.member_diagnostics(self.api, pid)
        reasons = self.reasons(pid, ids)
        fresh = sorted({r["member"] for r in reasons if r["member"] and
                        r["created_at"] > before.get((r["member"], r["calculation_type"]), "")})
        details = {d["name"]: {k: d[k] for k in ("formwork_area", "area_source", "calculation_status",
                                               "calculation_errors", "input_status")}
                   for d in report["details"]}
        self.save(label, dict(seconds=seconds, total=report["total_formwork_area"],
                              adopted=details, diagnostics=diagnostics, fresh=fresh, reasons=reasons))
        return {name: (d["formwork_area"], d["area_source"]) for name, d in details.items()}, fresh

    def save(self, label, data):
        self.iso.merge_record(self.record, {label: data})

    def frame(self, slab_y):
        wall = member("WAL", "W", 2, .2, 2, 1.25, 0, 1)
        beam = member("GIR", "G", 2, .6, 1, 1.25, 0, 2.5)
        slab = member("SLB", "S", 2, 2, .2, 1.25, slab_y, 2.9)
        return self.scene(f"frame-{slab_y}", [COLUMN, wall, beam, slab])

    def overlap(self):
        pid, _, ids = self.frame(1.2)
        self.run("3-overlap", pid, ids)

    def invalid_input(self):
        pid, floor, ids = self.scene("4", [])
        rejected = {}
        for label, extra in (("line", {"geometry": "LINESTRING(0 0,1 0)"}), ("no_section", {})):
            code, body = self.api.request("POST", f"/api/floors/{floor}/members",
                                          {"type": "COL", "name": label, "height": 3, **extra})
            rejected[label] = {"status": code, "detail": body.get("detail", body.get("error"))}
            if code in (200, 201):
                ids[label] = body["id"]
        self.save("4-input", rejected)
        if ids:
            self.run("4-quantity", pid, ids)
        else:
            report = self.api.must("GET", f"/api/projects/{pid}/calculation")
            self.save("4-quantity", {"details": len(report["details"]), "total": report["total_formwork_area"]})
        url = f"{self.api.base}/api/projects/{pid}/export/csv"
        headers = {"Authorization": f"Bearer {self.api.token}"}
        with self.api.opener.open(request.Request(url, headers=headers), timeout=60) as response:
            rows = list(csv.DictReader(response.read().decode("utf-8-sig").splitlines()))
            self.save("4-csv", {"status": response.status, "rows": [
                {key: row.get(key) for key in ("name", "formwork_area", "計算状態・理由")}
                for row in rows]})

    def cases(self):
        pid, _, ids = self.scene("1", [COLUMN])
        self.run("1", pid, ids)

        for thickness in (.2, .4):
            wall = member("WAL", "W", 2, thickness, 3, 1.25, 0, 1.5)
            pid, _, ids = self.scene(f"2-{thickness}", [COLUMN, wall])
            self.run(f"2-{thickness}", pid, ids)

        pid, _, ids = self.frame(1.3)
        repetitions = [self.run("3", pid, ids)]
        for label in ("8-2", "8-3"):
            # 設定を元に戻した状態で要再計算にし、保存した数量の再利用を避ける。
            for value in (False, None):
                self.api.must("PUT", f"/api/projects/{pid}", {"settings": {"cross_floor_contacts": value}})
            repetitions.append(self.run(label, pid, ids))
        self.save("8", {"same": all(r[0] == repetitions[0][0] for r in repetitions),
                        "fresh_every_time": all(set(r[1]) == set(ids) for r in repetitions)})

        self.invalid_input()

        wall = member("WAL", "W", 5, .2, 3, 0, 0, 1.5)
        pid, _, ids = self.scene("5", [wall])
        self.api.must("POST", f"/api/members/{ids['W']}/openings",
                      {"type": "WINDOW", "width": .8, "height": .5, "offset_x": 2, "offset_z": 1})
        self.run("5-default", pid, ids)
        self.api.must("PUT", f"/api/projects/{pid}", {"settings": {"small_opening_threshold_m2": .2}})
        self.run("5-changed", pid, ids)

        beam = member("FGB", "FG", 6, .4, .8, 3, 0, -.4)
        slab = member("SLB", "S", 6, 3, .2, 3, 1.7, -.15,
                      bottom_face_policy="exclude", properties={"on_ground": True})
        pid, _, ids = self.scene("7", [beam, slab])
        self.run("7-default", pid, ids)
        self.api.must("PUT", f"/api/projects/{pid}", {"settings": {"slab_beam_contact": "keep"}})
        self.run("7-changed", pid, ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="git オブジェクトを読む作業ツリー")
    parser.add_argument("commit")
    parser.add_argument("archive", type=Path, help="対象版を git archive で展開した先")
    parser.add_argument("evidence", type=Path, help="新規の証跡ディレクトリ")
    parser.add_argument("--supplement", action="store_true", help="重なりと寸法未入力のケースだけを確認")
    args = parser.parse_args()
    args.evidence.mkdir(mode=0o700)
    os.environ["FWQO_STATE_DIR"] = str(args.evidence.resolve() / "state")
    base = args.archive / "docs/verification/2026-11-11-quantity-options"
    iso = load("isolated_stack", base / "isolated_stack.py")
    oracle = load("oracle_options", base / "oracle_options.py")
    iso.NAME_PREFIX = "fws9-audit-"
    port = next(p for p in iso.PORT_RANGE if iso.port_is_free(p))
    stack_record = args.evidence / "stack.json"
    freeze = subprocess.check_output(["docker", "run", "--rm", "--pull", "never",
                                      "--network", "none", "--entrypoint", "pip",
                                      iso.IMAGE, "freeze"], text=True)
    def pins(lines):
        versions = {}
        for line in lines.splitlines():
            name, separator, version = line.split("#", 1)[0].split(";", 1)[0].partition("==")
            if separator:
                normalized = re.sub(r"[-_.]+", "-", name.split("[", 1)[0].strip()).lower()
                versions[normalized] = version.strip()
        return versions

    expected = pins((args.archive / "backend/constraints.txt").read_text())
    installed = pins(freeze)
    assert expected and not (expected.items() - installed.items()), (
        "固定した依存との相違", sorted(expected.items() - installed.items()))
    print(f"依存の固定 {len(expected)} 件が一致", flush=True)
    try:
        iso.up(args.commit, port, args.repo.resolve(), stack_record)
        audit = Audit(iso, oracle, args.evidence / "cases.json")
        if not args.supplement:
            audit.cases()
        audit.overlap()
        if args.supplement:
            audit.invalid_input()
    finally:
        if iso.state_path().exists() and iso.down(stack_record):
            raise RuntimeError("隔離環境の片付けに失敗しました")


if __name__ == "__main__":
    main()
