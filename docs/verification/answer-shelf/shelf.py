#!/usr/bin/env python3
"""答えの棚（計画の追記 8 の b と変更 2・2026-11-12 翔さん承認）。

正解のある案件を 1 つの命令で流し、報告の決まりの順に 4 つを出す:
  ① 正解に対する割合（元請の内訳がある案件。合計と区分ごと・不足の㎡）
  ② ソフトが正解を見ずに自分で指摘できた不足（見張りができるまでは「見張り無し・0㎡」）
  ③ 部材の一致（独立の手計算 handcalc_general.py と部材別に 0.01㎡ で）。計算の根拠の判定できない接続と、2mm 以下の
     すき間を接続とみなした接続の数を添える（2026-11-13・計画の追記 10）
  ④ 前回との差（前回の棚の結果。棚の 1 回目は cases.json の baseline＝それまでの照合の値）

  python3 shelf.py prepare               案件の写し（読取後の DB の退避）と正解を棚へ写す（sha256 を確かめる）
  python3 shelf.py run [案件…]           全部の再計算（計算の決まりを変えた時）。計算後の DB の写しを棚に残す
  python3 shelf.py run --fast [案件…]    速い流し方: 計算後の DB の写しに比べ（と見張り）だけを当てる
  python3 shelf.py down                  途中で止めた時の片付け（fwshelf- で始まるものと、案件ごとの作業場所）
  （案件を省くと全部。版は HEAD で、--commit <commit> で変える。手元の未記録の変更は流れない。
    --note <文> は記録に残す一言。守りを外した版の確かめなど。積算式 A と形の計算 B の差が前回から増えた案件は
    失敗にする。増えた理由が説明できる時だけ --accept-ab-gap <理由> を付けて流し直す・台帳 20）

全部の再計算は、案件に「要再計算」の印を付けてから HTTP → 処理担当で計算させ、人が固定していない全部の部材で
計算の根拠が書き直されたことを部材ごとに確かめる（形の指紋のキャッシュで前の値が返らないように。台帳 8）。
確かめられた時だけ、計算後の DB の写しを残す。
速い流し方は、次をすべて満たす写しだけを使う: 全部の再計算を確かめた／案件の定義（写し・設定・人の指定）が同じ／
写しの版が今の版の祖先／その版から backend のうち計算に関わらない所（FAST_SAFE）の外が変わっていない／
イメージが同じ。無ければ止めて、全部の再計算を求める（計算の決まりが変わったのに前の値で比べない）。
どちらの流し方も、版の依存の固定（constraints.txt）が計算に使うイメージの中身と同じことを先に確かめる。

守ること: 隔離環境は ../completion-condition-1/run_condition1.py の部品をそのまま使う（公開中のスタック
formwork-*-dev には触れない・網は --internal・AI のキーは空・イメージは compose のラベルの無いもの）。
案件の中身（DB の写し・正解・部材の名前と値）は棚（SHELF・権限 700）にだけ置き、リポジトリ（results/history.jsonl）
には件数・割合・合計だけを書く。新しい照合の道具を回ごとに作らず、この棚に案件と比べ方を足す（AGENTS.md）。
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import collections
import contextlib
from decimal import Decimal
import datetime
import gzip
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
WORKTREE = HERE.parents[2]
CONDITION1 = HERE.parent / "completion-condition-1"
BACKUPS = Path.home() / "backups" / "formwork-cad"
SHELF = Path(os.environ.get("FW_SHELF") or BACKUPS / "answer-shelf")
SCRATCH_ROOT = (Path(os.environ["CLAUDE_JOB_DIR"]) / "tmp" / "answer-shelf" if os.environ.get("CLAUDE_JOB_DIR")
                else Path.home() / ".cache" / "formwork-cad" / "answer-shelf")
CASES = HERE / "cases.json"
HISTORY = HERE / "results" / "history.jsonl"
# 速い流し方を使ってよい変更の場所（backend の中で、保存される数量を変えない所）。backend の外（画面・文書）は数量を
# 変えないので見ない。見張り・読むだけの API・帳票は数量の列を書き換えない。計算の決まり（spatial・estimation・
# calculation の部品・計算の定数・形の指紋・DB の移行）と、取込・読取（どの部材ができるかを決める。棚の写しは取込の後なので
# どちらの流し方でも測れない＝速い流し方で「変化なし」と見せない）は入れない
FAST_SAFE = (
    "backend/tests/", "backend/src/services/drawing_conventions.py",
    "backend/src/services/watches/", "backend/src/api/watch.py", "backend/src/api/readiness.py",
    "backend/src/services/calculation_scope_review.py", "backend/src/services/quantity_read_service.py",
    "backend/src/services/export_notice.py", "backend/src/services/export_service.py",
    "backend/src/services/mlit_export_service.py", "backend/src/services/internal_breakdown_export_service.py",
    "backend/src/services/audit_report_service.py", "backend/src/api/export.py", "backend/src/core/error_codes.py",
    # 図面の文字の手がかりを読む処理（段 2）。案件の設定 drawing_words だけを書き、数量の列は書き換えない
    "backend/src/tasks/watch_tasks.py",
    # 床板の天端の凡例（網掛け）を読む処理（2026-11-13・案 B）。図面の文字を読む仕事から呼ばれ、drawing_words だけを書く
    "backend/src/services/slab_legend.py",
    # 手で動かす道具（backend/scripts。製品の API・処理担当からは呼ばれない。起動は src/scripts を使う）
    "backend/scripts/",
    # 部材の値の出どころ（読むだけ・2026-11-24 根拠の計画の段 1・段 2）。数量・入力の列を書き換えない
    "backend/src/services/value_sources.py", "backend/src/api/value_sources.py", "backend/src/services/evidence_report.py",
    # 保存された控除の内訳を読み出すだけの部品（画面の控除の内訳と、帳票の「控除の相手」。計算からは呼ばれない）
    "backend/src/services/audit_service.py",
    # 質問の一覧（2026-11-22 C4・読むだけの入口の段の表。見張りの種類を段へ写すだけで数量の列を書き換えない）
    "backend/src/services/question_list.py",
)
# 区分の名前・在来の区分・部位の名前は、内訳の行ごとの差の道具（line_gaps.py）と同じ物を使う（写しを持たない）
sys.path.insert(0, str(HERE))
import face_class_answers  # noqa: E402
import evidence_coverage  # noqa: E402
import line_gaps  # noqa: E402
import report_evidence  # noqa: E402
from line_gaps import CLASS_NAMES, CONVENTIONAL, LOCATION_NAMES  # noqa: E402
CLASS_ORDER = list(CLASS_NAMES)
# 手計算の入力: 部材の入力の形（製品が計算に使うのと同じ列）と開口の入力（2026-11-19・手計算が壁の開口を読む）。製品の計算の結果は使わない
HAND_ROWS_SQL = """
select coalesce(json_agg(row_to_json(t) order by t.type, t.name, t.id), '[]'::json) from (
  select m.id::text as id, m.type, m.name, m.width, m.depth, m.height, m.pos_x, m.pos_y, m.pos_z,
         coalesce(m.is_deleted,false) as is_deleted, m.bottom_face_policy, m.properties, m.location_type::text as location_type,
         f.name as floor_name, f.elevation, f.project_id::text as project_id,
         (select json_agg(json_build_object('offset_x', o.offset_x, 'offset_z', o.offset_z, 'width', o.width,
                                            'height', o.height, 'shape', o.shape, 'diameter', o.diameter) order by o.id)
            from openings o where o.member_id = m.id) as openings
  from members m join floors f on f.id = m.floor_id
  where f.project_id = '{pid}') t
"""
# 部材の中身の鍵（階・種類・符号・位置・寸法を 1mm に丸めた物）。見張りの答えで作る床板・増打ちは流すたびに番号が変わるので、
# 前回との比べはこの鍵で当てる（2026-11-14・番号だけで比べると、岐阜で毎回 780 部材が「変化」に数えられていた）
MEMBER_KEYS_SQL = """
select coalesce(json_object_agg(t.id, t.key), '{{}}'::json) from (
  select m.id::text as id,
         concat_ws('|', f.name, m.type, m.name, round(m.pos_x::numeric, 3), round(m.pos_y::numeric, 3),
                   round(m.pos_z::numeric, 3), round(m.width::numeric, 3), round(m.depth::numeric, 3),
                   round(m.height::numeric, 3)) as key
  from members m join floors f on f.id = m.floor_id
  where f.project_id = '{pid}' and not coalesce(m.is_deleted,false)) t
"""
# 全部の再計算の確かめ: 計算を頼む前の根拠の最新の時刻と、人が固定していない部材のうち、それより後の根拠が
# 1 件も無い部材の数（0 なら全部の部材が計算し直された）
REASONS_MAX_SQL = "select coalesce(max(created_at)::text, '-infinity') from calculation_reasons where project_id = '{pid}'"
UNLOCKED_WHERE = ("f.project_id = '{pid}' and not coalesce(m.is_deleted,false) and not coalesce(m.is_locked,false) "
                  "and not coalesce(m.is_locked_by_approval,false)")
UNLOCKED_SQL = "select count(*) from members m join floors f on f.id = m.floor_id where " + UNLOCKED_WHERE
NOT_REWRITTEN_SQL = ("select count(*) from members m join floors f on f.id = m.floor_id where " + UNLOCKED_WHERE
                     + " and not exists (select 1 from calculation_reasons r where r.member_id = m.id "
                       "and r.created_at > '{since}')")
# 計算の根拠の接続の印の数（部材ごとの最新の幾何の根拠・2026-11-13 計画の追記 10 で棚に足した）: 判定できない接続
# （確定前の確認の「確かめる項目」になる）・2mm 以下のすき間を接続とみなした接続・床の外形の帯で測った接続。計算の決まりを
# 変えた時に、判定できない接続が増えていないかを毎回同じ形で見る（増えたら、帳票の前に人が確かめる項目が増える）。
# 差し込み（T の取り合い・v18・反省の台帳 17 の守り 3）: 数えなかった相手の中の面・面に戻した切り欠き（1.0㎡ 以下）・
# 1.0㎡ を超えて引いた切り欠きの数と㎡。前の版との差の出どころを毎回示す
CONTACT_MARKS_SQL = """
select count(*) filter (where c->>'undetermined' = 'true'), count(*) filter (where c ? 'gap_mm'),
       count(*) filter (where c->>'outline_band' = 'true'),
       count(*) filter (where c->>'deduction_rule' = 'mlit_insertion_inside'),
       coalesce(sum((c->>'contact_area')::numeric) filter (where c->>'deduction_rule' = 'mlit_insertion_inside'), 0),
       count(*) filter (where c->>'deduction_rule' = 'mlit_insertion_notch' and c->>'deducted' = 'false'),
       coalesce(sum((c->>'contact_area')::numeric)
                filter (where c->>'deduction_rule' = 'mlit_insertion_notch' and c->>'deducted' = 'false'), 0),
       count(*) filter (where c->>'deduction_rule' = 'mlit_insertion_notch' and c->>'deducted' = 'true'),
       coalesce(sum((c->>'contact_area')::numeric)
                filter (where c->>'deduction_rule' = 'mlit_insertion_notch' and c->>'deducted' = 'true'), 0)
  from (select distinct on (r.member_id) r.input_values
          from calculation_reasons r join members m on m.id = r.member_id join floors f on f.id = m.floor_id
         where f.project_id = '{pid}' and not coalesce(m.is_deleted, false) and r.calculation_type = 'formwork_b'
         order by r.member_id, r.created_at desc) x
  cross join lateral jsonb_array_elements(case when jsonb_typeof(x.input_values->'contacts') = 'array'
                                               then x.input_values->'contacts' else '[]'::jsonb end) c
