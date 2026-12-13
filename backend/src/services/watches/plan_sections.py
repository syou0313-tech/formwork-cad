"""見張り「伏図の頁の断面の図」（2026-11-23・決定 16・反省の台帳 42・描き方の知識 49）。AI を使わない（費用 0）。

小さな建物は、基礎伏図の頁の余白に断面 A-A〜C-C を描く（壁の符号も壁リストも無い）。基礎梁の上の腰壁・立上りは、その
断面の図に「土間の上に立つ細い四角と高さの寸法」だけで描き、伏図には線も符号も無いことがある（初めての図面の照合用の案件は
こちら。第 96 回は「描かれていない」としたが、第 113 回に線の座標を測って正した・反省の台帳 52）。描かずに渡されていない別の
図面（矩計図・意匠図）にだけあることもある。取込は頁の中の断面の図を読まず、符号の表も無いので読み忘れの突き合わせも
働かない。内訳の 3 割の腰壁・立上りが 1 枚も無いまま見張りが黙った（台帳 42）。

登録がない頁には壁を追加する質問を出す。既に壁がある場合も、別図や仮の位置の壁と
断面の候補の対応は確定できないため、確認だけを行う。候補の数から面積を推定しない。
質問への回答と壁の作成を区別し、読取の内容が変われば「無し」も再確認する。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re

from src.services.reading.sections import find_reading, reading_lines

from .core import Option, Suspicion, fingerprint_of
from .drawing_words import SECTION_VIEWS_READER, section_views

KIND = "plan_sections"
LABEL = "伏図の頁の断面の図"
WALL_TYPES = ("WAL", "RWL", "HRW")
ROLE_PLAN = "FLOOR_PLAN"


def _plan_pages(drawing: dict) -> set[int]:
    pages = set()
    for entry in drawing.get("page_roles") or []:
        if isinstance(entry, dict) and entry.get("role") == ROLE_PLAN:
            page = entry.get("page")
            if type(page) is int or (isinstance(page, str) and page.isdecimal()):
                pages.add(int(page))
    return pages


@dataclass
class _Page:
    drawing: dict
    number: int
    entry: dict
    members: list[dict]
    floors: list[str]
    looked: list[str]
    walls: list[dict]
    linked: list[dict]
    names: dict[str, str]
    reading: dict | None

    @property
    def source(self):
        return str(self.drawing["id"])

    @property
    def key(self):
        return f"{KIND}:{self.source}:{self.number}"

    @property
    def target(self):
        return f"{self.drawing.get('filename') or '図面'} の {self.number} 頁"

    @property
    def shown(self):
        extra = self.entry.get("section_views_omitted")
        return "・".join(self.entry.get("section_views") or []) + (f" ほか {extra} 個" if extra else "")

    @property
    def location(self):
        result = dict(drawing=self.drawing.get("filename") or "", drawing_id=self.source,
                      page=self.number, floors=[self.names.get(f) or f for f in self.floors])
        # 長い根拠を閉じても、原図や読取結果をそのまま使えない理由は手元に残す。
        warnings = []
        if not self.members:
            warnings.append("この頁から作った部材が無いため、階と取込範囲を確認してください。")
        if self.reading and not self.reading_matches:
            warnings.append("原図の版または読取階を照合できないため、候補を転用していません。")
        elif self.reading_matches:
            if self.version_warning:
                warnings.append(self.version_warning)
            if self.reading.get("status") != "ok":
                warnings.append("断面の図を読めませんでした。原図を確認してください。")
            else:
                questions = len(self.reading.get("questions") or []) + int(self.reading.get("questions_omitted") or 0)
                if questions:
                    warnings.append(f"確かめが要る形 {questions} 件。根拠と原図を照合してください。")
        result["section_warnings"] = warnings
        digest = self.drawing.get("content_sha256")
        if isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
            result["source_sha256"] = digest
            # drawing_words が全頁から採った題の座標。断面そのものの範囲や部材の位置ではない。
            boxes = []
            for mark in self.entry.get("section_view_boxes") or []:
                if not isinstance(mark, dict) or mark.get("view") not in (self.entry.get("section_views") or []):
                    continue
                box = mark.get("bbox_2d")
                if (isinstance(box, (list, tuple)) and len(box) == 4
                        and all(type(x) in (int, float) and 0 <= x <= 1 for x in box)
                        and box[0] < box[2] and box[1] < box[3]):
                    boxes.append({"view": mark["view"], "bbox_2d": list(box)})
                if len(boxes) == 24:
                    break
            if boxes:
                result["section_view_boxes"] = boxes
        return result

    @property
    def reading_matches(self):
        if not self.reading or str(self.reading.get("floor_id")) not in self.floors:
            return False
        source = self.reading.get("source_sha256")
        return source is None or (bool(source) and source == self.drawing.get("content_sha256"))

    @property
    def version_warning(self):
        if self.reading_matches and not self.reading.get("source_sha256"):
            return "旧記録のため読取時の原図の版を確認できません。寸法を現行の原図と照合してください。"
        return ""

    @property
    def basis(self):
        # 読取日時や並び順だけの違いで回答を消さない。画面で省略した候補も含める。
        read = self.reading or {}
        observations = {key: read.get(key) for key in ("floor_id", "source_sha256", "status", "reason",
                                                       "candidates_omitted",
                                                       "questions_omitted", "excluded_omitted")}
        for key in ("candidates", "questions", "excluded", "figures"):
            observations[key] = sorted(fingerprint_of(v) for v in read.get(key) or [])
        fields = ("id", "floor_id", "type", "name", "source_drawing_id", "source_page",
                  "width", "depth", "height", "pos_x", "pos_y", "pos_z")
        members = sorted(fingerprint_of([m.get(k) for k in fields]) for m in self.members)
        return fingerprint_of([self.key, members, self.drawing.get("content_sha256"), self.shown,
                               self.location.get("section_view_boxes"), self.floors, self.looked, observations])


def _pages(drawings, records, members, floors, readings, checks):
    """壁の有無と、各原図への対応付けを別々に調べる。読んだ材料は現在の版に限る。"""
    names = {str(f["id"]): str(f.get("name") or "") for f in floors}
    ordered = [str(f["id"]) for f in sorted(floors, key=lambda f: (float(f.get("elevation") or 0), str(f["id"])))]
    above = dict(zip(ordered, ordered[1:]))
    by_page, walls, linked = defaultdict(list), defaultdict(list), defaultdict(list)
    for member in members:
        by_page[str(member.get("source_drawing_id")), str(member.get("source_page"))].append(member)
        if member.get("type") in WALL_TYPES:
            walls[str(member.get("floor_id"))].append(member)
            fill = member.get("watch_fill")
            if isinstance(fill, dict) and fill.get("part") == "section_wall":
                linked[str(fill.get("question"))].append(member)
    old = 0
    for drawing in drawings:
        did = str(drawing["id"])
        record = records.get(did)
        if not record:
            continue
        if record.get("section_views_reader") != SECTION_VIEWS_READER:
            old += 1
            continue
        plans = _plan_pages(drawing)
        entries = record.get("pages") or {}
        page_numbers = {int(k) for k in entries if str(k).isdecimal()}
        # 文字層で題を拾えなかった時も、取込が別に残した断面の候補を見失わない。
        for page in sorted(page_numbers | plans):
            if page < 1 or (drawing.get("page_count") and page > int(drawing["page_count"])):
                continue
            entry = entries.get(str(page)) or {}
            if not isinstance(entry, dict):
                continue
            read = find_reading(readings, did, page)
            if not entry.get("section_views") and not _pending_reading(read):
                continue
            page_members = by_page[did, str(page)]
            ids = sorted({str(m.get("floor_id")) for m in page_members})
            looked = list(dict.fromkeys(ids + [above[f] for f in ids if f in above]))
            here = _Page(drawing, page, entry, page_members, ids, looked,
                         [m for f in looked for m in walls[f]], linked[f"{KIND}:{did}:{page}"], names, read)
            if page not in plans and "伏図" not in str(entry.get("title") or ""):
                if checks is not None:
                    checks.append(dict(watch=KIND, label=LABEL, target=here.target, result="skipped",
                                       detail="伏図の頁でない（断面図・軸組図の頁は別の読みで壁を拾う）"))
                continue
            yield here
    if old and checks is not None:
        checks.append(dict(watch=KIND, label=LABEL, target="前の版の記録", result="skipped",
                           detail=f"図面 {old} 件の文字の記録は断面の図の題を読んでいない（「図面の文字を読む」で読み直すと確かめる）"))


def _wall_clues(read):
    return [c for c in read.get("candidates") or []
            if isinstance(c, dict) and c.get("kind") in ("low_wall", "upstand")
            and c.get("figure_kind", "section") == "section"]


def _pending_reading(read):
    if not read:
        return False
    return bool(_wall_clues(read) or read.get("candidates_omitted") or read.get("questions_omitted")
                or any(isinstance(q, dict) and q.get("figure_kind", "section") == "section"
                       and q.get("kind") in (None, "low_wall", "upstand") for q in read.get("questions") or []))


def _recommend_add(p):
    if not p.reading_matches or p.reading.get("status") != "ok" or len(p.floors) != 1:
        return False
    for c in _wall_clues(p.reading):
        if c.get("state") != "derived" or not c.get("grid"):
            continue
        if not isinstance(c.get("evidence"), dict) or c["evidence"].get("page") != p.number:
            continue
        if any(view in p.entry["section_views"] for view in section_views([str(c.get("figure_title") or "")])):
            return True
    return False


def plan_sections(drawings: list[dict], records: dict[str, dict], members: list[dict],
                  floors: list[dict], section_readings: list[dict] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """壁が未登録なら追加の質問を出す。登録済みの壁との対応は section_reconciliation で調べる。"""
    checks, suspicions = [], []
    for p in _pages(drawings, records, members, floors, section_readings, checks):
        if not p.shown:
            continue
        check = dict(watch=KIND, label=LABEL, target=p.target)
        if not p.members:
            checks.append(dict(check, result="skipped", detail=f"断面の図 {p.shown} があるが、この頁から作った部材が無い（階が決まらない）"))
            continue
        said = reading_lines(p.reading) if p.reading_matches else None
        read_text = (f"・断面の読みの候補 {said['candidates']}・確かめが要る形 {said['questions']}" if said else "")
        floors_text = "・".join(p.location["floors"])
        looked_text = "・".join(p.names.get(f) or f for f in p.looked)
        detail = f"断面の図 {p.shown}・同じ階と 1 つ上の階（{looked_text}）の壁 {len(p.walls)} 枚{read_text}"
        if p.walls or p.linked:
            checks.append(dict(check, result="ok", detail=detail + "。壁の登録数だけを確認。断面との対応は別に照合します"))
            continue
        read_evidence = said["evidence"] if said else (
            "原図の版または読取階を照合できないため、候補を転用していません。" if p.reading else
            "ソフトは頁の中の断面の図を読んでいません。")
        suspicions.append(Suspicion(
            key=p.key, kind=KIND,
            title=f"伏図の頁に断面の図（{p.shown}）があるのに、壁が 1 枚もありません（{floors_text}）",
            location=p.location,
            evidence=(f"{p.target}（伏図）に断面の図の題 {p.shown} があります。{p.version_warning}{read_evidence}"
                      f"この頁から作った部材 {len(p.members)} 個の階と 1 つ上の階（{looked_text}）に、壁が 0 枚です。"
                      "小さな建物では、基礎梁の上の腰壁・立上りが、断面の図に「土間の上に立つ細い四角と高さの寸法」だけで"
                      "描かれることがあります。断面で高さ、伏図で通りに沿う長さ、矩計図で厚さを確認します。"
                      "断面の数は壁の枚数を示しません。長さと高さが分かるまで面積は不明です。"),
            low_m2=None, high_m2=None, handling="ask",
            question="断面の図や別の図面（矩計図・意匠図）に、基礎梁・基礎の上に立つ腰壁や立上りはありますか",
            options=(Option("add", "描かれている（寸法を入力する）", resolves=False),
                     Option("elsewhere", "別の図面にある（寸法を入力する）",
                            resolves=False),
                     Option("none", "どの図面にも無い（腰壁・立上りの無い建物）", resolves=True,
                            condition="伏図の頁の断面の図とほかの図面に、型枠の要る腰壁・立上りは無いものとした"),
                     Option("separate", "別途（この見積に含めない）", resolves=True,
                            condition="伏図の頁の断面の図に描かれた腰壁・立上りは別途")),
            recommended="add" if _recommend_add(p) else None, convention=49,
            details=said["details"] if said else (),
            fix={"walls": True, "floors": p.floors},
            fingerprint=fingerprint_of([KIND, p.drawing.get("content_sha256") or p.source, p.number,
                                        list(p.entry["section_views"]), p.floors]),
            answer_fingerprint=p.basis))
        checks.append(dict(check, result="suspect", detail=detail))
    return suspicions, checks


REVIEW = "section_reconciliation"
REVIEW_LABEL = "断面と登録した壁の照合"


def section_reconciliation(drawings: list[dict], records: dict[str, dict], members: list[dict],
                           floors: list[dict], section_readings: list[dict] | None = None):
    """断面が示す壁と登録済みの壁を、一対一の対応が保証されないまま消し込まない。"""
    checks, found = [], []
    for p in _pages(drawings, records, members, floors, section_readings, None):
        if p.members and p.shown and not (p.walls or p.linked):
            continue  # 追加用の質問の中で既に扱う
        clues = _pending_reading(p.reading)
        if p.members and not (p.linked or clues or any(m.get("type") in ("FGB", "FND") for m in p.members)):
            continue  # 一般階で断面の題だけがあり壁も登録済みなら追加の質問を作らない
        linked = {str(m["id"]) for m in p.linked}
        same = {str(m["id"]) for m in p.members if m.get("type") in WALL_TYPES}
        walls = {str(m["id"]): m for m in p.walls + p.linked}
        other = len(set(walls) - same - linked)
        heads = p.shown or "題を照合できない断面の候補"
        title = f"{p.target}（{heads}）の腰壁・立上りを照合してください"
        if not p.members:
            reason = "この頁から作った部材が無く、照合する階を決められません。階と取込範囲を確認してください。"
        else:
            reason = (f"この頁を原図に持つ壁 {len(same)} 枚、この頁の質問から仮に配置した壁 {len(linked)} 枚、"
                      f"別の頁や出所を特定できない壁 {other} 枚。壁の有無だけでは、断面の各位置に対応するか分かりません。")
        details = []
        if p.reading_matches:
            said = reading_lines(p.reading)
            reason += p.version_warning + f" 読取候補 {said['candidates']} 件、要確認の形 {said['questions']} 件。"
            details.extend(said["details"])
        elif p.reading:
            reason += " 原図の版または読取階を照合できないため、候補を転用していません。"
        for mid in sorted(linked | same)[:12]:
            wall = walls[mid]
            floor = p.names.get(str(wall.get("floor_id"))) or "階不明"
            origin = "この質問から作成" if mid in linked else "同じ頁の部材"
            details.append(f"{origin}　{floor}　{wall.get('name') or '壁'}（{mid[:8]}）")
        if len(linked | same) > 12:
            details.append(f"ほか {len(linked | same) - 12} 枚。読取確認で照合してください。")
        # 作成元がこの質問と一致する壁と、同じ頁を原図に持つ壁だけに移動できるようにする。
        # 階や名前だけが同じ壁を結び付けない。回答時の照合には引き続き全候補を使う。
        location = p.location
        location["section_walls"] = [
            dict(member_id=mid, floor_id=str(walls[mid]["floor_id"]), name=walls[mid].get("name") or "壁",
                 from_question=mid in linked)
            for mid in sorted(linked) + sorted(same - linked)
            if str(walls[mid].get("floor_id")) in p.names
        ]
        basis = [(mid, m.get("floor_id"), m.get("type"), m.get("name"), m.get("source_drawing_id"),
                  m.get("source_page"), m.get("width"), m.get("depth"), m.get("height"), m.get("pos_x"),
                  m.get("pos_y"), m.get("pos_z"), mid in linked) for mid, m in sorted(walls.items())]
        options = [Option("review", "保留して照合を続ける", resolves=False)]
        if p.members and walls:
            options.append(Option("checked", "原図と照合し、必要な壁は登録済み", resolves=True))
        options.extend([
            Option("none", "照合した範囲に対象の壁はない", resolves=True,
                   condition=f"{p.target}の断面に対象の腰壁・立上りは無いものとした"),
            Option("separate", "別途工事として扱う", resolves=True,
                   condition=f"{p.target}の断面の腰壁・立上りは別途"),
        ])
        found.append(Suspicion(
            key=f"{REVIEW}:{p.source}:{p.number}", kind=REVIEW, title=title, location=location, evidence=reason,
            low_m2=None, high_m2=None, handling="ask", convention=49,
            question=("原図で断面ごとの通りと高さを調べ、伏図で壁の区間を確認してください。"
                      "同じ壁を複数の断面で切っている場合は一度だけ数えます。未登録や重複はありますか。"),
            options=tuple(options),
            details=tuple(details), fingerprint=fingerprint_of([p.basis, basis])))
        checks.append(dict(watch=REVIEW, label=REVIEW_LABEL, target=p.target, result="suspect", detail=reason))
    return found, checks