"""


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 隔離環境の部品（run_condition1.py）と独立の手計算（handcalc_general.py）。どちらも条件 1 で確かめたもの
E = load_module("shelf_engine", CONDITION1 / "run_condition1.py")
HC = load_module("shelf_handcalc", CONDITION1 / "handcalc_general.py")
# 括弧つきの梁の符号を製品のコードを使わずに数える（2026-11-13・括弧つきの梁）
BC = load_module("shelf_brackets", HERE / "bracket_check.py")
SH = load_module("shelf_slab_hatch", HERE / "slab_hatch_check.py")
# 1 階の床の区画を製品のコードを使わずに数える（2026-11-13・1 階の床の段）
FB = load_module("shelf_floor_bays", HERE / "floor_bays_check.py")
# 読取をそのまま確認済みにする（読取確認の「まとめて確認」と同じ要求・人の訂正なし。2026-11-11 実測 2 の道具を使う）
sys.path.insert(0, str(HERE.parent / "2026-11-11-real-reading"))
CT = load_module("shelf_confirm", HERE.parent / "2026-11-11-real-reading" / "confirm_trial.py")
# 手計算の出力の再利用の鍵: 手計算と、それが読む最下階の柱の手計算（2026-11-22・こちらだけ変えても前の出力を使わない）
HC_SHA256 = hashlib.sha256((CONDITION1 / "handcalc_general.py").read_bytes()
                           + (CONDITION1.parent / "2026-11-14-lowest-column" / "lowest_column_handcalc.py").read_bytes()).hexdigest()
E.PREFIX = "fwshelf-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
_SHA_CACHE: dict = {}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha256(path):
    """大きな写しを何度も読まない（同じ道・大きさ・更新時刻なら前に数えた値）"""
    stat = os.stat(path)
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _SHA_CACHE:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        _SHA_CACHE[key] = digest.hexdigest()
    return _SHA_CACHE[key]


def private_dir(path):
    """棚と作業場所は権限 700（途中の階層も。棚の根・作業場所の根より上は触らない）"""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    for folder in (path, *path.parents):
        if not any(folder == root or root in folder.parents for root in (SHELF, SCRATCH_ROOT)):
            break
        folder.chmod(0o700)
    return path


def write_private(path, data):
    private_dir(path.parent)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
    path.chmod(0o600)


def git(*args):
    return subprocess.run(["git", "-C", str(WORKTREE), *args], check=True, capture_output=True, text=True).stdout.strip()


def is_ancestor(old, new):
    return subprocess.run(["git", "-C", str(WORKTREE), "merge-base", "--is-ancestor", old, new],
                          capture_output=True).returncode == 0


def load_cases():
    return json.loads(CASES.read_text(encoding="utf-8"))


def case_digest(meta, case):
    """計算後の DB を決める案件の定義（写し・案件・設定・人の指定）の指紋"""
    material = {"dump": meta["dumps"][case["dump"]]["sha256"], "project": case["project"],
                "settings": case.get("settings"), "member_changes": case.get("member_changes") or []}
    if case.get("member_changes_file"):   # 非公開の棚の人の答え（2026-11-13・床板の天端）。中身の指紋で区別する
        material["member_changes_file"] = case["member_changes_file"]["sha256"]
    if case.get("watch_fixes"):   # 見張りの「直す」の答え（2026-11-13）。答えを変えたら前の計算後の写しを使わない
        material["watch_fixes"] = case["watch_fixes"]
    if case.get("watch_answers_file"):   # 図面を読んだ人の答え（作らない区画・作った床板の天端。2026-11-14）
        material["watch_answers_file"] = case["watch_answers_file"]["sha256"]
    if case.get("wall_answers_file"):   # 壁の区間への人の答え（2026-11-19 段A）。答えを変えたら前の計算後の写しを使わない
        material["wall_answers_file"] = case["wall_answers_file"]["sha256"]
    if case.get("what_if"):   # 仮定の写し（2026-11-18）。仮定を変えたら前の計算後の写しを使わない
        material["what_if"] = case["what_if"]
    if case.get("confirm_as_read"):   # 読取をそのまま確認済みにする（2026-11-21 C2 (3)）
        material["confirm_as_read"] = case["confirm_as_read"]
    if case.get("confirm_after_changes"):   # 答えの後の確認（2026-11-24 第 101 回）。有無で計算後の DB が変わる
        material["confirm_after_changes"] = True
    if case.get("equipment_answers_file"):   # 設備基礎の質問への人の答え（2026-11-22 C5）。答えを変えたら写しを使わない
        material["equipment_answers_file"] = case["equipment_answers_file"]["sha256"]
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def quiet(scratch, function, *args, **kwargs):
    """隔離環境の部品の出力（設定の写しなど）は、画面でなく作業場所の記録へ"""
    with open(scratch / "engine.log", "a") as log, contextlib.redirect_stdout(log):
        return function(*args, **kwargs)


def configure(case, dump, scratch):
    E.DUMP = Path(dump)
    E.SCRATCH = scratch
    E.STATE = scratch / "state.json"
    E.RESULT = scratch / "engine-result.json"  # 無い道を渡す（片付けが条件 1 の記録を書き換えない）
    E.PRIVATE = SHELF / "engine"  # 部品の write_private は使わない（棚の中を指しておく）
    E.P = {case["id"]: case["project"]}


def dependency_check(commit):
    """版の依存の固定（constraints.txt）が、計算に使うイメージに入っている版と同じこと（違えば止める）"""
    def norm(name):
        return re.sub(r"[-_.]+", "-", re.sub(r"\[.*\]", "", name)).strip().lower()

    freeze = E.sh(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "pip",
                   E.IMAGE, "freeze"], timeout=300)
    installed = {norm(n): v.strip() for n, _, v in (line.partition("==") for line in freeze.splitlines()
                                                     if "==" in line)}
    pins = {}
    for line in git("show", f"{commit}:backend/constraints.txt").splitlines():
        line = line.split("#", 1)[0].split(";", 1)[0].strip()
        if "==" in line:
            name, _, version = line.partition("==")
            pins[norm(name)] = version.strip()
    differs = {n: (v, installed.get(n)) for n, v in pins.items() if installed.get(n) != v}
    if not pins or differs:
        raise SystemExit(f"イメージ {E.IMAGE} の依存が {commit[:7]} の固定と違う（{len(differs)} 件。例 "
                         f"{dict(list(differs.items())[:5])}）。反映するイメージで棚を流す")
    return f"固定 {len(pins)} 件がイメージと同じ"


def prepare(meta):
    """案件の写しと正解を棚へ写す。元の置き場の sha256 が cases.json と同じことを確かめる"""
    copied = []
    for key, dump in meta["dumps"].items():
        target = SHELF / "dumps" / f"{dump['sha256']}.sql.gz"
        private_dir(target.parent)
        if not target.exists():
            source = Path(dump["source"])
            assert sha256(source) == dump["sha256"], f"{key}: 元の退避の sha256 が違う"
            shutil.copyfile(source, target)
            target.chmod(0o600)
            copied.append(str(target))
        assert sha256(target) == dump["sha256"], f"{key}: 棚の写しの sha256 が違う"
    for case in meta["cases"]:
        answer = case.get("bill")
        if not answer:
            continue
        target = SHELF / answer["path"]
        private_dir(target.parent)
        if not target.exists():
            source = Path(answer["source"])
            assert sha256(source) == answer["sha256"], f"{case['id']}: 元の正解の sha256 が違う"
            shutil.copyfile(source, target)
            target.chmod(0o600)
            copied.append(str(target))
        assert sha256(target) == answer["sha256"], f"{case['id']}: 棚の正解の sha256 が違う"
    for case in meta["cases"]:
        if case.get("drawings"):
            copied += prepare_drawings(meta, case)
    print(json.dumps({"shelf": str(SHELF), "copied": copied}, ensure_ascii=False, indent=1))


def dump_drawings(dump_path, project):
    """案件の写し（pg_dump）の drawings の行のうち、その案件のもの: [(id, 置き場の道, 中身の指紋)]"""
    rows, columns, inside = [], None, False
    with gzip.open(dump_path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("COPY public.drawings "):
                columns = [c.strip() for c in line[line.index("(") + 1:line.index(")")].split(",")]
                inside = True
                continue
            if inside:
                if line.startswith("\\."):
                    break
                values = dict(zip(columns, line.rstrip("\n").split("\t")))
                if values.get("project_id") == project:
                    sha = values.get("content_sha256")
                    rows.append((values["id"], values["path"], None if sha in (None, "\\N") else sha))
    return rows


def prepare_drawings(meta, case):
    """案件の図面の写しを棚へ（非公開）。置き場の中の道（/app/uploads の下）を保って置き、指紋の一覧を残す。

    match が "path" なら元の置き場の同じ道から、"sha256" なら元の置き場の中の、中身の指紋が同じファイルから写す
    """
    spec = case["drawings"]
    folder = private_dir(SHELF / "drawings" / case["id"])
    manifest_path = folder / "manifest.json"
    if manifest_path.exists():
        return []
    source = Path(spec["source"])
    by_sha = {}
    if spec["match"] == "sha256":
        by_sha = {sha256(path): path for path in source.rglob("*") if path.is_file()}
    manifest, copied = {}, []
    for drawing_id, path, sha in dump_drawings(input_dump(meta, case), case["project"]):
        relative = Path(path).relative_to("/app/uploads")
        origin = by_sha.get(sha) if spec["match"] == "sha256" else source / relative
        if origin is None or not origin.exists():
            manifest[str(relative)] = None   # 元が無い図面は「読めなかった図面」になる（棚で確かめる）
            continue
        target = folder / "files" / relative
        private_dir(target.parent)
        shutil.copyfile(origin, target)
        target.chmod(0o600)
        manifest[str(relative)] = sha256(target)
        copied.append(str(target))
    write_private(manifest_path, manifest)
    return copied


def stage_drawings(case, scratch):
    """棚の図面の写しを、この流しの作業場所へ写して渡す（処理担当が書き換えても棚の写しは変わらない）"""
    if not case.get("drawings"):
        return None
    folder = SHELF / "drawings" / case["id"]
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"{case['id']}: 棚に図面の写しが無い。先に prepare を流す")
    manifest = json.loads(manifest_path.read_text())
    uploads = private_dir(scratch / "uploads")
    for relative, digest in manifest.items():
        if digest is None:
            continue
        origin = folder / "files" / relative
        assert sha256(origin) == digest, f"{case['id']}: 棚の図面の写しの sha256 が違う（{relative}）"
        target = uploads / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(origin, target)
    return uploads


def read_words(url, token, pid):
    """製品の流れ（HTTP → 処理担当）で図面の文字の手がかりを読ませ、終わるまで待つ（AI を使わない）"""
    status, body = E.call(url, token, "POST", f"/api/projects/{pid}/watch/read-words", timeout=60)
    if status == 404:
        return dict(note="図面の文字を読む入口が無い版")
    assert status == 202, f"図面の文字を読む処理を頼めない: {status} {body[:300]}"
    task_id = json.loads(body)["task_id"]
    started = time.monotonic()
    while time.monotonic() - started < 1800:
        status, body = E.call(url, token, "GET", f"/api/spatial-calc/tasks/{task_id}", timeout=60)
        task = json.loads(body)
        if task["status"] in ("COMPLETED", "FAILED"):
            result = task.get("result") or {}
            return dict(status=task["status"], seconds=round(time.monotonic() - started, 1),
                        drawings=result.get("drawings"), failed=result.get("failed"), pages=result.get("pages"),
                        message=result.get("message"))
        time.sleep(2)
    raise RuntimeError("図面の文字を読む処理が 30 分で終わらない")


def input_dump(meta, case):
    dump = meta["dumps"][case["dump"]]
    path = SHELF / "dumps" / f"{dump['sha256']}.sql.gz"
    if not path.exists():
        raise SystemExit(f"{case['id']}: 棚に案件の写しが無い。先に prepare を流す")
    assert sha256(path) == dump["sha256"], f"{case['id']}: 棚の写しの sha256 が違う"
    return path


def pick_snapshot(case, commit, digest):
    """速い流し方に使う計算後の DB の写し。新しい順に見て、使ってよい最初の 1 つを選ぶ（無ければ止める）"""
    image_id = E.sh(["docker", "image", "inspect", E.IMAGE, "--format", "{{.Id}}"])
    reasons = []
    for path in sorted((SHELF / "snapshots" / case["id"]).glob("after-calc-*.json"), reverse=True):
        meta = json.loads(path.read_text())
        label = f"{meta['file']}（{meta['commit'][:7]}）"
        if not meta.get("full_recalc_confirmed"):
            reasons.append(f"{label}: 全部の再計算を確かめていない")
            continue
        if meta.get("case_digest") != digest:
            reasons.append(f"{label}: 案件の定義が違う")
            continue
        if not is_ancestor(meta["commit"], commit):
            reasons.append(f"{label}: 今の版の祖先でない")
            continue
        changed = [p for p in git("diff", "--name-only", meta["commit"], commit, "--", "backend").splitlines() if p]
        blocked = [p for p in changed if not p.startswith(FAST_SAFE)]
        if blocked:
            reasons.append(f"{label}: 計算に関わる所が変わった（{', '.join(blocked[:5])}"
                           f"{' ほか' if len(blocked) > 5 else ''}）")
            continue
        if meta["image_id"] != image_id:
            reasons.append(f"{label}: イメージが違う")
            continue
        dump = path.parent / meta["file"]
        if sha256(dump) != meta["sha256"]:
            reasons.append(f"{label}: 写しの sha256 が違う")
            continue
        return dict(meta, path=str(dump), changed_since=changed)
    raise SystemExit(f"{case['id']}: 速い流し方に使える計算後の写しが無い。全部の再計算（run）を流す"
                     f"（{'／'.join(reasons[:3]) if reasons else '写しが 1 つも無い'}）")


def dump_database(path):
    with gzip.open(path, "wb", compresslevel=6) as out:
        process = subprocess.Popen(["docker", "exec", E.N["db"], "pg_dump", "-U", "postgres", "-d", E.DB_NAME,
                                    "--no-owner", "--no-privileges"], stdout=subprocess.PIPE)
        assert process.stdout is not None
        shutil.copyfileobj(process.stdout, out)
        process.stdout.close()
        returncode = process.wait(timeout=900)
    path.chmod(0o600)
    assert returncode == 0, "pg_dump failed"


def save_snapshot(case, commit, state, stamp, input_sha, digest):
    """全部の再計算を確かめた後だけ呼ぶ"""
    folder = private_dir(SHELF / "snapshots" / case["id"])
    name = f"after-calc-{stamp}-{commit[:7]}"
    path = folder / f"{name}.sql.gz"
    dump_database(path)
    meta = dict(case=case["id"], file=path.name, sha256=sha256(path), commit=commit, case_digest=digest,
                full_recalc_confirmed=True, backend_tree=state.get("backend_tree"),
                image_id=state["image_ids"][E.IMAGE], alembic=state.get("alembic_after_entrypoint"),
                input_dump_sha256=input_sha, created_at_utc=now())
    write_private(folder / f"{name}.json", meta)
    return {k: meta[k] for k in ("file", "sha256", "commit", "created_at_utc")}


def preparation_identity(case, commit, input_sha):
    files = {"shelf": sha256(Path(__file__)), "engine": sha256(CONDITION1 / "run_condition1.py"),
             "confirmation": sha256(Path(CT.__file__)),
             "face_classes": sha256(Path(face_class_answers.__file__))}
    if case.get("drawings"):
        files["drawing_manifest"] = sha256(SHELF / "drawings" / case["id"] / "manifest.json")
    for name, reference in case.items():
        if name.endswith("_file") and reference:
            files[name] = sha256(SHELF / reference["path"])
    images = {image: E.sh(["docker", "image", "inspect", "-f", "{{.Id}}", image])
              for image in (E.IMAGE, E.DB_IMAGE, E.REDIS_IMAGE)}
    return dict(case=case, commit=commit, input_sha=input_sha, files=files, images=images)


def load_prepared(folder, identity):
    manifest = json.loads((folder / "before-recalc.json").read_text())
    dump = folder / "before-recalc.sql.gz"
    if manifest["identity"] != identity:
        raise RuntimeError("再計算前の写しの入力・版・実行環境が一致しない")
    if manifest["dump_sha256"] != sha256(dump):
        raise RuntimeError("再計算前の写しの指紋が一致しない")
    return dump, manifest


def save_prepared(folder, identity, validated):
    folder.mkdir(mode=0o700, exist_ok=False)
    path = folder / "before-recalc.sql.gz"
    dump_database(path)
    return dict(identity=identity, dump_sha256=sha256(path), validated=validated)


def authenticate(pid):
    code = E.TOKEN_CODE.replace("PROJECT_IDS", json.dumps([pid]))
    auth = json.loads(E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    tokens = {org: item.pop("token") for org, item in auth["orgs"].items()}  # メモリにだけ置く
    assert auth["ai_keys_empty"] and not auth["live"], auth
    return tokens[auth["project_org"][pid]], auth


def member_changes(case):
    """人が入れる答え（部材の指定）: cases.json に書いた物と、非公開の棚のファイルの物（member_changes_file。値を含むので
    リポジトリに置かない。中身の sha256 を確かめる・2026-11-13 床板の天端）"""
    changes = list(case.get("member_changes") or [])
    ref = case.get("member_changes_file")
    if ref:
        path = SHELF / ref["path"]
        assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の人の答えの sha256 が違う（{ref['path']}）"
        changes += json.loads(path.read_text(encoding="utf-8"))["changes"]
    return changes


ADD_KEYS = {"type", "name", "width", "depth", "height", "pos_x", "pos_y", "properties"}


def member_adds(case):
    """人が足す部材（非公開の棚のファイル member_changes_file の adds。2026-11-22 C5 吹抜を覆う床板）:
    [{"floor": 階の名前, "member": 画面の部材の追加と同じ形}]。読取が 1 枚で覆った床板を分ける時のように、更新では
    答えられない答え（数量は幅×奥行で決まり、輪郭では変わらない）。値が欠けた答えは送る前に止める"""
    ref = case.get("member_changes_file")
    if not ref:
        return []
    path = SHELF / ref["path"]
    assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の人の答えの sha256 が違う（{ref['path']}）"
    adds = json.loads(path.read_text(encoding="utf-8")).get("adds") or []
    for index, add in enumerate(adds):
        member = add.get("member") or {}
        missing = sorted(ADD_KEYS - member.keys())
        assert add.get("floor") and not missing, f"{case['id']}: 足す部材 {index} の値が欠けている（{missing}）"
        assert isinstance(member["properties"].get("input_review"), dict), \
            f"{case['id']}: 足す部材 {index} に読取確認の高さ（input_review）が無い"
        assert "confirm_input" not in member and "is_confirmed" not in member, \
            f"{case['id']}: 足す部材 {index} の確認は道具が付ける（答えに書かない）"
    return adds


def apply_changes(case, url, token, record):
    """案件ごとの設定と部材の指定（人が入れる答え）を、画面と同じ API で入れる"""
    pid = case["project"]
    if case.get("settings") is not None:
        payload = {key: case["settings"].get(key) for key in E.OPTION_KEYS}  # 書かないキーは null（既定に戻す）
        status, body = E.call(url, token, "PUT", f"/api/projects/{pid}", {"settings": payload})
        assert status == 200, body[:400]
        record["settings_written"] = payload
    changes = member_changes(case)
    for change in changes:
        status, body = E.call(url, token, "PATCH", f"/api/members/{change['id']}",
                              {"changes": change["changes"], "expected": change["expected"]})
        assert status == 200, body[:400]
    record["member_changes"] = len(changes)
    adds = member_adds(case)
    if adds:
        status, body = E.call(url, token, "GET", f"/api/projects/{pid}", timeout=600)
        assert status == 200, f"案件の読み出しが {status}: {body[:300]}"
        floors = {floor["name"]: floor["id"] for floor in json.loads(body).get("floors") or []}
        added = collections.Counter()
        for add in adds:
            assert add["floor"] in floors, f"{case['id']}: 足す部材の階 {add['floor']} が案件に無い"
            # 画面の部材の追加と同じ入口。人が図面で確かめた答えなので、追加と同時に確認する
            status, body = E.call(url, token, "POST", f"/api/floors/{floors[add['floor']]}/members",
                                  {**add["member"], "confirm_input": True})
            assert status == 200, body[:400]
            assert json.loads(body).get("is_confirmed"), f"{case['id']}: 足した部材が確認済みにならない: {body[:300]}"
            added[f"{add['floor']} {add['member']['type']}"] += 1
        record["member_adds"] = dict(added)


class _ConfirmApi:
    """confirm_trial.send が使う形（request → (状態, 中身)）で、隔離環境の API を呼ぶ"""
    def __init__(self, url, token):
        self.url, self.token = url, token

    def request(self, method, path, body=None, timeout=180):
        return E.call(self.url, self.token, method, path, body, timeout=timeout)


def confirm_as_read(case, url, token, pid):
    """読取をそのまま確認済みにする（2026-11-21 C2 (3)・人の答えを入れない率）。製品は人が確認していない読取の部材を
    計算しない（積算の前の点検の INPUT_REVIEW_REQUIRED）ので、人の訂正なしの最小の操作＝読取確認の「まとめて確認」と同じ要求
    （PATCH /api/floors/{階}/members/batch）を送る。2026-11-11 の実測 2（confirm_trial.py）と同じ仮の扱い:
    default_level … 高さの決まりが読めなかった部材に製品の既定の高さを入れて確認する
    set_aside … 寸法が足りず数量を出せない部材を削除の印で外す（残すと階ごと数量が止まる）。どちらも件数を残す"""
    spec = case["confirm_as_read"]
    default_level, set_aside = bool(spec.get("default_level")), bool(spec.get("set_aside"))
    api = _ConfirmApi(url, token)
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}", timeout=600)
    assert status == 200, f"案件の読み出しが {status}: {body[:300]}"
    project = json.loads(body)
    basis = project.get("quantity_basis") or "design"
    out = dict(default_level=default_level, set_aside=set_aside, verdicts=collections.Counter(),
               requested=0, confirmed=0, failed=0, set_aside_count=0, set_aside_by_type=collections.Counter())
    for floor in project.get("floors") or []:
        items, aside = [], []
        for member in floor.get("members") or []:
            verdict, top = CT.classify(member, default_level)
            out["verdicts"][verdict] += 1
            if verdict == "missing_dimensions" and set_aside:
                aside.append(member)
            if verdict not in ("confirm", "confirm_with_default_level"):
                continue
            review, seen = CT.review_for(member, basis, top)
            items.append({"member_id": member["id"], "changes": {"properties": {"input_review": review}},
                          "expected": {"properties": {"input_review": seen}}, "confirm_input": True,
                          "expected_input_fingerprint": (member.get("input_status") or {}).get("input_fingerprint")})
        failures = []
        for start in range(0, len(items), CT.BATCH):
            out["confirmed"] += CT.send(api, floor["id"], items[start:start + CT.BATCH], failures)
        out["requested"] += len(items)
        out["failed"] += len(failures)
        for start in range(0, len(aside), CT.BATCH):
            chunk = aside[start:start + CT.BATCH]
            status, body = E.call(url, token, "PATCH", f"/api/floors/{floor['id']}/members/bulk-update",
                                  {"member_ids": [m["id"] for m in chunk], "updates": {"is_deleted": True}}, timeout=600)
            assert status == 200, f"外す要求が {status}: {body[:300]}"
            out["set_aside_count"] += int(json.loads(body).get("updated_count") or 0)
            out["set_aside_by_type"].update(m.get("type") for m in chunk)
    assert out["failed"] == 0, f"まとめて確認で断られた部材が {out['failed']} 件"
    out["verdicts"], out["set_aside_by_type"] = dict(out["verdicts"]), dict(out["set_aside_by_type"])
    return out


def watch_answers(case):
    """図面を読んだ人の答え（非公開の棚のファイル watch_answers_file。中身の sha256 を確かめる・2026-11-14）:
    skip_at（部材を作る「直す」で作らない区画を、区画の中の点で指す）・made_tops_at（見張りで作った床板の天端を、
    床板の中の点で指す）。作った部材は流しごとに番号が変わるので、点（平面の m）で当てる"""
    ref = case.get("watch_answers_file")
    if not ref:
        return {}
    path = SHELF / ref["path"]
    assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の図面の答えの sha256 が違う（{ref['path']}）"
    return json.loads(path.read_text(encoding="utf-8"))


def apply_wall_answers(case, url, token, pid):
    """壁の区間への人の答え（非公開の棚のファイル wall_answers_file。中身の sha256 を確かめる・2026-11-19 段A）を、
    画面と同じ入口（PUT /api/projects/{id}/wall-answers・1 回 200 件まで）で入れる（計算の前）。入れた後の答えの数が
    ファイルの数とそろわなければ止める（答えの一部が黙って落ちたまま測らない）"""
    ref = case["wall_answers_file"]
    path = SHELF / ref["path"]
    assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の壁の答えの sha256 が違う（{ref['path']}）"
    items = json.loads(path.read_text(encoding="utf-8"))["answers"]
    saved = None
    for start in range(0, len(items), 200):
        status, body = E.call(url, token, "PUT", f"/api/projects/{pid}/wall-answers", {"answers": items[start:start + 200]})
        assert status == 200, f"壁の答えを入れられない（HTTP {status}）: {body[:400]}"
        saved = json.loads(body)
    count = len((saved or {}).get("answers") or {})
    if count != len(items):
        raise RuntimeError(f"壁の答えの数がそろわない（ファイル {len(items)}・保存後 {count}）")
    kinds = collections.Counter(item["kind"] for item in items)
    return dict(answers=len(items), by_kind=dict(sorted(kinds.items())),
                with_thickness=sum(1 for item in items if item.get("thickness_mm")))


def apply_face_classes(case, url, token, pid):
    """区分の決まりの人の答え（非公開の棚のファイル face_classes_file。中身の sha256 を確かめる・2026-11-22 C5）を、
    画面と同じ入口（PUT /api/projects/{id}/face-classes）で入れる。区分は面積を変えないので、案件の定義の指紋に入れず、
    速い流し方でも入れる。保存後に通り芯の範囲を判定できない部材があれば止める（範囲の決まりが黙って効かないまま測らない）"""
    ref = case["face_classes_file"]
    path = SHELF / ref["path"]
    assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の区分の答えの sha256 が違う（{ref['path']}）"
    spec = json.loads(path.read_text(encoding="utf-8"))
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/face-classes")
    assert status == 200, f"区分の読み出しが {status}: {body[:300]}"
    current = json.loads(body)
    request = face_class_answers.payload(spec, current.get("floors") or [], current.get("revision"))
    status, body = E.call(url, token, "PUT", f"/api/projects/{pid}/face-classes", request)
    assert status == 200, f"区分の答えを入れられない（HTTP {status}）: {body[:400]}"
    out = face_class_answers.effects(json.loads(body))
    if out["undecided"]:
        raise RuntimeError(f"区分の決まりの通り芯の範囲を判定できない部材が {out['undecided']} 件（{out['rules']}）")
    return dict(sha256=ref["sha256"], rules=len(request["rules"]), effects=out["rules"])


WALL_ANSWER_MEMBERS_SQL = """
select coalesce(json_agg(m.id::text), '[]'::json)
from members m join floors f on f.id = m.floor_id
where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false and m.properties ? 'wall_answer'
"""


def wall_answer_members(pid, rows):
    """計算の処理が壁の答えから作った壁（印 wall_answer）の数と採用値の合計（2026-11-19 段A の測り）"""
    ids = set(json.loads(E.psql(WALL_ANSWER_MEMBERS_SQL.format(pid=pid)) or "[]"))
    adopted = [Decimal(r["adopted"]) for r in rows if r["id"] in ids and r.get("adopted") is not None]
    return dict(members=len(ids), with_adopted=len(adopted), adopted_m2=str(sum(adopted, Decimal("0"))))


WALL_ANSWER_ASKS_SQL = """
select json_build_object('record', p.settings -> 'wall_answer_asks',
    'floors', (select coalesce(json_object_agg(f.id::text, f.name), '{{}}'::json) from floors f where f.project_id = p.id))
from projects p where p.id = '{pid}'
"""


def wall_answer_asks(pid):
    """計算の前に壁の答えから作れなかった区間の記録（案件の設定 wall_answer_asks・段A の A-5）を、階 × 理由ごとの
    件数・量の分かる件数・㎡の上限にまとめる（区間の鍵＝通りの名前は持たない・2026-11-19 第 21 回）。記録が無ければ None"""
    data = json.loads(E.psql(WALL_ANSWER_ASKS_SQL.format(pid=pid)) or "{}")
    record, floors = data.get("record") or {}, data.get("floors") or {}
    groups = record.get("groups") if isinstance(record, dict) else None
    if not isinstance(groups, list):
        return None
    rows = [dict(floor=floors.get(g.get("floor_id"), "?"), code=g.get("code"), count=int(g.get("count") or 0),
                 sized=int(g.get("sized") or 0), high_m2=round(float(g.get("high_m2") or 0), 2)) for g in groups]
    # 図面の読み直し待ちで据え置いた答えの壁（record_stale・2026-11-21 C1 (2)）は作れなかった区間ではない。別に数える
    kept = sum(r["count"] for r in rows if r["code"] == "record_stale")
    rows = [r for r in rows if r["code"] != "record_stale"]
    by_code = collections.defaultdict(lambda: dict(count=0, sized=0, high_m2=0.0))
    for row in rows:
        item = by_code[row["code"]]
        item["count"] += row["count"]
        item["sized"] += row["sized"]
        item["high_m2"] = round(item["high_m2"] + row["high_m2"], 2)
    return dict(count=sum(r["count"] for r in rows), sized=sum(r["sized"] for r in rows),
                high_m2=round(sum(r["high_m2"] for r in rows), 2), by_code=dict(sorted(by_code.items())), groups=rows,
                stale_kept=kept)


def _inside(point, x0, y0, x1, y1):
    return x0 - 1e-6 <= point[0] <= x1 + 1e-6 and y0 - 1e-6 <= point[1] <= y1 + 1e-6


MADE_SLABS_SQL = """
select coalesce(json_agg(json_build_object('id', m.id::text, 'width', m.width, 'depth', m.depth, 'pos_x', m.pos_x,
    'pos_y', m.pos_y, 'review', m.properties -> 'input_review')), '[]'::json)
from members m join floors f on f.id = m.floor_id
where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false and m.properties -> 'watch_fill' ->> 'part' = 'slab'
"""


def apply_made_tops(url, token, pid, answers):
    """見張りで作った床板の天端を、図面を読んだ人の答えで直す（画面の読取確認と同じ API・入力の高さを変える）"""
    slabs = json.loads(E.psql(MADE_SLABS_SQL.format(pid=pid)) or "[]")
    count = 0
    for answer in answers:
        point = answer["at"]
        hits = [m for m in slabs if _inside(point, float(m["pos_x"]) - float(m["width"]) / 2,
                                            float(m["pos_y"]) - float(m["depth"]) / 2,
                                            float(m["pos_x"]) + float(m["width"]) / 2,
                                            float(m["pos_y"]) + float(m["depth"]) / 2)]
        assert len(hits) == 1, f"天端の答えの点 {point} に当たる作った床板が {len(hits)} 枚"
        before = hits[0]["review"] or {}
        note = str(before.get("note") or "").strip()
        addition = f"天端は人の答え（{answer['because']}）による"
        after = {**before, "level_datum": "floor", "level_reference": "top", "level_value_m": float(answer["top_m"]),
                 "note": (f"{note} ／ {addition}" if note else addition)[:1000]}
        status, body = E.call(url, token, "PATCH", f"/api/members/{hits[0]['id']}",
                              {"changes": {"properties": {"input_review": after}},
                               "expected": {"properties": {"input_review": hits[0]["review"]}}})
        assert status == 200, f"作った床板の天端の答えが {status}: {body[:400]}"
        count += 1
    return count


# 仮定の写し（cases.json の what_if・2026-11-18 計画 §12 の次の 1）: 読取の後の写しの一部を仮定どおりに直してから全部の
# 再計算をし、compare_with の案件の結果と部材ごとに比べる（取込を変えずに、直した時の数量への効きを測る）。製品の答えではない。
# 直すのは隔離環境の DB だけ（立ち上げの直後・人の答えを入れる前）
WHAT_IF_ROWS_SQL = """
select coalesce(json_agg(json_build_object('id', m.id::text, 'floor', m.floor_id::text, 'type', m.type,
    'x', m.pos_x, 'y', m.pos_y, 'w', m.width, 'd', m.depth, 'grid', (m.grid_id_x is not null or m.grid_id_y is not null),
    'p', coalesce(m.ai_extracted -> 'input_evidence' -> 'placement',
                  m.ai_extracted -> 'plan_read' -> 'input_evidence' -> 'placement'))), '[]'::json)
from members m join floors f on f.id = m.floor_id
where f.project_id = '{pid}' and not coalesce(m.is_deleted, false)
"""
GRID_POINT_TYPES, GRID_LINE_TYPES = ("COL", "FND"), ("GIR", "BEM", "FGB", "WAL")


def placement_lines(rows):
    """読取が部材に残した「どの通り芯の上か」から、階ごとの通り芯の位置（中央値）。製品の grid_positions を使わずに同じ読み:
    柱・基礎は両方向、梁・壁は直交方向だけ。読めた偏心は引く → ({(階, 軸): {名前: 座標}}, {軸: {名前: 座標}})"""
    values, overall = collections.defaultdict(list), collections.defaultdict(list)
    for row in rows:
        p = row.get("p")
        if not isinstance(p, dict):
            continue
        for axis, key, label_key, offset_key, along in (("X", "x", "grid_x", "offset_x_m", "Y"),
                                                         ("Y", "y", "grid_y", "offset_y_m", "X")):
            label = p.get(label_key)
            if not (row["type"] in GRID_POINT_TYPES or (row["type"] in GRID_LINE_TYPES and p.get("direction") == along)):
                continue
            if not isinstance(label, str) or not label.strip() or row.get(key) is None:
                continue
            offset = p.get(offset_key)
            offset = float(offset) if isinstance(offset, (int, float)) and not isinstance(offset, bool) else 0.0
            value = float(row[key]) - offset
            values[(row["floor"], axis, label.strip())].append(value)
            overall[(axis, label.strip())].append(value)
    floors = collections.defaultdict(dict)
    for (floor, axis, label), items in values.items():
        floors[(floor, axis)][label] = statistics.median(items)
    project = collections.defaultdict(dict)
    for (axis, label), items in overall.items():
        project[axis][label] = statistics.median(items)
    return floors, project


def _span(row, axis):
    """部材の箱の、axis の向きの範囲"""
    c, half = (float(row["x"]), float(row["w"]) / 2) if axis == "X" else (float(row["y"]), float(row["d"]) / 2)
    return c - half, c + half


def beams_on_grid(pid, spec):
    """両端が通りに付いた梁（spec の types）のうち、芯の通りが付かなかった物（通り芯から吸着の幅より離れて置かれた物）を、
    厚さの向きに一番近い通り芯へ動かす。動かすのは位置（中心・輪郭）だけで、寸法・高さ・確認の印は変えない。
    reach_m より遠い物と、動かした先に同じ向きの梁がすでにある物（長さの半分以上の重なり）は動かさずに数える"""
    rows = json.loads(E.psql(WHAT_IF_ROWS_SQL.format(pid=pid)) or "[]")
    floors, project = placement_lines(rows)
    types, reach = tuple(spec["types"]), float(spec["reach_m"])
    beams = [r for r in rows if r["type"] in ("GIR", "BEM", "FGB") and None not in (r["x"], r["y"], r["w"], r["d"])]
    out = dict(types=list(types), reach_m=reach, candidates=0, moved=0, on_line=0, too_far=0, no_line=0, overlap=0,
               by_type={}, shift_m=collections.Counter())
    moves = []
    for r in beams:
        p = r.get("p")
        if r["type"] not in types or r["grid"] or not isinstance(p, dict) or p.get("direction") not in ("X", "Y"):
            continue
        along = p["direction"]
        across = "Y" if along == "X" else "X"
        if not p.get("from_grid") or not p.get("to_grid") or p.get("grid_y" if across == "Y" else "grid_x"):
            continue
        out["candidates"] += 1
        # その階に無い名前の通り芯は、案件の位置で補う（基礎の階は通り芯を指す部材が少ない。製品の with_borrowed_lines と同じ考え）
        lines = {**project.get(across, {}), **floors.get((r["floor"], across), {})}
        if not lines:
            out["no_line"] += 1
            continue
        here = float(r["y"] if across == "Y" else r["x"])
        line = min(lines.values(), key=lambda value: abs(value - here))
        shift = line - here
        if abs(shift) > reach:
            out["too_far"] += 1
            continue
        if abs(shift) < 0.0005:
            out["on_line"] += 1
            continue
        lo, hi = _span(r, along)
        clash = False
        for o in beams:
            if o["id"] == r["id"] or o["floor"] != r["floor"]:
                continue
            if (float(o["w"]) >= float(o["d"])) != (along == "X"):   # 同じ向きの梁だけ
                continue
            o_line = float(o["y"] if across == "Y" else o["x"])
            o_lo, o_hi = _span(o, along)
            if abs(o_line - line) < 0.05 and min(hi, o_hi) - max(lo, o_lo) > 0.5 * min(hi - lo, o_hi - o_lo):
                clash = True
                break
        if clash:
            out["overlap"] += 1
            continue
        moves.append((r["id"], shift if across == "X" else 0.0, shift if across == "Y" else 0.0))
        out["moved"] += 1
        out["by_type"][r["type"]] = out["by_type"].get(r["type"], 0) + 1
        out["shift_m"][f"{math.floor(abs(shift) * 10) / 10:.1f}"] += 1
    if moves:
        values = ", ".join(f"('{i}'::uuid, {dx:.6f}::float8, {dy:.6f}::float8)" for i, dx, dy in moves)
        E.psql(f"""UPDATE members m SET pos_x = m.pos_x + v.dx, pos_y = m.pos_y + v.dy,
                   relative_x = m.relative_x + v.dx, relative_y = m.relative_y + v.dy,
                   geometry = CASE WHEN m.geometry IS NULL THEN NULL ELSE ST_Translate(m.geometry, v.dx, v.dy) END
                   FROM (VALUES {values}) AS v(id, dx, dy) WHERE m.id = v.id""")
        after = json.loads(E.psql(WHAT_IF_ROWS_SQL.format(pid=pid)) or "[]")
        placed, before = {r["id"]: r for r in after}, {r["id"]: r for r in beams}
        out["not_applied"] = sum(1 for i, dx, dy in moves
                                 if abs(float(placed[i]["x"]) - float(before[i]["x"]) - dx) > 1e-4
                                 or abs(float(placed[i]["y"]) - float(before[i]["y"]) - dy) > 1e-4)
    out["shift_m"] = dict(sorted(out["shift_m"].items()))
    return out


WHAT_IFS = {"beams_on_grid": beams_on_grid}


def apply_what_if(case, pid):
    spec = case["what_if"]
    result = WHAT_IFS[spec["kind"]](pid, spec)
    if result.get("not_applied"):
        raise RuntimeError(f"仮定の写しの位置が {result['not_applied']} 部材で入っていない（DB の決まりで戻された）")
    return dict(kind=spec["kind"], **result)


# 設備基礎の質問の答え（2026-11-22 C5）: 製品の入口（api/watch.py の EquipmentAnswer・equipment_fix.MAX_BLOCKS）と同じ範囲。
# 送る前に止める（断られてから気づかない）
EQUIPMENT_KEY = "expected_equipment"
EQUIPMENT_SIDE_MM, EQUIPMENT_HEIGHT_MM, EQUIPMENT_MAX_BLOCKS, EQUIPMENT_MAX_ROWS = (100, 30000), (50, 3000), 300, 50


def equipment_answers(case):
    """設備基礎の質問への人の答え（非公開の棚のファイル equipment_answers_file。2026-11-22 C5）:
    {"equipment": [{"floor": 階の名前, "width_mm", "depth_mm", "height_mm", "count", "name", "where": 根拠の頁と数え方}]}。
    意匠図の注記と図で数えた寸法と個数。全部の再計算の時だけ、watch_fixes の「@equipment」の所で見張りの「直す」に入れる"""
    ref = case.get("equipment_answers_file")
    if not ref:
        return []
    path = SHELF / ref["path"]
    assert sha256(path) == ref["sha256"], f"{case['id']}: 棚の設備基礎の答えの sha256 が違う（{ref['path']}）"
    rows = json.loads(path.read_text(encoding="utf-8")).get("equipment") or []
    assert 0 < len(rows) <= EQUIPMENT_MAX_ROWS, f"{case['id']}: 設備基礎の答えの行が {len(rows)}"
    for index, row in enumerate(rows):
        for key, (low, high) in (("width_mm", EQUIPMENT_SIDE_MM), ("depth_mm", EQUIPMENT_SIDE_MM),
                                 ("height_mm", EQUIPMENT_HEIGHT_MM)):
            value = row.get(key)
            assert isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high, \
                f"{case['id']}: 設備基礎の答え {index} の {key} が {value!r}"
        count = row.get("count")
        assert isinstance(count, int) and not isinstance(count, bool) and count >= 1, \
            f"{case['id']}: 設備基礎の答え {index} の個数が {count!r}"
        assert row.get("floor"), f"{case['id']}: 設備基礎の答え {index} に階が無い"
    total = sum(row["count"] for row in rows)
    assert total <= EQUIPMENT_MAX_BLOCKS, f"{case['id']}: 設備基礎の答えの合計 {total} 個が 1 回の上限を超える"
    return rows


def equipment_payload(rows, floors):
    """答えの行 → 製品の入口の形（階の id・m）。案件に無い階の名前は止める"""
    out = []
    for row in rows:
        assert row["floor"] in floors, f"設備基礎の答えの階 {row['floor']} が案件に無い"
        item = {"floor_id": floors[row["floor"]], "width_m": round(row["width_mm"] / 1000, 4),
                "depth_m": round(row["depth_mm"] / 1000, 4), "height_m": round(row["height_mm"] / 1000, 4),
                "count": row["count"]}
        if row.get("name"):
            item["name"] = row["name"]
        out.append(item)
    return out


def apply_equipment_answers(case, url, token, pid, rows):
    """「@equipment」の所で、設備基礎の質問（見張りの expected_equipment）に寸法と個数を答える（画面の答えの欄と同じ要求）"""
    answers = equipment_answers(case)
    assert answers, f"{case['id']}: watch_fixes に @equipment があるのに設備基礎の答えのファイルが無い"
    row = rows.get(EQUIPMENT_KEY)
    assert row is not None and (row.get("fix") or {}).get("equipment"), \
        f"{case['id']}: 答える設備基礎の質問 {EQUIPMENT_KEY} が出ていない（寸法を入れて直せない）"
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}", timeout=600)
    assert status == 200, f"案件の読み出しが {status}: {body[:300]}"
    floors = {floor["name"]: floor["id"] for floor in json.loads(body).get("floors") or []}
    payload = {"key": EQUIPMENT_KEY, "fingerprint": row["fingerprint"], "equipment": equipment_payload(answers, floors)}
    status, body = E.call(url, token, "POST", f"/api/projects/{pid}/watch/fixes", payload, timeout=900)
    assert status == 200, f"設備基礎の答えが {status}: {body[:400]}"
    result = json.loads(body)
    expected = sum(item["count"] for item in answers)
    assert result["fixed"]["count"] == expected, (result["fixed"], expected)
    by_floor = collections.Counter()
    for item in answers:
        by_floor[item["floor"]] += item["count"]
    return result, dict(key=EQUIPMENT_KEY, count=expected, rows=len(answers), by_floor=dict(by_floor))


def apply_watch_fixes(case, url, token, pid):
    """見張りの「直す」の答え（cases.json の watch_fixes: 疑いの鍵の一覧）を、画面と同じ API で入れる（計算の前）。

    疑いの指紋は、その場で見張りを読んで取る（画面が見ていた指紋を送るのと同じ）。答える疑いが出ていなければ止める
    （図面の文字の読み・見張りが変わって、答えの前提が崩れた）。部材を作る「直す」は、図面の答えの skip_at の点を含む
    区画を外して送る。「@made_tops」の所で、作った床板の天端の答え（made_tops_at）を入れる（2026-11-14）
    """
    answers = watch_answers(case)
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/watch", timeout=900)
    assert status == 200, f"見張りの読み出しが {status}: {body[:300]}"
    rows = {row["key"]: row for row in json.loads(body)["suspicions"]}
    done = []
    for key in case["watch_fixes"]:
        if key == "@made_tops":
            count = apply_made_tops(url, token, pid, answers.get("made_tops_at") or [])
            done.append(dict(key=key, count=count, details=[a["because"] for a in answers.get("made_tops_at") or []]))
            status, body = E.call(url, token, "GET", f"/api/projects/{pid}/watch", timeout=900)
            assert status == 200, f"見張りの読み出しが {status}: {body[:300]}"
            rows = {row["key"]: row for row in json.loads(body)["suspicions"]}
            continue
        if key == "@equipment":   # 設備基礎の質問に寸法と個数を答える（2026-11-22 C5・equipment_answers_file）
            result, entry = apply_equipment_answers(case, url, token, pid, rows)
            done.append(entry)
            rows = {item["key"]: item for item in result["suspicions"]}
            continue
        optional = key.startswith("?")
        key = key.lstrip("?")
        row = rows.get(key)
        if optional and row is None:
            # 「?」付きの鍵は、出ていれば答える（上の階の床板の候補のように、図面の読みしだいで出ない階がある）。
            # 出ていない事は記録に残す（黙って飛ばさない）
            done.append(dict(key=key, count=0, absent=True))
            continue
        assert row is not None and row.get("fix"), f"{case['id']}: 答える疑い {key} が出ていない"
        payload = {"key": key, "fingerprint": row["fingerprint"]}
        skip = []
        for answer in (answers.get("skip_at") or {}).get(key) or []:
            hits = [c["key"] for c in row["fix"].get("create") or []
                    if _inside(answer["at"], c["x0"], c["y0"], c["x1"], c["y1"])]
            assert len(hits) == 1, f"{key}: 作らない区画の点 {answer['at']} に当たる区画が {len(hits)}"
            skip += [hit for hit in hits if hit not in skip]   # 同じ区画の点が 2 つでも 1 回（API も 1 回に数える）
        if skip:
            payload["skip"] = skip
        status, body = E.call(url, token, "POST", f"/api/projects/{pid}/watch/fixes", payload, timeout=900)
        assert status == 200, f"見張りの「直す」が {status}: {body[:400]}"
        result = json.loads(body)
        fixed = result["fixed"]
        assert fixed["count"] == row["fix"]["count"] - len(skip), (key, fixed, row["fix"]["count"], len(skip))
        done.append(dict(key=key, count=fixed["count"], details=row.get("details"), skipped=len(skip)))
        # 次の答えは、直した後の見張りで指紋を取る（直すと別の疑いの中身が変わることがある）
        rows = {item["key"]: item for item in result["suspicions"]}
    return done


def bracket_compare(case, pid):
    """製品が読んだ図面の文字の手がかり（括弧つきの梁の符号）と、製品のコードを使わない数え方（bracket_check）を
    頁ごとに比べる。図面の文字を読んだ後に呼ぶ"""
    words = json.loads(E.psql(f"select coalesce(settings->'drawing_words', '{{}}'::jsonb)::text from projects "
                              f"where id = '{pid}'") or "{}")
    manifest = json.loads((SHELF / "drawings" / case["id"] / "manifest.json").read_text())
    pages = checked = 0
    differs, unbalanced = {}, {}
    for relative in manifest:
        drawing_id = Path(relative).stem
        record = words.get(drawing_id)
        if not record or not E.UPLOADS:
            continue
        independent = BC.check(str(Path(E.UPLOADS) / relative))
        checked += 1
        pages += len(independent)
        found = BC.compare(independent, record.get("pages") or {})
        if found:
            differs[drawing_id] = found
        for page, entry in independent.items():
            labels = collections.Counter()
            for key, count in entry["labels"].items():
                labels[key[:2]] += count
            loose = {kind: [glyphs, labels.get(kind, 0)] for kind, glyphs in entry["closing_glyphs"].items()
                     if glyphs != labels.get(kind, 0)}
            if loose:
                unbalanced.setdefault(drawing_id, {})[page] = loose
    return dict(drawings=checked, pages_with_brackets=pages, differs=differs,
                pages_differ=sum(len(v) for v in differs.values()),
                # 閉じ括弧の字が対にできた数より多い頁（梁でない符号の括弧・注記の文の括弧のことが多い。数だけ出す）
                pages_unbalanced=sum(len(v) for v in unbalanced.values()), unbalanced=unbalanced)


SLAB_HATCH_SQL = """
select json_build_object(
  'beams', coalesce((select json_agg(json_build_object(
      'drawing', m.source_drawing_id::text, 'page', m.source_page, 'floor', m.floor_id::text, 'x', m.pos_x, 'y', m.pos_y,
      'label', coalesce(m.ai_extracted #> '{{plan_read,input_evidence,label}}',
                        m.ai_extracted #> '{{input_evidence,raw_input_evidence,label}}',
                        m.ai_extracted #> '{{input_evidence,label}}')))
    from members m join floors f on f.id = m.floor_id
    where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false
      and m.type::text in ('GIR', 'BEM', 'FGB') and m.source_drawing_id is not null), '[]'::json),
  'slabs', coalesce((select json_agg(json_build_object(
      'id', m.id::text, 'floor', m.floor_id::text, 'name', m.name, 'x', m.pos_x, 'y', m.pos_y,
      'top', m.pos_z + m.height / 2))
    from members m join floors f on f.id = m.floor_id
    where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false and m.type::text in ('SLB', 'SLA')), '[]'::json),
  'floors', coalesce((select json_agg(json_build_object('id', id::text, 'name', name))
    from floors where project_id = '{pid}'), '[]'::json))
"""


FLOOR_BAYS_SQL = """
select json_build_object(
  'members', coalesce((select json_agg(json_build_object(
      'id', m.id::text, 'floor_id', m.floor_id::text, 'type', m.type::text, 'name', m.name, 'width', m.width,
      'depth', m.depth, 'height', m.height, 'pos_x', m.pos_x, 'pos_y', m.pos_y, 'pos_z', m.pos_z,
      'made', m.properties -> 'watch_fill' ->> 'part', 'adopted', coalesce(m.formwork_area_sfcgal, m.formwork_area)))
    from members m join floors f on f.id = m.floor_id
    where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false), '[]'::json),
  'floors', coalesce((select json_agg(json_build_object('id', id::text, 'name', name, 'elevation', elevation))
    from floors where project_id = '{pid}'), '[]'::json))
"""


# 採用値でない系統の物差し（2026-11-14・反省の台帳 20）: 積算式 A（formwork_area）と採用値の形の計算 B
# （formwork_area_sfcgal）の両方がある部材の差。棚は採用値と手計算の一致しか見ていなかったので、参考の値（A）が
# 岐阜の 1 階の柱 72 本で計 +385.78㎡ ずれても通った（壁打ちがコードを読んで気づいた）。毎回数え、前回より増えたら止める
# 差の分け方（2026-11-19 第 18 回・計画 A-3 の (d)）: 両方の計算の根拠の最新の行から、総面（A は箱の面＋空いた端・
# B は重なりを除いた立体の面）と接続の差し引きを取り、A − B ＝ 総面の差 −（A の差し引き − B の差し引き）に分ける。
# 差が増えた時に、面の数え方（端の小口・重なり）か接続の引き方かを棚が先に示す。根拠が無い部材は分けずに数える
AB_GAP_SQL = """
with a as (
  select distinct on (r.member_id) r.member_id, r.input_values as v from calculation_reasons r
  where r.project_id = '{pid}' and r.calculation_type = 'formwork' order by r.member_id, r.created_at desc
), b as (
  select distinct on (r.member_id) r.member_id, r.input_values as v from calculation_reasons r
  where r.project_id = '{pid}' and r.calculation_type = 'formwork_b' order by r.member_id, r.created_at desc
)
select coalesce(json_agg(json_build_object('type', m.type, 'a', m.formwork_area, 'b', m.formwork_area_sfcgal,
  'ag', a.v->>'gross_area', 'ad', a.v->>'deduction', 'bg', b.v->>'gross_faces_area', 'bd', b.v->>'contact_deduction')), '[]'::json)
from members m join floors f on f.id = m.floor_id
left join a on a.member_id = m.id left join b on b.member_id = m.id
where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false
  and m.formwork_area is not null and m.formwork_area_sfcgal is not null
"""


def ab_gap(pid):
    """種類ごとの、A と B の差が 0.01㎡ 以上の部材の数・A − B の和・差の絶対値の和（名前は書かない）。
    差のある部材の A − B を、総面の差（gross_a_minus_b_m2）と接続の差し引きの差（contact_b_minus_a_m2・B の方が多く
    引いた分）に分ける（和は部材ごとの丸めの分だけ A − B とずれる）。A の差し引きは壁・床板の開口を含み、B の総面は
    開口を除いた後なので、開口のある部材は開口の分が両方の列に反対の符号で入る（壁の総面の差が大きく見えるのはこのため）。
    根拠の行が無く分けられない部材は unsplit に数える"""
    rows = json.loads(E.psql(AB_GAP_SQL.format(pid=pid)) or "[]")
    by = {}
    for row in rows:
        diff = round(float(row["a"]) - float(row["b"]), 2)
        item = by.setdefault(row["type"], {"members": 0, "differ": 0, "a_minus_b_m2": 0.0, "abs_m2": 0.0})
        item["members"] += 1
        if abs(diff) >= 0.01:
            item["differ"] += 1
            item["a_minus_b_m2"] = round(item["a_minus_b_m2"] + diff, 2)
            item["abs_m2"] = round(item["abs_m2"] + abs(diff), 2)
            parts = [row.get(k) for k in ("ag", "ad", "bg", "bd")]
            if all(v is not None for v in parts):
                ag, ad, bg, bd = (float(v) for v in parts)
                item["gross_a_minus_b_m2"] = round(item.get("gross_a_minus_b_m2", 0.0) + ag - bg, 2)
                item["contact_b_minus_a_m2"] = round(item.get("contact_b_minus_a_m2", 0.0) + bd - ad, 2)
            else:
                item["unsplit"] = item.get("unsplit", 0) + 1
    return {"by_type": dict(sorted(by.items())), "differ": sum(v["differ"] for v in by.values()),
            "abs_m2": round(sum(v["abs_m2"] for v in by.values()), 2)}


LOWEST_COLUMN_SQL = """
with lc as (
  select distinct on (r.member_id) r.member_id, r.input_values as v
  from calculation_reasons r
  where r.project_id = '{pid}' and r.calculation_type = 'lowest_column'
  order by r.member_id, r.created_at desc
), fw as (
  select distinct on (r.member_id) r.member_id, r.input_values->'column_zones' as z
  from calculation_reasons r
  where r.project_id = '{pid}' and r.calculation_type = 'formwork_b' and r.input_values->'column_zones' is not null
  order by r.member_id, r.created_at desc
)
select json_build_object(
  'columns', (select count(*) from lc),
  'extended', (select count(*) from lc where coalesce((v->>'extension_volume_m3')::numeric, 0) > 0),
  'foundation_columns', (select count(*) from lc where coalesce((v->'foundation_column'->>'volume_m3')::numeric, 0) > 0),
  'extension_m2', (select round(coalesce(sum((z->'lowest_column_extension'->>'area_m2')::numeric), 0), 2) from fw),
  'extension_m3', (select round(coalesce(sum((v->>'extension_volume_m3')::numeric), 0), 3) from lc),
  'foundation_column_m2', (select round(coalesce(sum((z->'foundation_column'->>'area_m2')::numeric), 0), 2) from fw),
  'foundation_column_m3', (select round(coalesce(sum((v->'foundation_column'->>'volume_m3')::numeric), 0), 3) from lc),
  'base_slab_overlap_m3', (select round(coalesce(sum((v->>'base_slab_overlap_m3')::numeric), 0), 3) from lc))
"""


def lowest_column_summary(pid):
    """最下階の柱の延びた分と基礎柱の分（型枠・体積）、底盤と柱の両方に入る体積（基準 4)①）を、計算の根拠から足す
    （2026-11-14・計画「棚に別の数で出す」）。元請の基礎柱の量や体積と比べる時に、同じ前提かを見分ける材料"""
    data = json.loads(E.psql(LOWEST_COLUMN_SQL.format(pid=pid)) or "{}")
    return {k: (float(v) if isinstance(v, (int, float, str)) and k not in ("columns", "extended", "foundation_columns")
                else v) for k, v in data.items()}


VOLUME_CHECK_LINE = re.compile(r"体積の照合: 正味の立体 (\d+) 個のうち、箱の差の結果で測った (\d+) 個")
VOLUME_BOTH_LINE = re.compile(r"体積の照合（両方で測る）: 箱の差の結果で測った (\d+) 個を ST_Volume でも測った・"
                              r"差が 0\.001m³ を超えた部材 (\d+) 個・最大の差 ([0-9.]+)m³")


def volume_check():
    """全部の再計算の体積の照合の数（処理担当の記録の最後の行・2026-11-14 壁打ち）: 正味の立体の数・箱の差の結果で測った数・
    両方で測った数と、差が 0.001m³ を超えた部材の数・最大の差。覚えた体積で測る直しの独立の測り直しを毎回残す"""
    text_ = subprocess.run(["docker", "logs", E.N["worker"]], capture_output=True, text=True)
    text_ = text_.stdout + text_.stderr
    counts = VOLUME_CHECK_LINE.findall(text_)
    both = VOLUME_BOTH_LINE.findall(text_)
    out = dict(net=int(counts[-1][0]), box=int(counts[-1][1])) if counts else dict(net=None, box=None)
    if both:
        out.update(both_checked=int(both[-1][0]), both_over=int(both[-1][1]), both_max_m3=float(both[-1][2]))
    else:
        out.update(both_checked=None, both_over=None, both_max_m3=None)
    return out


def previous_volume_check(case_id):
    """記録（history.jsonl）の、この案件の一番新しい照合の数（無ければ None）"""
    if not HISTORY.exists():
        return None
    last = None
    for line in HISTORY.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("case") == case_id and isinstance(row.get("volume_check"), dict) and row["volume_check"].get("net"):
            last = dict(row["volume_check"], commit=row.get("commit"), stamp=row.get("stamp"))
    return last


def previous_ab_gap(case_id):
    """記録（history.jsonl）の、この案件の一番新しい A と B の差（無ければ None）"""
    if not HISTORY.exists():
        return None
    last = None
    for line in HISTORY.read_text(encoding="utf-8").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        for item in data.get("cases") or []:
            if item.get("case") == case_id and item.get("ab_gap"):
                last = {"commit": (data.get("commit") or "")[:7], "stamp": data.get("stamp"), **item["ab_gap"]}
    return last


def ab_gap_increase(now_gap, previous):
    """前回より増えた種類（差のある部材の数か、差の絶対値の和が 0.01㎡ を超えて増えた）"""
    if not previous:
        return []
    out = []
    for kind, item in now_gap["by_type"].items():
        before = (previous.get("by_type") or {}).get(kind) or {"differ": 0, "abs_m2": 0.0}
        if item["differ"] > before["differ"] or item["abs_m2"] > before["abs_m2"] + 0.01:
            out.append({"type": kind, "differ": (before["differ"], item["differ"]),
                        "abs_m2": (before["abs_m2"], item["abs_m2"])})
    return out


INNER_FACES_SQL = """
select json_build_object(
  'members', coalesce((select json_agg(json_build_object('id', m.id::text, 'type', m.type::text, 'name', m.name,
      'floor', f.name)) from members m join floors f on f.id = m.floor_id
      where f.project_id = '{pid}' and coalesce(m.is_deleted, false) = false), '[]'::json),
  'contacts', coalesce((select json_agg(json_build_object('id', x.member_id::text, 'contacts', x.input_values -> 'contacts'))
      from (select distinct on (r.member_id) r.member_id, r.input_values
              from calculation_reasons r join members m on m.id = r.member_id join floors f on f.id = m.floor_id
             where f.project_id = '{pid}' and r.calculation_type = 'formwork_b' and coalesce(m.is_deleted, false) = false
             order by r.member_id, r.created_at desc) x), '[]'::json))
"""


UNKNOWN_BASIS_SQL = """
select json_build_object('m2', coalesce(round(sum((c ->> 'contact_area')::numeric), 1), 0),
                         'beams', count(distinct x.member_id))::text
  from (select distinct on (r.member_id) r.member_id, r.input_values::jsonb as iv
          from calculation_reasons r join members m on m.id = r.member_id join floors f on f.id = m.floor_id
         where f.project_id = '{pid}' and r.calculation_type = 'formwork_b' and coalesce(m.is_deleted, false) = false
           and m.type::text in ('GIR', 'BEM') and m.location_type::text = 'ABOVE_GROUND'
         order by r.member_id, r.created_at desc) x,
       jsonb_array_elements(coalesce(x.iv -> 'contacts', '[]'::jsonb)) c
 where (c ->> 'deducted')::boolean and c ->> 'other_type' = 'SLB'
"""


def unknown_basis(pid):
    """元請の拾い方が分からない差（2026-11-14・壁打ちの決め 2）: 製品が梁（大梁・小梁）の側面から床板との取り合いとして
    引いた量（基準どおり・梁の側面は床板の下までの内法）。元請が梁成のままで拾っていれば、元請がこの量だけ多い。
    元請の答えが出るまで、製品の不足と分けて区分をそろえた比べに 1 行で出す（岐阜 1,784.9㎡・2026-11-14 の写しで検算）"""
    data = json.loads(E.psql(UNKNOWN_BASIS_SQL.format(pid=pid)) or "{}")
    return {"beam_side_slab_m2": float(data.get("m2") or 0), "beams": int(data.get("beams") or 0),
            "note": "製品は基準どおり梁の側面を床板の下までの内法で数える（床板との取り合いを引く）。"
                    "元請が梁成のままで拾ったかは元請に聞いている（答えが出るまで製品の不足と分ける）"}


def inner_faces(pid):
    """中の面の物差し（2026-11-14・反省の台帳 15）: 同じ種類の部材 A・B の組で、A の面の接触を引かずに型枠に数えた
    もの（1.0㎡ 以下の判定で残った所）。B の A への接触が B の端の面（mlit_edge_contact）か先の部材に切られた端
    （mlit_cut_face）なら「端が側面に取り付く（受ける側の面を数える＝正しい）」、B も側面なら「側面と側面（中の面・
    両方とも数えた）」（岐阜の見本 12 組で、切られた端を側面と取り違えない事を確かめた・2026-11-14）。端か側面かは
    製品の分け方（平面の長い向き）に従う（軸で決める直しの時に合わせて直す）。製品と手計算が同じ読みで数えると部材別の
    一致では出ないので、毎回この数を残す"""
    data = json.loads(E.psql(INNER_FACES_SQL.format(pid=pid)) or "{}")
    members = {m["id"]: m for m in data.get("members") or []}
    by = collections.defaultdict(list)
    for row in data.get("contacts") or []:
        for c in row.get("contacts") or []:
            if c.get("other_id") in members and row["id"] in members and not c.get("undetermined"):
                by[(row["id"], c["other_id"])].append(c)
    side_side, end_side, examples = {}, {}, {}
    side_side_deducted = 0.0   # 同じ組の側面と側面で、引いた接触（型枠に入っていない。数えすぎの量に足さない）
    for (a, b), rows in by.items():
        if members[a]["type"] != members[b]["type"]:
            continue
        attach_rules = ("mlit_edge_contact", "mlit_cut_face")   # 端の面・先の部材に切られた端（取り付く側）
        sides = [c for c in rows if c.get("deduction_rule") not in attach_rules]
        counted = [c for c in sides if not c.get("deducted")]
        back = by.get((b, a), [])
        b_end = any(c.get("deduction_rule") in attach_rules for c in back)
        b_side = any(c.get("deduction_rule") not in attach_rules for c in back)
        if b_side and not b_end:
            side_side_deducted += sum(float(c.get("contact_area") or 0) for c in sides if c.get("deducted"))
        if not counted:
            continue
        key = f"{members[a]['type']}:{members[a]['floor']}"
        area = sum(float(c.get("contact_area") or 0) for c in counted)
        target = side_side if (b_side and not b_end) else end_side
        n, m2 = target.get(key, (0, 0.0))
        target[key] = (n + 1, m2 + area)
        if target is side_side:
            examples.setdefault(key, []).append([members[a]["name"], members[b]["name"], round(area, 3)])
    pack = lambda d: {k: {"faces": n, "m2": round(m2, 2)} for k, (n, m2) in sorted(d.items(), key=lambda kv: -kv[1][1])}
    return dict(side_side=pack(side_side), end_side=pack(end_side),
                side_side_m2=round(sum(m2 for _n, m2 in side_side.values()), 2),
                side_side_deducted_m2=round(side_side_deducted, 2),
                detail={k: v[:10] for k, v in examples.items()})


def plan_union_area(rects):
    """長方形（x0, y0, x1, y1）の和の広さ。重なる所を 1 回だけ数える（x で区切った帯ごとに y の区間をまとめる）。
    高さの層に分けた増打ちは同じ平面に層が重なるので、層の平面を足すと二重に数える（2026-11-14・777.6 → 635.5㎡）"""
    xs = sorted({r[0] for r in rects} | {r[2] for r in rects})
    total = 0.0
    for left, right in zip(xs, xs[1:]):
        spans = sorted((r[1], r[3]) for r in rects if r[0] <= left and r[2] >= right)
        covered, end = 0.0, None
        for low, high in spans:
            if end is None or low > end:
                covered += high - low
                end = high
            elif high > end:
                covered += high - end
                end = high
        total += covered * (right - left)
    return total


def upstand_boxes(members, floors):
    """作った増打ちの箱（x0, y0, x1, y1, z0, z1・高さは階の高さを足した絶対値）"""
    elevation = {f["id"]: float(f["elevation"] or 0) for f in floors}
    boxes = []
    for m in members:
        if m.get("made") != "upstand":
            continue
        w, d, h = float(m["width"]), float(m["depth"]), float(m["height"])
        x, y = float(m["pos_x"]), float(m["pos_y"])
        z = elevation.get(m["floor_id"], 0.0) + float(m["pos_z"])
        boxes.append((x - w / 2, y - d / 2, x + w / 2, y + d / 2, round(z - h / 2, 4), round(z + h / 2, 4)))
    return boxes


def box_union_volume(boxes):
    """箱の和の体積。重なる所（交差する基礎梁の上の増打ちの四角など）を 1 回だけ数える（高さの区間ごとに平面の和 × 高さ・
    2026-11-14 のレビュー: 箱の体積を足していて、交差の四角を二重に数えていた）"""
    cuts = sorted({b[4] for b in boxes} | {b[5] for b in boxes})
    return sum(plan_union_area([b[:4] for b in boxes if b[4] <= low + 1e-6 and b[5] >= high - 1e-6]) * (high - low)
               for low, high in zip(cuts, cuts[1:]))


def upstand_sides_estimate(members, floors, step=0.05):
    """増打ちの側面の独立の見込み（2026-11-14）: 作った増打ちを高さの層ごとに升目（step m）に塗り、塗った形の外周の長さ ×
    層の高さを足す。部材の分け方に左右されない（中の面は数えない）。ほかの部材に接する所も数えるので、製品の型枠より
    少し多めの上限になる"""
    boxes = upstand_boxes(members, floors)
    levels = sorted({b[4] for b in boxes} | {b[5] for b in boxes})
    total = 0.0
    for low, high in zip(levels, levels[1:]):
        cells = set()
        for x0, y0, x1, y1, z0, z1 in boxes:
            if z0 <= low + 1e-6 and z1 >= high - 1e-6:
                for i in range(round(x0 / step), round(x1 / step)):
                    for j in range(round(y0 / step), round(y1 / step)):
                        cells.add((i, j))
        edges = sum(1 for i, j in cells for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (i + di, j + dj) not in cells)
        total += edges * step * (high - low)
    return round(total, 2)


def floor_bays_compare(case, pid):
    """1 階の床（2026-11-13・1 階の床の段）: 製品のコードを使わない区画の数え（floor_bays_check・梁・柱の外形を升目に塗る）と、
    製品の 1 階の床板（見張りの答えで作った床板を含む）を区画ごとに比べる。区画の広さ（梁の面から面）と、区画を製品の
    床板が覆う割合。覆われていない区画（穴）は位置と広さを非公開の詳細に残す"""
    floor_name = (case.get("floor_bays") or {}).get("floor")
    data = json.loads(E.psql(FLOOR_BAYS_SQL.format(pid=pid)) or "{}")
    members, floors = data.get("members") or [], data.get("floors") or []
    base = [m for m in members if m.get("made") != "slab"]          # 区画は、見張りで作った床板を除いた形で数える
    result = FB.floor_bays(base, floors, floor_name)
    if result.get("error"):
        return {"error": result["error"]}
    target = next((f for f in floors if f["name"] == floor_name), None)
    slabs = [m for m in members if m.get("type") in ("SLB", "SLA") and target and m.get("floor_id") == target["id"]]

    def rect(m):
        w, d = float(m["width"] or 0), float(m["depth"] or 0)
        return (float(m["pos_x"]) - w / 2, float(m["pos_y"]) - d / 2, float(m["pos_x"]) + w / 2, float(m["pos_y"]) + d / 2)

    rects = [rect(m) for m in slabs if m.get("width") and m.get("depth")]
    holes, covered_total = [], 0.0
    for region in result["regions"]:
        x0, y0, x1, y1 = region["bbox"]
        box_area = max((x1 - x0) * (y1 - y0), 1e-9)
        cover = sum(max(0.0, min(x1, r[2]) - max(x0, r[0])) * max(0.0, min(y1, r[3]) - max(y0, r[1])) for r in rects)
        share = min(cover / box_area, 1.0)
        covered_total += region["area"] * share
        if share < 0.5:
            holes.append(dict(area=region["area"], bbox=region["bbox"], share=round(share, 3)))
    made = [m for m in slabs if m.get("made") == "slab"]
    # 増打ち（基礎梁と床板の間の答え「つながる」で作った部材）: 平面の広さ＝床板の底が増打ちに接して型枠から外れる広さ
    # （高さの層が重なる所は 1 回）、型枠（側面）・体積。答え「注記どおり（離れたまま）」との差の見込みは、型枠が
    # 平面の広さ − 増打ちの型枠、コンクリートが − 増打ちの体積
    upstands = [m for m in members if m.get("made") == "upstand"]
    upstand_plan = plan_union_area([rect(m) for m in upstands if m.get("width") and m.get("depth")])
    upstand_adopted = sum(float(m["adopted"] or 0) for m in upstands)
    return dict(floor=floor_name, step_m=result["step_m"], regions=len(result["regions"]), expected_m2=result["total"],
                covered_m2=round(covered_total, 2), holes=len(holes), hole_m2=round(sum(h["area"] for h in holes), 2),
                product_slabs=len(slabs), made_slabs=len(made),
                made_plan_m2=round(sum(float(m["width"]) * float(m["depth"]) for m in made), 2),
                made_adopted_m2=round(sum(float(m["adopted"] or 0) for m in made), 2),
                upstands=len(upstands), upstand_plan_m2=round(upstand_plan, 2),
                upstand_adopted_m2=round(upstand_adopted, 2),
                upstand_volume_m3=round(box_union_volume(upstand_boxes(members, floors)), 3),
                apart_minus_joined_m2=round(upstand_plan - upstand_adopted, 2),
                upstand_sides_estimate_m2=upstand_sides_estimate(members, floors) if upstands else 0.0,
                detail=sorted(holes, key=lambda h: -h["area"])[:200])


def slab_hatch_compare(case, pid):
    """床板の天端: 伏図の凡例の網掛け（製品のコードを使わない読み・slab_hatch_check）と、製品の床板の天端を床板ごとに比べる
    （2026-11-13・反省の台帳 12）。床板の中心を、同じ頁の梁の符号の文字の位置と梁の中心から求めた 1 次の変換で頁に写す"""
    data = json.loads(E.psql(SLAB_HATCH_SQL.format(pid=pid)) or "{}")
    floors = {f["id"]: f["name"] for f in data.get("floors") or []}
    manifest = json.loads((SHELF / "drawings" / case["id"] / "manifest.json").read_text())
    pages_out, private = [], []
    for relative in manifest:
        drawing_id = Path(relative).stem
        path = Path(E.UPLOADS or "") / relative
        if not E.UPLOADS or path.suffix.lower() != ".pdf":
            continue
        for number in SH.legend_pages(str(path)):
            beams = [b for b in data.get("beams") or [] if b["drawing"] == drawing_id and b["page"] == number
                     and isinstance(b.get("label"), dict) and b["label"].get("x") is not None]
            if not beams:
                continue
            floor_id = collections.Counter(b["floor"] for b in beams).most_common(1)[0][0]
            try:   # 照合の補助なので、変換が解けない（梁が 1 列）・頁が読めない時は、その頁を飛ばした記録にして先へ進む
                coef, residual = SH.fit_affine([((b["x"], b["y"]), (b["label"]["x"], b["label"]["y"])) for b in beams])
                page = SH.Page(str(path), number)
            except (ValueError, subprocess.SubprocessError, OSError) as exc:
                pages_out.append(dict(drawing=drawing_id[:8], page=number, floor=floors.get(floor_id), beams=len(beams),
                                      skipped=f"{type(exc).__name__}: {str(exc)[:200]}"))
                continue
            entry = dict(drawing=drawing_id[:8], page=number, floor=floors.get(floor_id), beams=len(beams),
                         residual=residual, legend=[(r["value"], r["pattern"]) for r in (page.legend or {}).get("rows") or []])
            if coef is None or not (page.legend or {}).get("usable"):
                entry["skipped"] = "変換か凡例が使えない"
                pages_out.append(entry)
                continue
            by_value, mismatch, outside = collections.Counter(), collections.Counter(), 0
            for slab in (s for s in data.get("slabs") or [] if s["floor"] == floor_id):
                if slab.get("top") is None or slab.get("x") is None or slab.get("y") is None:
                    outside += 1        # 高さか位置の無い床板（見張りも使わない）は比べない
                    continue
                fx, fy = SH.to_page(coef, slab["x"], slab["y"])
                if not (0 <= fx <= 1 and 0 <= fy <= 1):
                    outside += 1
                    continue
                row = page.value_at(fx, fy)
                if row is None:
                    continue
                by_value[row["value"]] += 1
                if abs(float(slab["top"]) - row["offset_m"]) > 0.005:
                    mismatch[row["value"]] += 1
                    private.append(dict(page=number, id=slab["id"], name=slab["name"], top=round(float(slab["top"]), 4),
                                        expected=row["value"], at=[round(fx, 4), round(fy, 4)]))
            entry.update(slabs=sum(by_value.values()), by_value=dict(by_value), mismatch=dict(mismatch),
                         mismatches=sum(mismatch.values()), outside=outside)
            pages_out.append(entry)
    return dict(pages=pages_out, mismatches=sum(p.get("mismatches", 0) for p in pages_out), detail=private)


def readiness(url, token, pid):
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/readiness", timeout=300)
    assert status == 200, body[:400]
    items = {i.get("key"): i for i in json.loads(body).get("items", [])}
    base = items.get("base_slab_candidates") or {}
    return {"calculation_settings": (items.get("calculation_settings") or {}).get("settings"),
            "base_slab_candidates": base.get("count"),
            "base_slab_candidate_ids": [m.get("id") for m in base.get("members") or [] if m.get("id")]}


def question_counts(url, token, pid):
    """質問の一覧（GET /questions）の数（2026-11-24・決定 14 の (3)・読取のハーネス段 0 の 5）。中身は残さない（件数だけ）。

    この案件の写しは計算まで済んだ状態なので、取込の直後の数ではない（取込の直後は reading-harness/import_runs.sh で測る）
    """
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/questions", timeout=600)
    if status == 404:
        return None   # 質問の一覧の無い版
    assert status == 200, body[:400]
    got = json.loads(body)
    return {**got["summary"], "by_stage": {str(s["stage"]): [s["open"], s["total"]] for s in got["stages"]},
            "failed_sources": len(got.get("failed_sources") or [])}


CLASS_LOCATION_SQL = """
with latest as (
  select distinct on (r.member_id) r.member_id, r.input_values
    from calculation_reasons r join members m on m.id = r.member_id join floors f on f.id = m.floor_id
   where f.project_id = '{pid}' and r.calculation_type = 'formwork_b' and not coalesce(m.is_deleted, false)
   order by r.member_id, r.created_at desc),
mem as (
  select m.id::text as id, m.type::text as type, m.name, m.floor_id::text as floor_id, m.location_type::text as location,
         f.elevation + m.pos_z + m.height / 2 as top, coalesce(m.formwork_area_sfcgal, m.formwork_area) as adopted,
         (l.input_values -> 'bottom_formwork' ->> 'net_area_m2')::float as bottom
    from members m join floors f on f.id = m.floor_id left join latest l on l.member_id = m.id
   where f.project_id = '{pid}' and not coalesce(m.is_deleted, false))
select json_build_object(
  'members', (select coalesce(json_agg(row_to_json(mem)), '[]'::json) from mem),
  'rules', (select settings -> 'face_class_rules' from projects where id = '{pid}'),
  'lowest_column_floor', (select min(f.elevation) from members m join floors f on f.id = m.floor_id
                           where f.project_id = '{pid}' and m.type = 'COL' and not coalesce(m.is_deleted, false)))
"""


def class_location_check(pid, readiness_record):
    """区分と部位の見比べ（2026-11-14・壁打ちの決め・反省の台帳 16）: 合計を動かす未回答と、内訳の行だけを動かす区分・部位の
    分け方を、毎回量つきで出す。(1) 答えていない底盤の候補（積算準備）と、その底面の型枠（答える前は型枠に数えている）
    (2) 区分の決まり（face_class_rules）が当たる階・種類で、符号が決まりに無い床板の底面 (3) 柱の最も低い階の床より下に
    天端がある、部位が地上部の部材（基礎梁の間の 1 階の床の小梁・底盤など。部位の分け方は基準で決まらない所を含む）"""
    data = json.loads(E.psql(CLASS_LOCATION_SQL.format(pid=pid)) or "{}")
    members = data.get("members") or []
    by_id = {m["id"]: m for m in members}
    ids = (readiness_record or {}).get("base_slab_candidate_ids") or []
    base = [by_id[i] for i in ids if i in by_id]
    outside = collections.defaultdict(lambda: [0, 0.0])
    for rule in data.get("rules") or []:
        names, types, floors = set(rule.get("names") or []), set(rule.get("types") or []), set(rule.get("floors") or [])
        if not names or rule.get("face") != "bottom":
            continue
        for m in members:
            if (not types or m["type"] in types) and (not floors or m["floor_id"] in floors) and m["name"] not in names:
                item = outside[(rule.get("id"), rule.get("class"), m["name"])]
                item[0] += 1
                item[1] += float(m.get("bottom") or 0)
    lowest = data.get("lowest_column_floor")
    below = collections.defaultdict(lambda: [0, 0.0])
    if lowest is not None:
        for m in members:
            if m["location"] == "ABOVE_GROUND" and m["type"] != "COL" and m.get("top") is not None \
                    and float(m["top"]) <= float(lowest) + 0.002:
                item = below[m["type"]]
                item[0] += 1
                item[1] += float(m.get("adopted") or 0)
    return dict(
        base_unanswered=len(base), base_bottom_m2=round(sum(float(m.get("bottom") or 0) for m in base), 2),
        outside_rules=[dict(rule=k[0], cls=k[1], name=k[2], slabs=n, bottom_m2=round(a, 2))
                       for k, (n, a) in sorted(outside.items(), key=lambda kv: -kv[1][1])],
        below_lowest_floor=dict(level_m=lowest, by_type={k: dict(members=n, adopted_m2=round(a, 2))
                                                        for k, (n, a) in sorted(below.items(), key=lambda kv: -kv[1][1])}))


def check_settings(case, settings):
    """手計算の設定が、製品が使う案件の設定と同じこと（違う設定で比べない）"""
    effective = {key: (item or {}).get("value") for key, item in (settings or {}).items()}
    options = case["handcalc"]
    expected = {"structure_type": options["structure"], "same_type_order": options["order"],
                "foundation_beam_column": options["fgb_column"], "cross_floor_contacts": True}
    differs = {k: (effective.get(k), v) for k, v in expected.items() if effective.get(k) != v}
    assert not differs, f"{case['id']}: 手計算と製品の設定が違う {differs}"


def recalc(url, token, pid):
    E.psql(f"UPDATE projects SET calculation_stale_at = now(), "
           f"calculation_stale_reason = '答えの棚（隔離環境）: 今の版で全部を計算する' WHERE id = '{pid}'")
    since = E.psql(REASONS_MAX_SQL.format(pid=pid))
    status, body = E.call(url, token, "POST", f"/api/projects/{pid}/calculation/recalc")
    assert status == 202, body[:400]
    accepted = json.loads(body)
    started, task = time.monotonic(), {}
    while time.monotonic() - started < 7200:
        code, body = E.call(url, token, "GET", f"/api/spatial-calc/tasks/{accepted['task_id']}", timeout=30)
        task = json.loads(body) if code == 200 else {"status": f"HTTP {code}"}
        if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
            break
        time.sleep(2)
    unlocked = int(E.psql(UNLOCKED_SQL.format(pid=pid)) or 0)
    missing = int(E.psql(NOT_REWRITTEN_SQL.format(pid=pid, since=since)) or 0)
    return dict(status=str(task.get("status")), seconds=round(time.monotonic() - started, 1),
                error=str(task.get("error"))[:400] if task.get("error") else None,
                unlocked_members=unlocked, not_rewritten_members=missing,
                full_recalc_confirmed=unlocked > 0 and missing == 0,
                # 計算の処理が壁の答えから作った・直した・消した壁の数（2026-11-19 段A。答えの無い案件は skipped）
                wall_answers=((task.get("result") or {}).get("wall_answers")
                              if isinstance(task.get("result"), dict) else None))


def product_rows(pid, auth):
    rows = json.loads(E.psql(E.SNAPSHOT_SQL.format(ids=f"'{pid}'")) or "[]")
    b_types = set(auth["b_types"])
    for row in rows:
        value = E.adopted(row, b_types)
        row["adopted"] = None if value is None else str(E.jis(value))
    return rows


def handcalc(case, pid):
    """独立の手計算。入力（部材の入力の形）・手計算のコード・設定が前と同じなら、前の出力を使う"""
    rows = json.loads(E.psql(HAND_ROWS_SQL.format(pid=pid), timeout=600) or "[]")
    options = case["handcalc"]
    # 手計算が扱わない種類（例: 答えで作った両面の壁 HRW）は手計算に渡さず、部材の一致では「手計算に無い」として
    # 件数を残す（2026-11-24 第 101 回・実画面の流れの写しを土台にした比べ）。黙って一致にしない
    skip = set(case.get("handcalc_skip_types") or [])
    rows = [r for r in rows if r.get("type") not in skip]
    key = hashlib.sha256(json.dumps(rows, sort_keys=True).encode() + HC_SHA256.encode()
                         + json.dumps(options, sort_keys=True).encode()).hexdigest()
    path = SHELF / "handcalc" / f"{case['id']}-{key[:16]}.json"
    if path.exists():
        return json.loads(path.read_text()), True
    HC.PRECISION = options.get("precision", "mm")
    HC.COLUMN_THROUGH = options["fgb_column"] == "column_through"
    started = time.monotonic()
    members = HC.run(rows, options["structure"], options["order"], None, False)
    data = dict(options=options, handcalc_sha256=HC_SHA256, rows=len(rows),
                seconds=round(time.monotonic() - started, 1), members=members)
    write_private(path, data)
    return data, False


def compare_members(rows, hand):
    product = {r["id"]: r for r in rows}
    summary = dict(n=0, match=0, mismatch=0, no_value=0, not_in_handcalc=0, by_type={},
                   product_total=Decimal(0), expected_total=Decimal(0))
    detail, seen = [], set()
    for m in hand["members"]:
        seen.add(m["id"])
        p = product.get(m["id"], {})
        value, expected = p.get("adopted"), m.get("expected")
        if expected is None or value is None:
            verdict = "no_value"
        else:
            verdict = "match" if Decimal(value) == Decimal(expected) else "mismatch"
        summary["n"] += 1
        summary[verdict] += 1
        by_type = summary["by_type"].setdefault(m["type"], {"n": 0, "match": 0})
        by_type["n"] += 1
        by_type["match"] += verdict == "match"
        summary["expected_total"] += Decimal(expected) if expected is not None else 0
        summary["product_total"] += Decimal(value) if value is not None else 0
        if verdict != "match":
            detail.append(dict(id=m["id"], type=m["type"], name=m["name"], floor=m.get("floor"),
                               expected=expected, raw=m.get("raw"), product=value, verdict=verdict))
    missing = [r for r in rows if r["id"] not in seen]
    summary["not_in_handcalc"] = len(missing)
    detail += [dict(id=r["id"], type=r["type"], name=r["name"], product=r["adopted"], verdict="not_in_handcalc")
               for r in missing]
    summary["product_total"] = str(summary["product_total"])
    summary["expected_total"] = str(summary["expected_total"])
    return summary, detail


def compare_answer(case, url, token, pid, members_total):
    """元請の内訳との比べ（帳票と同じ読み取り専用の経路。区分の決まりと実績は案件に入っているものをそのまま使う）"""
    bill = json.loads((SHELF / case["bill"]["path"]).read_text(encoding="utf-8"))
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/export/internal-breakdown/rows", timeout=1800)
    assert status == 200, f"内訳書の行の読み出しが {status}: {body[:300]}"
    breakdown = json.loads(body)
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/accuracy-check", timeout=1800)
    assert status == 200, f"実績照合の読み出しが {status}: {body[:300]}"
    accuracy = json.loads(body)
    bill_by_class = collections.defaultdict(Decimal)
    for row in bill["rows"]:
        if row.get("area_m2") is not None:
            bill_by_class[row.get("class") or "UNCLASSIFIED"] += Decimal(str(row["area_m2"]))
    bill_total = sum(bill_by_class.values(), Decimal(0))
    assert bill_total > 0, f"{case['id']}: 元請の内訳に面積の行が無い"
    product_by_class = {item["code"]: Decimal(str(item.get("formwork_area") or 0))
                        for item in breakdown.get("by_class") or []}
    report_total = Decimal(str(breakdown.get("total_formwork") or 0))
    classes = []
    for code in sorted(set(bill_by_class) | set(product_by_class),
                       key=lambda c: (CLASS_ORDER.index(c) if c in CLASS_ORDER else 99, c)):
        target, value = bill_by_class.get(code), product_by_class.get(code, Decimal(0))
        classes.append(dict(code=code, name=CLASS_NAMES.get(code, code), bill=None if target is None else str(target),
                            product=str(value), ratio=float(round(value / target, 4)) if target else None,
                            shortfall=str(max(Decimal(0), target - value)) if target else "0"))
    # 帳票が未確定のまま（未計算・古い数字）なら、割合は確定した数字ではない（表に必ず出す）
    completion = breakdown.get("completion") or {}
    coverage = completion.get("drawing_coverage") or {}
    report_state = dict(status=completion.get("status"), excluded=int(completion.get("excluded_count") or 0),
                        unconfirmed=int(completion.get("unconfirmed_count") or 0),
                        pending_pages=int(coverage.get("pending_page_count") or 0),
                        failed_pages=int(coverage.get("failed_page_count") or 0),
                        stale=breakdown.get("stale_warning") is not None,
                        report_status=breakdown.get("report_status"))
    report_state["settled"] = (report_state["status"] != "partial" and not report_state["excluded"]
                               and not report_state["stale"])
    return dict(bill_total=str(bill_total), product_total=str(report_total), product_total_members=str(members_total),
                ratio=float(round(report_total / bill_total, 4)), shortfall=str(max(Decimal(0), bill_total - report_total)),
                classes=classes, report_state=report_state, accuracy_rows=accuracy.get("rows"),
                aligned=aligned_classes(bill, accuracy.get("rows") or []))


def aligned_classes(bill, accuracy_rows):
    """区分をそろえた比べ（2026-11-14）: 在来の型枠（普通・打放・化粧打放・曲面）は部位ごとにまとめ、デッキ・断熱兼用は
    そのまま。打放・化粧打放の区分は意匠図の仕上げで決まり、製品は分けない（見張りが知らせる）ので、区分ごとの比だけでは
    量の過不足が読めない。量の過不足（どの部位が多い・少ないか・相殺が無いか）はこの比べで読む"""
    by_name = {name: code for code, name in CLASS_NAMES.items()}

    def group(code, location):
        if code in CONVENTIONAL:
            return f"在来（普通・打放・化粧打放・曲面）{LOCATION_NAMES.get(location, location or '')}"
        return CLASS_NAMES.get(code, code)

    bill_groups, product_groups = collections.defaultdict(Decimal), collections.defaultdict(Decimal)
    for row in bill["rows"]:
        if row.get("area_m2") is not None:
            bill_groups[group(row.get("class"), row.get("location"))] += Decimal(str(row["area_m2"]))
    for row in accuracy_rows:
        label = str(row.get("label") or "")
        if row.get("system") is None or label == "合計":
            continue
        name, _sep, location_name = label.partition(" ")
        code = by_name.get(name)
        if code is None:
            # 名前で区分が決まらない行（案件で付けた区分の名前・特殊な型枠）は捨てずに、行の名前のまま別の群にする
            # （黙って 0 にすると、その群が不足に見える・2026-11-14 のレビュー）
            if Decimal(str(row["system"])) != 0:
                product_groups[f"（製品の行の名前のまま）{label}"] += Decimal(str(row["system"]))
            continue
        location = next((k for k, v in LOCATION_NAMES.items() if v == location_name), location_name)
        product_groups[group(code, location if code in CONVENTIONAL else None)] += Decimal(str(row["system"]))
    out = []
    for key in sorted(set(bill_groups) | set(product_groups)):
        bill_value, product_value = bill_groups.get(key, Decimal(0)), product_groups.get(key, Decimal(0))
        out.append(dict(group=key, bill=str(bill_value), product=str(product_value), diff=str(product_value - bill_value),
                        ratio=float(round(product_value / bill_value, 4)) if bill_value else None))
    return out


def evidence(url, token, pid, rows):
    """値の出どころ（根拠の弱い数量の件数と㎡）。製品の部品と、製品のコードを使わない数え方を値ごとに突き合わせる"""
    found = evidence_coverage.measure(E.psql, pid)
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/value-sources?all_members=true", timeout=600)
    if status != 200:
        raise RuntimeError(f"値の出どころの API が {status}")
    body = json.loads(body)
    differs = evidence_coverage.compare(found, body["members"])
    mine = evidence_coverage.summary(found, {r["id"]: r["adopted"] for r in rows})
    theirs = {g["group"]: {"members": g["members"], "area_m2": f"{g['area_m2']:.2f}"} for g in body["summary"]["groups"]}
    totals = [g for g in mine if mine[g]["members"] != theirs[g]["members"]
              or abs(Decimal(mine[g]["area_m2"]) - Decimal(theirs[g]["area_m2"])) > Decimal("0.05")]
    reports = report_evidence.measure(lambda path: E.call(url, token, "GET", path, timeout=600), pid, found, mine,
                                      {r["id"]: r["adopted"] for r in rows})
    return dict(groups=mine, product_groups=theirs, values=body["summary"]["values"], differ=len(differs), totals_differ=totals,
                reports=reports, detail=differs[:50])


def self_flagged(url, token, pid, answer):
    """ソフトが正解を見ずに出した「見落としの疑い」の見込みの合計（見張りの API・計画の追記 9）。

    見張りの API が無い版（見張りより前の版を流す時）は「見張り無し・0㎡」。元請の内訳がある案件は、元請の不足に
    対する割合と、見込みの幅が不足を含むかも出す
    """
    status, body = E.call(url, token, "GET", f"/api/projects/{pid}/watch", timeout=900)
    shortfall = float(answer["shortfall"]) if answer else None
    if status == 404:
        return dict(watches=0, flagged_low_m2=0.0, flagged_high_m2=0.0, unknown=0, unresolved=0, note="見張り無し",
                    share_low=(0.0 if shortfall else None), share_high=(0.0 if shortfall else None),
                    contains_shortfall=(False if shortfall else None), kinds={}, detail=[])
    assert status == 200, f"見張りの読み出しが {status}: {body[:300]}"
    watch = json.loads(body)
    totals = watch["totals"]
    low, high = float(totals["flagged_low_m2"] or 0), float(totals["flagged_high_m2"] or 0)
    kinds = collections.Counter(row["kind"] for row in watch["suspicions"])
    return dict(watches=totals["count"], flagged_low_m2=low, flagged_high_m2=high, unknown=totals["unknown"],
                unresolved=totals["unresolved"], note=f"見張り {watch.get('version')}",
                share_low=(round(low / shortfall, 4) if shortfall else None),
                share_high=(round(high / shortfall, 4) if shortfall else None),
                contains_shortfall=(low <= shortfall <= high if shortfall else None), kinds=dict(kinds),
                checks={result: sum(1 for c in watch["checks"] if c["result"] == result)
                        for result in ("ok", "suspect", "skipped")},
                # 天端の見張りの確かめた項目の文（非公開の詳細だけ。頁ごとの読めた数・取れない範囲の理由を照らす）
                check_lines=[{k: c.get(k) for k in ("watch", "target", "result", "detail")} for c in watch["checks"]
                             if c.get("watch") in ("slab_legend", "slab_tops", "beam_tops")],
                # 拾いこぼし（2026-11-20・翔さん決定 2026-11-19 23:xx の 2）: 合計と頁の役割と、番号ごとの既定・不明の数
                # （階の名前を持たない形）。階ごとの行は非公開の詳細にだけ（pickup_rows）
                pickup=pickup_summary(watch.get("pickup")),
                # 数えすぎの側（2026-11-21・行ごとの差の道具が「多い」差に当てる）: 種類・題・量だけ（部材の名前を持たない）
                overcount=[{k: item.get(k) for k in ("kind", "key", "title", "count", "over_low_m2", "over_high_m2",
                                                     "unknown_count")}
                           for item in (watch.get("overcount") or {}).get("items") or []],
                pickup_rows=(watch.get("pickup") or {}).get("rows"),
                # 部材の名前を含まない要約（鍵・題・見込み・状態）。非公開の詳細にだけ置く。鍵は棚の答え（watch_fixes）を
                # 足す時に使う（2026-11-13・床板の天端の質問）
                detail=[{**{k: row.get(k) for k in ("key", "kind", "title", "low_m2", "high_m2", "state", "convention")},
                         # 直せる疑いは、直す部材の番号と内訳も（非公開。床板の網掛けの読みと床板ごとに照らす）
                         **({"fix_ids": [m["id"] for m in (row.get("fix") or {}).get("members") or []],
                             "details": row.get("details")} if row.get("fix") else {})}
                        for row in watch["suspicions"]])


def pickup_summary(pickup):
    """見張りの拾いこぼしの数え（watches/pickup.py）を、番号ごとにまとめる。見張りに無い版は None"""
    if not pickup:
        return None
    by_code = {}
    for row in pickup.get("rows") or []:
        item = by_code.setdefault(row["code"], {"default": 0, "missing": 0, "members_m2": 0.0, "sections": 0,
                                                "high_m2": None})
        item[row["state"]] = item.get(row["state"], 0) + row["count"]
        item["members_m2"] = round(item["members_m2"] + float(row["members_m2"] or 0), 2)
        item["sections"] += row.get("sections") or 0
        if row.get("high_m2") is not None:
            item["high_m2"] = round((item["high_m2"] or 0.0) + row["high_m2"], 2)
    return {"totals": pickup.get("totals"), "pages": pickup.get("pages"), "by_code": by_code}


def previous_run(case, stamp, commit, digest):
    """前回: 同じ案件の棚の結果のうち、今の版の祖先の版で流したもの（枝の確かめ・守りを外した版は前回にしない）。
    仮定の写し（compare_with）は、比べる相手の案件の、同じ版か祖先の版の全部の再計算と比べる（仮定の効きだけを見るため）"""
    against = case.get("compare_with") or case["id"]
    runs = sorted(p for p in (SHELF / "runs").glob(f"*/{against}.json") if p.parent.name < stamp)
    for path in reversed(runs):
        data = json.loads(path.read_text())
        if data.get("error") or not data.get("summary") or not is_ancestor(data["commit"], commit):
            continue
        if against != case["id"] and data.get("mode") != "full":
            continue
        other = " ・案件の定義が違う" if against == case["id"] and data.get("case_digest") not in (None, digest) else ""
        name = "" if against == case["id"] else f"{against} の"
        return f"棚 {name}{path.parent.name}（{data['commit'][:7]}{other}）", data.get("adopted") or {}, data
    baseline = case.get("baseline")
    if baseline:
        rows = json.loads((BACKUPS / baseline["product"]).read_text())["rows"]
        adopted = {r["id"]: r.get("adopted") for r in rows if r.get("project_id") == case["project"]}
        return baseline["label"], adopted, None
    return None, None, None


def match_renumbered(before, after, before_keys, after_keys):
    """番号が片方にだけある部材（見張りの答えで作り直した床板・増打ち）を組にする → ({前の番号: 今の番号}, 当て方)。
    両方の記録に中身の鍵があれば鍵で当てる（値が変わっていれば変化に数える）。前の記録に鍵が無ければ、同じ値どうしを組にする
    （値の違う物は組にしない＝消えた部材と増えた部材として変化に数える）"""
    gone, new = sorted(set(before) - set(after)), sorted(set(after) - set(before))
    if not gone or not new:
        return {}, None
    use_keys = bool(before_keys) and bool(after_keys)
    buckets = collections.defaultdict(list)
    for i in new:
        buckets[after_keys.get(i) if use_keys else after.get(i)].append(i)
    pairs = {}
    for i in gone:
        token = before_keys.get(i) if use_keys else before.get(i)
        if token is not None and buckets.get(token):
            pairs[i] = buckets[token].pop(0)
    return pairs, ("鍵" if use_keys else "値の並び")


def compare_previous(case, stamp, commit, digest, adopted, members, answer, keys=None):
    label, before, data = previous_run(case, stamp, commit, digest)
    if label is None:
        return dict(against=None), []
    pairs, how = match_renumbered(before, adopted, (data or {}).get("member_keys") or {}, keys or {})
    paired_new = set(pairs.values())
    rest = (set(before) | set(adopted)) - set(pairs) - paired_new
    changed = sorted(i for i in rest if before.get(i) != adopted.get(i))
    moved = sorted((old, new) for old, new in pairs.items() if before.get(old) != adopted.get(new))
    out = dict(against=label, changed_members=len(changed) + len(moved))

    def number(value):
        return Decimal(str(value)) if value not in (None, "") else Decimal(0)
    # 変わった部材の採用値の差の合計（㎡。値が無い側は 0 として数え、無くなった・増えた部材も含む）
    out["changed_m2"] = float(sum((number(adopted.get(i)) - number(before.get(i)) for i in changed), Decimal(0))
                              + sum((number(adopted.get(new)) - number(before.get(old)) for old, new in moved), Decimal(0)))
    if pairs:
        out.update(renumbered=len(pairs), renumbered_by=how)
    if data:
        out["match_delta"] = members["match"] - data["summary"]["members"]["match"]
        if answer and data["summary"].get("answer"):
            out["ratio_delta"] = round(answer["ratio"] - data["summary"]["answer"]["ratio"], 4)
    return out, ([dict(id=i, before=before.get(i), after=adopted.get(i)) for i in changed]
                 + [dict(id=new, before_id=old, before=before.get(old), after=adopted.get(new)) for old, new in moved])


def _amount_number(value) -> str:
    """量の数の書き方（製品の watches/core.py の amount_number と同じ決まり）"""
    number = float(value or 0)
    if abs(number) < 0.05:
        return "0"
    if abs(number) < 10:
        return f"{number:.1f}"
    return f"{math.floor(number + 0.5):,d}"


def _amount_range(low, high):
    if high is None or abs(float(high)) < 0.05:
        return None
    low_text, high_text = _amount_number(low or 0), _amount_number(high)
    return high_text if low_text == high_text else f"{low_text}〜{high_text}"


def start_engine(commit, *, db_jit_off, parallel_api_workers=False, db_tmpfs=False):
    if not (db_jit_off or parallel_api_workers or db_tmpfs):
        return E.up(commit)
    original_sh = E.sh

    def sh(args, *positional, **kwargs):
        if args[:2] == ["docker", "run"] and "--name" in args:
            name = args[args.index("--name") + 1]
            if db_jit_off and name == E.N["db"] and args[-1] == E.DB_IMAGE:
                args = [*args, "postgres", "-c", "jit=off"]
            if db_tmpfs and name == E.N["db"] and args[-1] == E.DB_IMAGE:
                args = [*args[:-1], "--tmpfs", "/var/lib/postgresql/data:rw,size=2g", args[-1]]
            if parallel_api_workers and name == E.N["api"] and "uvicorn" in args:
                args = [*args, "--workers", "2"]
        return original_sh(args, *positional, **kwargs)

    # 起動の間だけ、棚の使い捨てのコンテナに実験用の設定を渡す。
    E.sh = sh
    try:
        return E.up(commit)
    finally:
        E.sh = original_sh


def final_checks(record, url, token, pid, rows, *, parallel):
    if not parallel:
        record["evidence"] = evidence(url, token, pid, rows)
        record["questions"] = question_counts(url, token, pid)
        return
    # どちらも再計算と図面の文字読みが済んだ時点の、読み取り専用の検査。
    with ThreadPoolExecutor(max_workers=2) as executor:
        evidence_result = executor.submit(evidence, url, token, pid, rows)
        question_result = executor.submit(question_counts, url, token, pid)
        record["evidence"] = evidence_result.result()
        record["questions"] = question_result.result()


def run_case(meta, case, fast, commit, stamp, note, *, db_jit_off=False, parallel_checks=False,
             parallel_api_workers=False, db_tmpfs=False, save_preparation=None, prepared=None):
    pid = case["project"]
    # 全部の再計算の体積の照合を、覚えた箱の差の体積と ST_Volume の両方で測る（隔離の処理担当に印を渡す・2026-11-14 壁打ち）
    os.environ["FWC1_VERIFY_BOTH"] = "1"
    scratch = SCRATCH_ROOT / case["id"]
    if (scratch / "state.json").exists():
        raise SystemExit(f"{case['id']}: 前の作業場所が残っている（{scratch}）。down を流してから")
    started = time.monotonic()
    digest = case_digest(meta, case)
    snapshot = pick_snapshot(case, commit, digest) if fast else None  # 使えない時は、ここで止める
    dump = Path(snapshot["path"]) if fast else input_dump(meta, case)
    identity = preparation_identity(case, commit, sha256(dump)) if save_preparation or prepared else None
    manifest = None
    if prepared:
        dump, manifest = load_prepared(prepared, identity)
    private_dir(scratch)
    configure(case, dump, scratch)
    E.UPLOADS = stage_drawings(case, scratch)
    record = dict(case=case["id"], mode="fast" if fast else "full", commit=commit, note=note, case_digest=digest,
                  started_at_utc=now(),
                  dump_sha256=snapshot["sha256"] if fast else meta["dumps"][case["dump"]]["sha256"])
    if fast:
        record["snapshot"] = {k: snapshot[k] for k in ("file", "commit", "created_at_utc", "changed_since")}
    detail = {}
    try:
        quiet(scratch, start_engine, commit, db_jit_off=db_jit_off,
              parallel_api_workers=parallel_api_workers, db_tmpfs=db_tmpfs)
        state = E.load_state()
        record["engine"] = {k: state.get(k) for k in ("backend_tree", "source_digest", "image_ids",
                                                       "alembic_after_entrypoint", "restore")}
        if db_jit_off:
            record["engine"]["db_jit"] = E.psql("SHOW jit")
            if record["engine"]["db_jit"] != "off":
                raise RuntimeError("隔離 DB で jit=off を確かめられない")
        if db_tmpfs:
            mounts = json.loads(E.sh(["docker", "inspect", "-f", "{{json .HostConfig.Tmpfs}}", E.N["db"]]))
            if (mounts or {}).get("/var/lib/postgresql/data") != "rw,size=2g":
                raise RuntimeError("隔離 DB の一時メモリを確かめられない")
            record["engine"]["db_tmpfs"] = True
        token, auth = authenticate(pid)
        url = state["api_url"]
        before_preparation = set(record)
        if manifest:
            record.update(manifest["validated"])
            record["prepared_input"] = manifest["dump_sha256"]
        if not fast and manifest is None:
            if case.get("what_if"):   # 仮定の写し: 人の答えを入れる前に、読取の後の写しを仮定どおりに直す
                record["what_if"] = apply_what_if(case, pid)
            if case.get("confirm_as_read"):   # 人の訂正なしで読取を確認済みにする（人の答えより先）
                record["confirm_as_read"] = confirm_as_read(case, url, token, pid)
            apply_changes(case, url, token, record)
            if case.get("confirm_as_read") and case.get("confirm_after_changes"):
                # 人の答えで寸法を直した部材は確認の印が外れる（画面では読取確認で確かめ直す）。人が確認済みの写しを
                # 土台にした比べでも、確認の操作は「読取をそのまま確認済みにする」と同じ最小に保つ（2026-11-24 第 101 回）
                record["confirm_after_changes"] = confirm_as_read(case, url, token, pid)
            if case.get("watch_fixes"):
                # 見張りの「直す」は図面の文字の手がかりで決まるので、先に読ませてから答える（計算の前）
                record["words"] = read_words(url, token, pid)
                record["watch_fixes"] = apply_watch_fixes(case, url, token, pid)
                if case.get("confirm_as_read"):
                    # 見張りの「直す」は直した部材の確認の印を外す（読取確認で確かめ直す）。人の答えを入れた写しでも
                    # 確認の操作は「読取をそのまま確認済みにする」と同じ最小に保つ（2026-11-24・決定 16 の ②）
                    record["confirm_after_fixes"] = confirm_as_read(case, url, token, pid)
            if case.get("wall_answers_file"):   # 壁の区間への人の答え（2026-11-19 段A）。計算の処理が答えから壁を作る
                record["wall_answers"] = apply_wall_answers(case, url, token, pid)
        if manifest is None and case.get("face_classes_file"):   # 区分の決まりの答え（2026-11-22 C5）。面積を変えないので速い流し方でも入れる
            record["face_classes"] = apply_face_classes(case, url, token, pid)
        record["readiness"] = readiness(url, token, pid)
        check_settings(case, record["readiness"]["calculation_settings"])
        if save_preparation:
            validated = {key: record[key] for key in record.keys() - before_preparation if key != "readiness"}
            record["preparation_manifest"] = save_prepared(save_preparation, identity, validated)
            return record  # この計測は準備だけ。全部の再計算の実行記録・写しは作らない。
        if not fast:
            record["recalc"] = recalc(url, token, pid)
            assert record["recalc"]["status"].upper().endswith("COMPLETED"), record["recalc"]
            if not record["recalc"]["full_recalc_confirmed"]:
                raise RuntimeError(f"全部の再計算を確かめられない（根拠が書き直されていない部材 "
                                   f"{record['recalc']['not_rewritten_members']} 件）。写しは残さない")
            record["volume_check"] = volume_check()
            record["volume_check"]["previous"] = previous_volume_check(case["id"])
            record["snapshot"] = save_snapshot(case, commit, state, stamp, record["dump_sha256"], digest)
        rows = product_rows(pid, auth)
        if case.get("wall_answers_file"):
            record["wall_answer_members"] = wall_answer_members(pid, rows)
            record["wall_answer_asks"] = wall_answer_asks(pid)
        marks =E.psql(CONTACT_MARKS_SQL.format(pid=pid)).split("|")
        undetermined, gaps, bands, inside_n = (int(v or 0) for v in marks[:4])
        record["contact_marks"] = dict(
            undetermined=undetermined, gap=gaps, outline_band=bands,
            insertion=dict(inside=inside_n, inside_m2=round(float(marks[4] or 0), 2),
                           notch_restored=int(marks[5] or 0), notch_restored_m2=round(float(marks[6] or 0), 2),
                           notch_deducted=int(marks[7] or 0), notch_deducted_m2=round(float(marks[8] or 0), 2)))
        hand, cached = handcalc(case, pid)
        record["handcalc"] = dict(cached=cached, seconds=hand.get("seconds"), sha256=HC_SHA256)
        members, detail["members"] = compare_members(rows, hand)
        answer = compare_answer(case, url, token, pid, members["product_total"]) if case.get("bill") else None
        if case.get("drawings"):
            if "words" not in record:
                record["words"] = read_words(url, token, pid)
            record["brackets"] = bracket_compare(case, pid)
            record["slab_hatch"] = slab_hatch_compare(case, pid)
        if case.get("floor_bays"):
            record["floor_bays"] = floor_bays_compare(case, pid)
        record["inner_faces"] = inner_faces(pid)
        record["ab_gap"] = ab_gap(pid)
        record["lowest_column"] = lowest_column_summary(pid)
        previous_gap = previous_ab_gap(case["id"])
        record["ab_gap"]["previous"] = {k: previous_gap[k] for k in ("commit", "stamp", "differ", "abs_m2")} if previous_gap else None
        record["ab_gap"]["increase"] = ab_gap_increase(record["ab_gap"], previous_gap)
        if answer:
            answer["unknown_basis"] = unknown_basis(pid)
        record["class_location"] = class_location_check(pid, record.get("readiness"))
        flagged = self_flagged(url, token, pid, answer)
        if answer:   # 元請の内訳の行ごとの差と、印の付かない差（2026-11-21・優先表 C2 (1)。line_gaps.py）
            bill = json.loads((SHELF / case["bill"]["path"]).read_text(encoding="utf-8"))
            record["line_gaps"] = line_gaps.measure(bill, answer.get("accuracy_rows") or [], flagged.get("detail") or [],
                                                    flagged.get("overcount"), record.get("wall_answer_asks"))
        adopted = {r["id"]: r["adopted"] for r in rows}
        keys = json.loads(E.psql(MEMBER_KEYS_SQL.format(pid=pid)) or "{}")
        record["member_keys"] = keys
        previous, detail["changed"] = compare_previous(case, stamp, commit, digest, adopted, members, answer, keys)
        record["summary"] = dict(answer=answer, self_flagged=flagged, members=members, previous=previous)
        final_checks(record, url, token, pid, rows, parallel=parallel_checks or parallel_api_workers)
        record["adopted"] = adopted
    except Exception as exc:  # noqa: BLE001 — 案件ごとに記録して次へ進む
        record["error"] = f"{type(exc).__name__}: {exc}"[:1500]
    finally:
        try:
            quiet(scratch, E.down)
        except Exception as exc:  # noqa: BLE001 — 片付けの失敗も記録し、元の失敗を消さない
            record["cleanup_error"] = f"{type(exc).__name__}: {exc}"[:800]
        if E.STATE.exists():
            record["cleanup"] = json.loads(E.STATE.read_text()).get("down")
        log = scratch / "engine.log"
        if log.exists():  # 立ち上げの詳しい記録は、失敗の調べのために棚に残す（設定の写しを含むので非公開）
            target = private_dir(SHELF / "runs" / stamp) / f"{case['id']}-engine.log"
            shutil.copyfile(log, target)
            target.chmod(0o600)
        shutil.rmtree(scratch, ignore_errors=True)
        E.UPLOADS = None
    record["seconds"] = round(time.monotonic() - started, 1)
    record["finished_at_utc"] = now()
    write_private(SHELF / "runs" / stamp / f"{case['id']}.json", dict(record, detail=detail))
    return record


def public_summary(record):
    """リポジトリに書く分（件数・割合・合計だけ。部材の名前と値・区分ごとの元請の㎡は書かない）"""
    out = {k: record.get(k) for k in ("case", "mode", "seconds", "error", "cleanup_error") if record.get(k) is not None}
    summary = record.get("summary") or {}
    answer = summary.get("answer")
    if answer:
        out["answer"] = dict(ratio=answer["ratio"], shortfall_m2=answer["shortfall"], bill_total_m2=answer["bill_total"],
                             product_total_m2=answer["product_total"],
                             product_total_members_m2=answer["product_total_members"],
                             class_ratio={c["code"]: c["ratio"] for c in answer["classes"]},
                             report_state=answer["report_state"])
    if summary.get("self_flagged"):
        out["self_flagged"] = {k: v for k, v in summary["self_flagged"].items()
                               if k not in ("detail", "check_lines", "pickup_rows")}
    if summary.get("members"):
        out["members"] = {k: summary["members"][k] for k in ("n", "match", "mismatch", "no_value", "not_in_handcalc")}
    if summary.get("previous"):
        out["previous"] = summary["previous"]
    if record.get("recalc"):
        out["recalc"] = {k: record["recalc"][k] for k in ("status", "seconds", "unlocked_members",
                                                          "not_rewritten_members", "full_recalc_confirmed")}
    if record.get("wall_answers"):   # 件数だけ（通りの名前・高さを含まない）
        out["wall_answers"] = {"put": record["wall_answers"],
                               "calculation": {k: v for k, v in ((record.get("recalc") or {}).get("wall_answers") or {}).items()
                                               if k != "created_ids"},   # 部材の番号は非公開の詳細にだけ
                               "members": record.get("wall_answer_members")}
    if record.get("wall_answer_asks"):   # 作れなかった区間（階 × 理由の件数と㎡の上限・区間の鍵は持たない）。速い流し方でも残す
        out["wall_answer_asks"] = record["wall_answer_asks"]
    if record.get("volume_check"):
        out["volume_check"] = {k: v for k, v in record["volume_check"].items() if k != "previous"}
    if record.get("handcalc"):
        out["handcalc_cached"] = record["handcalc"]["cached"]
    if record.get("contact_marks"):
        out["contact_marks"] = record["contact_marks"]
    if record.get("confirm_as_read"):
        out["confirm_as_read"] = record["confirm_as_read"]   # 件数だけ（部材の名前を含まない）
    if record.get("what_if"):
        out["what_if"] = record["what_if"]   # 件数だけ（部材の名前・位置を含まない）
    if record.get("face_classes"):
        out["face_classes"] = record["face_classes"]   # 決まりの数と効いた部材の数だけ（通り芯の名前を含まない）
    if record.get("watch_fixes"):
        # 梁の天端は頁、床板の天端は数だけ（鍵の部材の番号は書かない）
        out["watch_fixes"] = [{"key": ":".join(f["key"].split(":")[:2])
                               + (":頁" + f["key"].split(":")[-1] if f["key"].startswith("beam_tops:") else ""),
                               "count": f["count"]} for f in record["watch_fixes"]]
    if record.get("brackets"):
        out["brackets"] = {k: record["brackets"][k] for k in ("drawings", "pages_with_brackets", "pages_differ",
                                                              "pages_unbalanced")}
    if record.get("floor_bays"):
        out["floor_bays"] = {k: v for k, v in record["floor_bays"].items() if k != "detail"}
    if record.get("inner_faces"):
        out["inner_faces"] = {k: v for k, v in record["inner_faces"].items() if k != "detail"}
    if record.get("ab_gap"):
        out["ab_gap"] = record["ab_gap"]
    if record.get("lowest_column"):
        out["lowest_column"] = record["lowest_column"]
    if record.get("class_location"):
        cl = record["class_location"]
        out["class_location"] = dict(base_unanswered=cl["base_unanswered"], base_bottom_m2=cl["base_bottom_m2"],
                                     outside_rules_m2=round(sum(r["bottom_m2"] for r in cl["outside_rules"]), 2),
                                     below_lowest_floor=cl["below_lowest_floor"])
    if record.get("slab_hatch"):
        out["slab_hatch"] = {"mismatches": record["slab_hatch"]["mismatches"],
                             "pages": [{k: p.get(k) for k in ("page", "floor", "slabs", "by_value", "mismatch", "outside",
                                                              "skipped")} for p in record["slab_hatch"]["pages"]]}
    if record.get("questions"):
        out["questions"] = record["questions"]   # 問いの数だけ
    if record.get("evidence"):   # 根拠の組ごとの部材の数と㎡・出どころの数（部材の名前と値は持たない）
        out["evidence"] = {k: v for k, v in record["evidence"].items() if k != "detail"}
        out["evidence"]["values"] = {v["kind"]: [v[f] for f in evidence_coverage.FIELDS] for v in out["evidence"]["values"]
                                     if any(v[f] for f in evidence_coverage.FIELDS)}
    if record.get("line_gaps"):   # 合計と群ごとの比だけ（群ごとの元請の㎡・印の題は非公開の詳細にだけ）
        lg = record["line_gaps"]
        out["line_gaps"] = dict(totals={k: v for k, v in lg["totals"].items() if k not in ("bill", "product")},
                                groups=[{k: g[k] for k in ("name", "ratio", "direction", "within_2pct", "covered_m2",
                                                           "unknown_only_m2", "unmarked_m2", "split_m2", "split_marked")}
                                        for g in lg["groups"]])
    return out


def failed(record):
    cleanup = record.get("cleanup") or {}
    if (record.get("error") or record.get("cleanup_error") or not cleanup or cleanup.get("containers_left")
            or cleanup.get("networks_left") or cleanup.get("public_unchanged") is False):
        return True
    members = record["summary"]["members"]
    # 製品と製品のコードを使わない数え方で、括弧つきの梁の符号の数が違う頁がある（2026-11-13）
    if (record.get("brackets") or {}).get("pages_differ"):
        return True
    # 値の出どころが、製品の部品と製品のコードを使わない数え方で違う（2026-11-24）
    proof = record.get("evidence") or {}
    if proof.get("differ") or proof.get("totals_differ") or (proof.get("reports") or {}).get("differs"):
        return True
    return bool(members["mismatch"] or members["no_value"] or members["not_in_handcalc"])


def print_table(records):
    print("\n答えの棚（正解との差 → ソフトが自分で指摘できた不足 → 部材の一致 → 前回との差）")
    for r in records:
        if r.get("error"):
            print(f"- {r['case']}: 失敗 {r['error'][:300]}")
            continue
        s = r["summary"]
        answer, flagged, members, previous = s["answer"], s["self_flagged"], s["members"], s["previous"]
        gap = (f"正解の {answer['ratio'] * 100:.1f}%（不足 {Decimal(answer['shortfall']):,.1f}㎡）" if answer
               else "正解の内訳なし（部材別だけ）")
        # 数量に効く質問に棚が答えていない時は、見出しの数を 1 つで出さない（2026-11-14・反省の台帳 16）。答える前の数と、
        # 図面どおりに答えた後の見込み（量が決まっている物だけ）と、未回答の件数と効く量を並べる
        cl = r.get("class_location") or {}
        if answer and cl.get("base_unanswered"):
            after = Decimal(answer["product_total"]) - Decimal(str(cl["base_bottom_m2"]))
            gap = (f"答える前 {gap} ／ 底盤の候補に答えた後の見込み {after / Decimal(answer['bill_total']) * 100:.1f}% ／ "
                   f"未回答の数量に効く質問: 底盤の候補 {cl['base_unanswered']} 枚・底面 {cl['base_bottom_m2']:,.1f}㎡")
        if flagged["watches"] == 0:
            mine = f"自分で指摘 0㎡（{flagged['note']}）" if flagged["note"] == "見張り無し" else "見落としの疑い 0 件"
        else:
            unknown = f"・量の分からない疑い {flagged['unknown']} 件" if flagged["unknown"] else ""
            # 量の書き方は製品と同じ（watches/core.py の amount_range・2026-11-14 壁打ち: 「約 0〜0㎡」と書かない）
            numbers = _amount_range(flagged["flagged_low_m2"], flagged["flagged_high_m2"])
            mine = ((f"自分で指摘 約 {numbers}㎡" if numbers else "自分で指摘 量の分かる不足は無し")
                    + f"（{flagged['watches']} 件{unknown}"
                    + (f"・不足の {flagged['share_low'] * 100:.0f}〜{flagged['share_high'] * 100:.0f}%"
                       f"・幅が不足を{'含む' if flagged['contains_shortfall'] else '含まない'}"
                       if answer and flagged.get("share_low") is not None else
                       "・合計が正解を超える（不足の割合は出さない）" if answer else "")
                    + "）")
        match = f"部材 {members['match']}/{members['n']}"
        if members["not_in_handcalc"]:
            match += f"・手計算に無い {members['not_in_handcalc']}"
        marks = r.get("contact_marks")
        if marks:
            match += f"（判定できない接続 {marks['undetermined']}・すき間を接続とみなした {marks['gap']}）"
            ins = marks.get("insertion")
            if ins and (ins["inside"] or ins["notch_restored"] or ins["notch_deducted"]):
                match += (f"（差し込み: 相手の中の面 {ins['inside']} か所 {ins['inside_m2']}㎡ を数えない・切り欠き "
                          f"{ins['notch_restored']} か所 {ins['notch_restored_m2']}㎡ を面に戻した・1.0㎡ 超で引いた "
                          f"{ins['notch_deducted']} か所 {ins['notch_deducted_m2']}㎡）")
        prev = (f"前回（{previous['against']}）から変化 {previous['changed_members']} 部材"
                + (f"（作り直して番号の変わった {previous['renumbered']} 部材は{previous['renumbered_by']}で当てた）"
                   if previous.get("renumbered") else "")
                if previous.get("against") else "前回なし")
        print(f"- {r['case']}（{r['mode']}・{r['seconds']:.0f} 秒）: {gap} ／ {mine} ／ {match} ／ {prev}")
        lg = (r.get("line_gaps") or {}).get("totals")
        if lg:   # 2026-11-21（優先表 C2 (1)）: 内訳の群ごとの差を、量の分かる印で覆える・量の分からない印だけ・印の付かない差に分ける
            print(f"    行ごとの差（{lg['groups']} 群・2% 以内 {lg['groups_within_2pct']} 群）: 少ない {lg['short_m2']:,.1f}㎡・"
                  f"多い {lg['over_m2']:,.1f}㎡ ＝ 量の分かる印で覆える {lg['covered_m2']:,.1f}㎡ ＋ 量の分からない印だけ "
                  f"{lg['unknown_only_m2']:,.1f}㎡ ＋ 印の付かない差 {lg['unmarked_m2']:,.1f}㎡（少ない "
                  f"{lg['unmarked_short_m2']:,.1f}・多い {lg['unmarked_over_m2']:,.1f}） ／ 区分の振り分けの差 "
                  f"{lg['split_m2']:,.1f}㎡（うち印なし {lg['split_unmarked_m2']:,.1f}） ／ 当て先の無い印 {lg['unmapped']} 件")
        proof = r.get("evidence")
        if proof:   # 2026-11-24（根拠の計画の段 1）: 弱い物の件数と㎡を 0 にする
            parts = "・".join(f"{label} {proof['groups'][code]['members']} 部材 {Decimal(proof['groups'][code]['area_m2']):,.2f}㎡"
                              for code, label in zip(evidence_coverage.GROUP, evidence_coverage.GROUP_JA))
            print(f"    値の根拠: {parts} ／ 製品の部品と独立の数え方の違い {proof['differ']} 部材"
                  + (f"・組の合計の違い {proof['totals_differ']}" if proof["totals_differ"] else ""))
            reports = proof.get("reports")
            if reports:   # 2026-11-24（段 2）: 実際に出した Excel・PDF の根拠の行を、独立の数え方と比べる
                print(f"    帳票の根拠: 内訳書 {reports['breakdown_seconds']} 秒・Excel {reports['excel_seconds']} 秒・根拠書 "
                      f"{reports['pdf_seconds']} 秒 ／ 違い {reports['differs'] or '0'}")
        ask = r.get("questions")
        if ask:   # 2026-11-24（決定 14 の (3)）: 計算の後に残っている問いの数
            print(f"    問いの一覧: 答えが要る {ask['open']} 件（推奨なし {ask['open_without_recommended']}）・全部 {ask['total']} 件 ／ 段ごとの答えが要る／全部 "
                  + "・".join(f"{stage}: {v[0]}/{v[1]}" for stage, v in ask["by_stage"].items() if v[1])
                  + (f" ／ 読めなかった入口 {ask['failed_sources']}" if ask["failed_sources"] else ""))
        asks = r.get("wall_answer_asks")
        if asks:   # 段A の A-5（2026-11-19 第 21 回）: 作れなかった区間の上限と、同じ不足を数える地上の壁の見張りを並べる
            walls = [d for d in (flagged.get("detail") or []) if d.get("kind") == "expected_walls"]
            ground = (f"地上の壁の疑い {_amount_range(walls[0].get('low_m2') or 0, walls[0].get('high_m2') or 0)}㎡"
                      if walls else "地上の壁の疑い なし")
            print(f"    壁の答えから作れなかった区間: {asks['count']} 件（量の分かる {asks['sized']} 件・上限 "
                  f"{asks['high_m2']:,.1f}㎡・合計に足さない）＝ "
                  + "・".join(f"{code} {v['count']} 件 {v['high_m2']:,.1f}㎡" for code, v in asks["by_code"].items())
                  + f" ／ {ground}"
                  + (f" ／ 読み直し待ちで据え置いた壁 {asks['stale_kept']} 件" if asks.get("stale_kept") else ""))
        pick = (flagged.get("pickup") or {}) if flagged else {}
        if pick.get("totals"):   # 拾いこぼし（2026-11-20）: 既定・不明の数字の件数と、飛ばした頁の役割ごとの枚数
            t, pages = pick["totals"], pick.get("pages") or {}
            high = t.get("missing_high_m2")
            print(f"    拾いこぼし: 部材 {t['members']} 本の数字 読んだ {t['read']}・答え {t['answer']}"
                  f"（うち既定を確かめた {t.get('answer_confirmed_default', '?')}）・既定 {t['default']}"
                  f"（頼る型枠 {t['default_m2']:,.1f}㎡）・不明 {t['missing']}（{t['missing_m2']:,.1f}㎡）"
                  f"＋壁の区間 {t['missing_sections']} 件（上限 {'不明' if high is None else f'{high:,.1f}㎡'}）"
                  f" ／ 頁 {pages.get('pages')}: 読む " + "・".join(f"{k} {v}" for k, v in (pages.get("read") or {}).items())
                  + " ・飛ばした " + ("・".join(f"{k} {v}" for k, v in (pages.get("skipped") or {}).items()) or "0")
                  + f"・図名で決まらない {pages.get('untitled')}・文字無し {pages.get('unreadable')}")
        if r.get("watch_fixes"):
            print("    見張りの「直す」の答え: " + "・".join(f"{f['key'].split(':')[-1]} 頁 {f['count']} 本"
                                              for f in r["watch_fixes"]))
        if r.get("brackets"):
            b = r["brackets"]
            print(f"    括弧つきの梁の符号（製品と別の数え方）: 図面 {b['drawings']} 件・括弧のある頁 {b['pages_with_brackets']}・"
                  f"数の違う頁 {b['pages_differ']}・閉じ括弧の字が余る頁 {b['pages_unbalanced']}")
        if r.get("floor_bays") and not r["floor_bays"].get("error"):
            fb = r["floor_bays"]
            print(f"    {fb['floor']} の床の区画（製品と別の数え方）: 区画 {fb['regions']}・広さ {fb['expected_m2']:,.1f}㎡（梁の面から面）・"
                  f"製品の床板が覆う {fb['covered_m2']:,.1f}㎡・覆われていない区画 {fb['holes']}（{fb['hole_m2']:,.1f}㎡）・"
                  f"見張りで作った床板 {fb['made_slabs']} 枚（芯から芯 {fb['made_plan_m2']:,.1f}㎡・採用 {fb['made_adopted_m2']:,.1f}㎡）・"
                  f"増打ち {fb['upstands']} 本"
                  + (f"（平面（重なる層は 1 回）{fb['upstand_plan_m2']:,.1f}㎡・型枠 {fb['upstand_adopted_m2']:,.1f}㎡・"
                     f"コンクリート {fb['upstand_volume_m3']:,.1f}m³。「離れたまま」なら 型枠 {fb['apart_minus_joined_m2']:+,.1f}㎡・"
                     f"コンクリート {-fb['upstand_volume_m3']:+,.1f}m³ の見込み。側面の独立の見込み（升目の外周×高さ）"
                     f"{fb.get('upstand_sides_estimate_m2', 0):,.1f}㎡）" if fb.get("upstands") else ""))
        if r.get("ab_gap"):
            gap = r["ab_gap"]
            parts = [f"{k} {v['differ']}/{v['members']}・{v['a_minus_b_m2']:+,.2f}㎡"
                     + (f"〈総面 {v['gross_a_minus_b_m2']:+,.2f}・差し引き {v['contact_b_minus_a_m2']:+,.2f}"
                        + (f"・分けられない {v['unsplit']}" if v.get("unsplit") else "") + "〉"
                        if "gross_a_minus_b_m2" in v else "")
                     for k, v in gap["by_type"].items() if v["differ"]]
            previous = gap.get("previous")
            print(f"    積算式 A と採用値の形の計算 B の差（採用値でない系統）: {gap['differ']} 部材・差の絶対値の和 {gap['abs_m2']:,.2f}㎡"
                  + (f"（{' ／ '.join(parts[:8])}）" if parts else "")
                  + (f" ／ 前回（{previous['commit']}）{previous['differ']} 部材・{previous['abs_m2']:,.2f}㎡" if previous else
                     " ／ 前回の記録なし（この回が基準）"))
            for item in gap.get("increase") or []:
                print(f"    ⚠ A と B の差が前回から増えた: {item['type']} 部材 {item['differ'][0]}→{item['differ'][1]}・"
                      f"差の絶対値の和 {item['abs_m2'][0]:,.2f}→{item['abs_m2'][1]:,.2f}㎡（理由を --accept-ab-gap に書いて通す）")
        vc = r.get("volume_check") or {}
        if vc.get("net"):
            share = vc["box"] / vc["net"]
            print(f"    体積の照合: 正味の立体 {vc['net']} 個のうち箱の差の結果で測った {vc['box']} 個（{share * 100:.1f}%）"
                  + (f" ／ 両方で測った {vc['both_checked']} 個・差 0.001m³ 超 {vc['both_over']} 個・最大の差 "
                     f"{vc['both_max_m3']:.6f}m³" if vc.get("both_checked") is not None
                     else " ／ ⚠ 両方で測った行が無い（CALC_VERIFY_VOLUME_BOTH の印が処理担当に渡っていない）"))
            prev = vc.get("previous")
            if prev and prev.get("net"):
                prev_share = prev["box"] / prev["net"]
                if abs(share - prev_share) > 0.05 or abs(vc["net"] - prev["net"]) > 0.1 * prev["net"]:
                    print(f"    ⚠ 体積の照合の数が前回（{prev.get('commit')}）から大きく動いた: 正味の立体 {prev['net']}→{vc['net']}・"
                          f"箱の差の結果で測った割合 {prev_share * 100:.1f}→{share * 100:.1f}%")
        lc = r.get("lowest_column") or {}
        if lc.get("extended") or lc.get("foundation_columns"):
            print(f"    最下階の柱・基礎柱: 延ばした柱 {lc['extended']} 本（型枠 {lc['extension_m2']:,.2f}㎡・体積 "
                  f"{lc['extension_m3']:,.3f}m³）／ 基礎柱 {lc['foundation_columns']} 本（型枠 {lc['foundation_column_m2']:,.2f}㎡・"
                  f"体積 {lc['foundation_column_m3']:,.3f}m³）／ 底盤と柱の両方に入る体積 {lc['base_slab_overlap_m3']:,.3f}m³"
                  "（基準 4)①・元請と比べる時は同じ前提かを見る）")
        if r.get("inner_faces"):
            inner = r["inner_faces"]
            parts = [f"{k} {v['faces']}・{v['m2']:,.2f}㎡" for k, v in list(inner["side_side"].items())[:6]]
            print(f"    中の面（同じ種類どうしの側面と側面）: 引かずに型枠に数えた {inner['side_side_m2']:,.2f}㎡"
                  + (f"（{' ／ '.join(parts)}）" if parts else "")
                  + f"＝数えすぎの量。引いた接触 {inner.get('side_side_deducted_m2', 0):,.2f}㎡ は型枠に入っていない"
                  + f"（足さない）・端が側面に取り付く（正しい）{sum(v['m2'] for v in inner['end_side'].values()):,.2f}㎡")
        if r.get("class_location"):
            cl = r["class_location"]
            below = cl.get("below_lowest_floor") or {}
            parts = [f"{t} {v['members']} 個・{v['adopted_m2']:,.1f}㎡" for t, v in (below.get("by_type") or {}).items()]
            print(f"    区分と部位の見比べ: 答えていない底盤の候補 {cl['base_unanswered']} 枚・底面 {cl['base_bottom_m2']:,.1f}㎡"
                  f"（答える前は型枠に数えている）／ 区分の決まりの外の床板の底面 {sum(x['bottom_m2'] for x in cl.get('outside_rules') or []):,.1f}㎡ ／ "
                  f"柱の最も低い階の床より下で部位が地上部の部材: " + ("・".join(parts) or "0"))
        if answer:
            parts = []
            for c in answer["classes"]:
                ratio = "—" if c["ratio"] is None else f"{c['ratio'] * 100:.1f}%"
                parts.append(f"{c['name']} {ratio}")
            print("    区分: " + " ／ ".join(parts))
            if answer.get("aligned"):
                print("    区分をそろえた比べ（製品 − 元請）: " + " ／ ".join(
                    f"{a['group']} {float(a['diff']):+,.1f}㎡" + (f"（{a['ratio'] * 100:.1f}%）" if a.get("ratio") is not None else "")
                    for a in answer["aligned"]))
            basis = answer.get("unknown_basis")
            if basis:
                print(f"    元請の拾い方が分からない差（製品の不足と分ける）: 梁の側面と床板の取り合い {basis['beam_side_slab_m2']:,.1f}㎡"
                      f"（梁 {basis['beams']} 本・製品は基準どおり引いた量。元請が梁成のままなら元請がこれだけ多い）")
            state = answer["report_state"]
            if not state["settled"] or state["unconfirmed"]:
                print(f"    帳票の状態（{'未確定' if not state['settled'] else '確定'}）: 未計算 {state['excluded']} 件・"
                      f"未確認の部材 {state['unconfirmed']} 件・図面の未確認 {state.get('pending_pages', 0)} 頁・"
                      f"処理失敗 {state.get('failed_pages', 0)} 頁{'・古い数字' if state['stale'] else ''}"
                      f"（割合はこの状態の帳票の数字）")


def run(case_ids, fast, commit_arg, note, accept_ab_gap=None, *, db_jit_off=False, parallel_checks=False,
        parallel_api_workers=False, db_tmpfs=False, prepared=None):
    meta = load_cases()
    # 仮定の写し（optional）は、名前を挙げた時だけ流す（いつもの全部の流しを長くしない）
    cases = [c for c in meta["cases"] if (c["id"] in case_ids if case_ids else not c.get("optional"))]
    unknown = set(case_ids) - {c["id"] for c in meta["cases"]}
    if unknown:
        raise SystemExit(f"知らない案件: {sorted(unknown)}")
    commit = git("rev-parse", f"{commit_arg}^{{commit}}")
    dirty = [line for line in git("status", "--porcelain", "--", "backend").splitlines() if line]
    if dirty and commit_arg == "HEAD":
        print(f"注意: backend に未記録の変更が {len(dirty)} 件ある。流れるのは記録済みの {commit[:7]} だけ", flush=True)
    dependencies = dependency_check(commit)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    records = []
    for case in cases:
        print(f"{case['id']}: {'速い流し方' if fast else '全部の再計算'}を始める", flush=True)
        record = run_case(meta, case, fast, commit, stamp, note,
                          db_jit_off=db_jit_off, parallel_checks=parallel_checks,
                          parallel_api_workers=parallel_api_workers, db_tmpfs=db_tmpfs, prepared=prepared)
        records.append(record)
        print(f"{case['id']}: 終わり（{record['seconds']:.0f} 秒）{' 失敗: ' + record['error'][:200] if record.get('error') else ''}",
              flush=True)
    HISTORY.parent.mkdir(exist_ok=True)
    line = dict(at_utc=now(), stamp=stamp, commit=commit, mode="fast" if fast else "full", note=note,
                dependencies=dependencies, cases=[public_summary(r) for r in records],
                private=str(SHELF / "runs" / stamp), ab_gap_accepted=accept_ab_gap)
    if db_jit_off:
        line["db_jit_off"] = True
    if parallel_checks:
        line["parallel_checks"] = True
    if parallel_api_workers:
        line["parallel_api_workers"] = True
    if db_tmpfs:
        line["db_tmpfs"] = True
    if prepared:
        line["prepared_input"] = True
    with open(HISTORY, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    print_table(records)
    bad = [r["case"] for r in records if failed(r)]
    # 採用値でない系統（積算式 A）と採用値（形の計算 B）の差が前回から増えた案件は、理由を書かないと通さない（台帳 20）
    grown = [r["case"] for r in records if (r.get("ab_gap") or {}).get("increase")]
    print(f"\n記録: {HISTORY.relative_to(WORKTREE)}（件数・割合・合計）／ 非公開の詳細: {SHELF / 'runs' / stamp}")
    if grown and accept_ab_gap:
        print(f"A と B の差が増えた案件 {grown} は、理由つきで通した: {accept_ab_gap}")
    elif grown:
        print(f"A と B の差が増えた案件: {grown}（増えた理由が説明できる時だけ --accept-ab-gap に理由を書いて流し直す）")
        bad += [case for case in grown if case not in bad]
    if bad:
        print(f"そろっていない・失敗した案件: {bad}")
    return 1 if bad else 0


def main():
    parser = argparse.ArgumentParser(description="答えの棚")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    runner = sub.add_parser("run")
    runner.add_argument("cases", nargs="*")
    runner.add_argument("--fast", action="store_true")
    experiments = runner.add_mutually_exclusive_group()
    experiments.add_argument("--db-jit-off", action="store_true", help="隔離 DB の実行時計画の機械語生成を無効にする（全部の再計算用）")
    experiments.add_argument("--parallel-checks", action="store_true", help="最後の帳票と根拠の照合、質問の集計を並行する")
    experiments.add_argument("--parallel-api-workers", action="store_true", help="隔離 API を 2 プロセスにして最後の検査を並行する")
    experiments.add_argument("--db-tmpfs", action="store_true", help="隔離 DB の保存先を上限 2 GiB の一時メモリにする")
    experiments.add_argument("--prepared", type=Path, help="同じ版と入力で照合済みの再計算前の写しを使う")
    runner.add_argument("--commit", default="HEAD")
    runner.add_argument("--note", default=None)
    runner.add_argument("--accept-ab-gap", default=None,
                        help="積算式 A と形の計算 B の差が前回から増えた時、増えた理由（記録に残す）")
    sub.add_parser("down")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(load_cases())
    elif args.command == "run":
        if args.fast and args.db_jit_off:
            runner.error("--db-jit-off は全部の再計算で指定する")
        if args.prepared and (args.fast or len(args.cases) != 1):
            runner.error("--prepared は案件を 1 つ指定して全部の再計算で使う")
        sys.exit(run(args.cases, args.fast, args.commit, args.note, args.accept_ab_gap,
                     db_jit_off=args.db_jit_off, parallel_checks=args.parallel_checks,
                     parallel_api_workers=args.parallel_api_workers, db_tmpfs=args.db_tmpfs, prepared=args.prepared))
    else:
        scratch = private_dir(SCRATCH_ROOT / "down")
        E.SCRATCH, E.STATE, E.RESULT = scratch, scratch / "state.json", scratch / "engine-result.json"
        E.down()
        shutil.rmtree(SCRATCH_ROOT, ignore_errors=True)  # 止めた流しの案件ごとの作業場所も消す


if __name__ == "__main__":
    main()
