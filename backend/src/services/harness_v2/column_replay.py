"""保存済みの受付記録から、確かめの根拠を持つ矩形の柱 1 本を明細にする。"""

from __future__ import annotations

import math
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace

from ...utils.jis_round import jis_round
from ..estimation_service import EstimationService
from ..export_service import ExportService
from . import q8_view
from . import s0_intake as s0
from . import s1_page_roles as s1
from . import s2_grid as grid
from . import s3_lists as s3
from .question_flow import Crop, Question, QuestionFlow
from .thin_path import _confirmed, _free_sides, _intersection, _numbers, _record_chain, _table_raw

MM_PER_M = 1000


class ColumnStop(ValueError):
    def __init__(self, step, message):
        super().__init__(message)
        self.step = step


def _need(condition, step, message):
    if not condition:
        raise ColumnStop(step, message)


def _crop(data):
    return Crop(
        data["page"],
        tuple(data["box_pt"]) if data.get("box_pt") else None,
        tuple(tuple(box) for box in data.get("marks_pt", ())),
    )


def _segment(lines, index, step):
    _need(type(index) is int and 0 <= index < len(lines), step, "保存図の線の番号がありません")
    line = lines[index][:4]
    _need(_numbers(line, 4), step, "保存図の線の座標を読めません")
    return line


def _box_from_edges(edges, epsilon):
    if len(edges) != 4:
        return None
    x0, y0 = [min(line[i] for line in edges) for i in (0, 1)]
    x1, y1 = [max(line[i] for line in edges) for i in (0, 1)]
    x0, y0 = min(x0, *(line[2] for line in edges)), min(y0, *(line[3] for line in edges))
    x1, y1 = max(x1, *(line[2] for line in edges)), max(y1, *(line[3] for line in edges))
    if x1 - x0 <= epsilon or y1 - y0 <= epsilon:
        return None
    corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    used = set()
    for a, b, c, d in edges:
        p, q = [a, b], [c, d]
        matches = [
            i
            for i, (u, v) in enumerate(zip(corners, corners[1:] + corners[:1]))
            if (
                (math.dist(p, u) <= epsilon and math.dist(q, v) <= epsilon)
                or (math.dist(q, u) <= epsilon and math.dist(p, v) <= epsilon)
            )
        ]
        if len(matches) != 1 or matches[0] in used:
            return None
        used.add(matches[0])
    return [x0, y0, x1, y1]


def _inside(box, point):
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


@dataclass(frozen=True)
class Footprint:
    edges: list[int]
    bbox: list[float]
    dimensions: dict[str, float]
    record: str


@dataclass(frozen=True)
class Sections:
    width: float
    depth: float
    beam_depth: float
    column_record: str
    beam_record: str


class ColumnReplay:
    def __init__(
        self, flow: QuestionFlow, truth, pages, records: Iterable[dict], *, simulated=False
    ):
        self.flow, self.truth, self.pages, self.simulated = flow, truth, pages, simulated
        self.records = {r["番号"]: deepcopy(r) for r in records}
        self.human_questions, self.ai_questions, self.candidates, self.stages = [], [], [], []
        self.reviews, self.review_rows, self.review_facts, self.review_routes = [], [], [], []
        self.drawing, self.page, self.figure, self.prefix, self.word_box = (
            None,
            None,
            None,
            None,
            None,
        )

    async def _ask(
        self,
        qid,
        suffix,
        target,
        *,
        crops=(),
        shown=None,
        checks=None,
        literal=None,
        depends=(),
        stage=None,
        step=None,
        mm_per_pt=None,
    ):
        q = Question(
            qid,
            f"{self.prefix}-{suffix}",
            target,
            self.drawing or "不明",
            crops=crops,
            shown=shown or {},
            checks=checks or {},
            literal=literal or {},
            depends=tuple(depends),
            stage=stage,
            step=step,
            mm_per_pt=mm_per_pt,
        )
        result = await self.flow.ask(q)
        self.ai_questions.append(result.ai_question)
        self.human_questions.extend(result.human_questions)
        self.candidates.extend(result.candidates)
        self.records[q.number] = result.record
        if result.reread_question:
            self.ai_questions.append(result.reread_question)
            self.records[result.reread_record["番号"]] = result.reread_record
            first = result.reread_record["読み直す前の記録"]
            self.records[first["番号"]] = first
        return result

    def _record(self, name, stage, target, value, source, reason, depends, *, bbox=None):
        number = f"{self.prefix}-{name}"
        record = s0.make_record(
            number,
            target,
            value,
            "確定",
            source,
            ["D16"],
            reason,
            page=self.drawing,
            bbox_mm=bbox,
            check="通った",
            depends=depends,
        )
        self.records[number] = record
        record["段"] = stage
        return number

    @staticmethod
    def _verified(item, step, name):
        who = item.get("by") if isinstance(item, dict) else None
        _need(isinstance(who, str) and who.strip(), step, f"{name}の確認者が必要です")
        return item

    def _confirm(self, result, item, step):
        if _confirmed(result.record):
            return result.record
        item = self._verified(item, step, result.record["対象"])
        try:
            return self.flow.confirm(
                result,
                item["value"],
                item["by"],
                self.records,
                lambda number, current: current[number],
            )
        except (KeyError, ValueError) as exc:
            raise ColumnStop(step, "対象の候補と確認した入力が合いません") from exc

    async def _review(self, stage, rows, *, facts=()):
        self.review_rows.append({"段": stage, **rows})
        self.review_facts.extend(facts)
        result = await self._ask(
            "Q12",
            f"{stage}-review",
            "柱 1 本の審査",
            shown={"段の名前": stage, "表": self.review_rows.copy(), "検算": self.review_facts},
            checks={"review_facts": self.review_facts},
            stage=stage,
            step={
                "S1": "1-7",
                "S2": "2-13",
                "S3": "3-9",
                "S7": "7-5",
                "S8": "8-5",
                "S9": "9-4",
                "S11": "11-2b",
            }.get(stage, f"{stage[1:]}-門"),
        )
        self.reviews.extend(result.findings)
        if result.review_from:
            self.review_routes.append({"審査の段": stage, "流し直す段": result.review_from})
        _need(
            _confirmed(result.record)
            and not result.human_questions
            and not any(finding["確かめ"] == "通った" for finding in result.findings),
            result.record["手"],
            "審査の答えかプログラムで確かめる材料が不足しています",
        )
        self.stages.append(stage)

    async def _role_and_floor(self, scenario, actual):
        page = next((page for page in self.pages if page["page"] == self.page), {})
        figure = next((f for f in page.get("図", []) if f.get("s0") == self.figure["number"]), {})
        _need(
            page.get("使う") and not page.get("版の保留") and figure.get("読む") is True,
            "1-3",
            "版と読む図を確かめてください",
        )
        title = figure.get("図名") or self.figure.get("title") or page.get("図名") or ""
        role = figure.get("役目")
        saved_role = self.records.get(f"{figure.get('number')}-split", {})
        if not (
            _confirmed(saved_role) and figure.get("役目の状態") == "確定" and role in s1.PLAN_ROLES
        ):
            area = page.get("表題欄の範囲_pt") or (self.source_page.get("title_block") or {}).get(
                "範囲_pt"
            )
            crops = (Crop(self.page, None), *([Crop(self.page, tuple(area))] if area else []))
            result = await self._ask(
                "Q2",
                "role",
                "伏図の役目",
                crops=crops,
                shown={"既知の図名": title},
                checks={"page_row": page, "neighbours": self.pages},
                literal={"図名の文字": title} if title else {},
                depends=(actual,),
            )
            saved_role = self._confirm(result, scenario.get("role"), "1-6")
            role = saved_role["値"]
        _need(role in s1.PLAN_ROLES, "1-3", "柱の図を数量に使う伏図として確認できません")

        floors = figure.get("階") or []
        saved_floor = self.records.get(f"{figure.get('number')}-floor", {})
        if _confirmed(saved_floor) and figure.get("階の状態") == "確定" and len(floors) == 1:
            floor = floors[0]
            floor_dep = saved_floor["番号"]
        else:
            heights = [
                word["text"]
                for word in self.words
                if s1.floor_rank(word["text"].strip()) is not None
            ]
            neighbours = [
                {key: row.get(key) for key in ("図番", "図名", "階")}
                for row in self.pages
                if row is not page
            ]
            result = await self._ask(
                "Q16",
                "floor",
                "伏図の床の階",
                shown={"図名": title, "図番の並び": neighbours, "高さの文字": heights},
                depends=(saved_role["番号"],),
            )
            floor_record = self._confirm(result, scenario.get("floor"), "1-4")
            floor, floor_dep = floor_record["値"], floor_record["番号"]
        head = s1.supporting_columns(floor, scenario.get("top_floor"))
        _need(
            head.endswith("の柱（頭）") and head != "最上階の柱（頭）",
            "1-4",
            "上の床とそれを支える階柱を一意に結べません",
        )
        column_floor = head.removesuffix("の柱（頭）")
        _need(self.drawing, "1-1", "図番を確認してください")
        saved_drawing = page.get("図番") == self.drawing
        source = "文字" if saved_drawing else "人"
        drawing_reason = "保存済みの図番" if saved_drawing else "確認者が補った図番"
        drawing_id = self._record(
            "drawing", "S1", "採用した図番", self.drawing, source, drawing_reason, (actual,)
        )
        link = self._record(
            "floor-link",
            "S1",
            "床と柱の階",
            {"床": floor, "柱": column_floor},
            "文字",
            "床をその下で支える柱の階を結んだ",
            (saved_role["番号"], floor_dep, drawing_id),
        )
        return floor, column_floor, link

    async def _grid(self, scenario, actual):
        axes = scenario.get("axes") or []
        _need(len(axes) == 2, "2-1", "直交する通り芯 2 本の線・丸または確認が必要です")
        detected = (
            grid.read_grids(self.figure, self.drawing)["grids"]
            if self.lines and len(self.lines[0]) >= 7
            else []
        )
        lines, names, deps = [], [], [actual]
        for i, axis in enumerate(axes):
            line = _segment(self.lines, axis.get("segment"), "2-1")
            lines.append(line)
            where, direction = (line[0], "X") if line[0] == line[2] else (line[1], "Y")
            found = [
                item
                for item in detected
                if item["向き"] == direction and abs(item["位置"] - where) <= self.flow.tolerance
            ]
            inferred = found[0] if len(found) == 1 else {}
            if inferred.get("状態") == "確定" and inferred.get("名前") and inferred.get("丸"):
                name = inferred["名前"]
                src = "線"
                reason = "一点鎖線と丸の文字を結んだ"
            else:
                proof = self._verified(axis, "2-1", "丸・線種・寸法の記録がない通り芯")
                mark = proof.get("mark_pt")
                name, src, reason = proof.get("name"), "人", "確認者が通り芯の線を照合した"
                if not name and _numbers(mark, 4):
                    neighbours = proof.get("neighbours") or [None, None]
                    _need(len(neighbours) == 2, "2-3", "丸の両隣を特定できません")
                    result = await self._ask(
                        "Q3",
                        f"grid-name-{i}",
                        "通り芯の名前",
                        crops=(Crop(self.page, tuple(mark)),),
                        shown={"左": neighbours[0], "右": neighbours[1]},
                        literal={},
                        depends=(actual,),
                        mm_per_pt=self.mm_per_pt,
                    )
                    _need(_confirmed(result.record), "2-3", "丸の文字と通り芯の並びが合いません")
                    name = result.record["値"]
                    deps.append(result.record["番号"])
            _need(grid.parse_name(name), "2-3", "通り芯の名前を確かめてください")
            deps.append(
                self._record(
                    f"grid-line-{i}",
                    "S2",
                    "採用した通り芯",
                    {"名前": name, "線_mm": line},
                    src,
                    reason,
                    tuple(deps),
                )
            )
            names.append(name)
        point = _intersection(lines)
        _need(point is not None and len(set(names)) == 2, "2-4", "通り芯が保存線分内で直交しません")
        number = self._record(
            "crossing",
            "S2",
            "通り芯の交点",
            {"通り": names, "交点_mm": point},
            "線",
            "実寸の通り芯の交点を求めた",
            tuple(deps),
            bbox=point + point,
        )
        return point, number

    async def _section(self, stages, label, symbol, floor, cell, dimensions, depends):
        hits = [
            r
            for r in stages["sections"]
            if r["値"]["符号"] == symbol and r["値"]["階"] == floor and _confirmed(r)
        ]
        if len(hits) == 1:
            record = hits[0]
            return record["値"]["断面"], record["番号"]
        _need(
            len(hits) < 2 and cell and cell.get("page") in self.flow.sizes and cell.get("box_pt"),
            "3-1／3-5",
            "採用できる断面リストの該当の升目がありません",
        )
        _need(
            cell.get("symbol") == symbol and cell.get("floor") == floor,
            "3-4",
            "升目の符号・階と柱または梁が一致しません",
        )
        question = s3.q5_question(
            f"{self.prefix}-{label}-cell",
            symbol,
            cell.get("heading", "断面"),
            cell["page"],
            cell["box_pt"],
            depends=depends,
        )
        result = await self._ask(
            "Q5",
            f"{label}-cell",
            "断面リストの寸法",
            crops=(_crop(cell),),
            shown={"符号": symbol, "列の見出し": question["列の見出し"]},
            checks={"plan_mm": dimensions},
            literal={"見えた文字": cell["text"]} if cell.get("text") else {},
            depends=depends,
        )
        result.record["根拠の位置"]["頁"] = cell.get("drawing") or f"頁 {cell['page']}"
        _need(_confirmed(result.record), "3-5", "断面リストの読取結果と伏図を確かめてください")
        return result.record["値"], result.record["番号"]

    def _check_intake(self, actual, scenario):
        chain, missing = _record_chain(self.records, [actual])
        _need(not missing, "0-9", "受付の記録の参照先がありません")
        for record in chain:
            if _confirmed(record):
                continue
            number = record["番号"]
            proof = (scenario.get("intake_checks") or {}).get(number)
            _need(
                record["段"] == "S0" and number.endswith(f"-p{self.page}-split"),
                "0-4",
                "数量に使う範囲に確認を通らない受付の記録があります",
            )
            self._verified(proof, "0-4", "数量に使う図の境")
            _need(
                proof.get("figure") == self.figure["number"] and proof.get("reason"),
                "0-4",
                "図の境の確認が選んだ図と合いません",
            )
            self.records[number] = {
                **record,
                "状態": "確定",
                "確かめ": "通った",
                "出どころ": "人",
                "理由": proof["reason"],
                "確認範囲": self.figure["number"],
                "確認者": proof["by"],
                "差し替え": {
                    "前の値": deepcopy(record),
                    "時刻": datetime.now(timezone.utc).isoformat(),
                },
            }

    def _footprint(self, scenario, actual, point, crossing):
        edge_numbers = scenario.get("box_edges") or []
        edges = [_segment(self.lines, i, "5-1") for i in edge_numbers]
        bbox = _box_from_edges(edges, self.flow.tolerance)
        symbol_center = [(self.word_box[i] + self.word_box[i + 2]) / 2 for i in (0, 1)]
        _need(
            bbox and _inside(bbox, point) and _inside(bbox, symbol_center),
            "5-1／5-3",
            "四角に通り芯の交点と柱の符号が載っていません",
        )
        measure = {"幅": bbox[2] - bbox[0], "せい": bbox[3] - bbox[1]}
        box_id = self._record(
            "rectangle",
            "S5",
            "保存線から測った四角",
            {"外形_mm": bbox, "線の番号": edge_numbers},
            "線",
            "四辺の線分・交点・符号の位置を照らした",
            (crossing, actual),
            bbox=bbox,
        )
        return Footprint(edge_numbers, bbox, measure, box_id)

    async def _sections(self, scenario, footprint, symbol, floor, upper_floor, floor_id, actual):
        beam = self._verified(scenario.get("beam"), "7-3", "上階の梁と柱の接続")
        beam_symbol = beam.get("symbol")
        _need(
            beam_symbol
            and beam_symbol != symbol
            and beam.get("floor") == upper_floor
            and beam.get("support_verified") is True,
            "7-3",
            "この柱の上に架かる梁の符号と階を確かめてください",
        )
        list_roles = [
            {
                **p,
                "役目": p.get("役目") if p.get("役目の状態") == "確定" else None,
                "図": [f for f in p.get("図", []) if f.get("役目の状態") == "確定"],
            }
            for p in self.pages
        ]
        store = s3.run_lists(
            self.truth,
            list_roles,
            {p["page"]: _table_raw(p) for p, _, _ in s3.list_pages(self.truth, list_roles)},
        )
        self.records.update((r["番号"], r) for r in store["records"])
        measure = footprint.dimensions
        section, section_id = await self._section(
            store,
            "column",
            symbol,
            floor,
            scenario.get("column_cell"),
            measure,
            (floor_id, footprint.record),
        )
        beam_dims, beam_section = await self._section(
            store,
            "beam",
            beam_symbol,
            None,
            beam.get("cell"),
            beam.get("plan_mm", {}),
            (floor_id, actual),
        )
        w, d, beam_depth = section.get("幅"), section.get("せい"), beam_dims.get("せい")
        _need(
            _numbers([w, d, beam_depth], 3)
            and min(w, d, beam_depth) > 0
            and all(abs(a - b) <= self.flow.tolerance for a, b in zip((w, d), measure.values())),
            "3-4",
            "柱の断面と伏図の幅・奥行または梁のせいが合いません",
        )
        facts = tuple(
            {
                "行": section_id,
                "何": f"断面の{key}",
                "数字": str(value),
                "計算値": value,
                "照合値": measure[key],
                "許容差": self.flow.tolerance,
                "原因の段": "S3",
                "止める範囲": section_id,
            }
            for key, value in (("幅", w), ("せい", d))
        )
        await self._review(
            "S3",
            {"断面": 2, "柱の幅_mm": w, "柱のせい_mm": d, "梁のせい_mm": beam_depth},
            facts=facts,
        )
        return Sections(w, d, beam_depth, section_id, beam_section), beam

    async def _position(self, scenario, footprint, sections, symbol, crossing, beam, beam_id):
        bbox = footprint.bbox
        origin = self._verified(scenario.get("origin"), "2-5／5-3", "建物の原点と正の向き")
        base, directions = origin.get("mm"), origin.get("directions")
        _need(
            _numbers(base, 2)
            and _numbers(directions, 2)
            and all(abs(value) == 1 for value in directions),
            "5-3",
            "頁の実寸から建物の座標に移す原点と軸がありません",
        )
        mark = tuple(value / self.mm_per_pt for value in bbox)
        page_size = self.flow.sizes[self.page]
        crop = tuple(q8_view.square(mark, page_size))
        nearby = []
        for word in self.words:
            bounds = word.get("bbox_mm")
            if _numbers(bounds, 4):
                center = [(bounds[i] + bounds[i + 2]) / (2 * self.mm_per_pt) for i in (0, 1)]
                if _inside(crop, center) and word.get("text", "").strip():
                    nearby.append(word["text"].strip())
        # _sections で、この柱のリスト寸法と実測の両辺を照合済み。
        section_size = [sections.width, sections.depth]
        measured = list(footprint.dimensions.values())
        support = await self._ask(
            "Q8",
            "support",
            "四角が示す支え",
            crops=(Crop(self.page, crop, marks=(mark,)),),
            shown={
                "周辺の文字": nearby,
                "赤い枠の大きさ_mm": measured,
                "寸法が合うリストの部材": [{"種類": "柱", "寸法_mm": section_size}],
                "リストにある断面の寸法_mm": {"柱": [section_size]},
            },
            checks={
                "beam_ends_supported": beam["support_verified"],
                "box_mm": measured,
                "list_sizes_mm": {"柱": section_size},
                "読み直しの範囲_紙pt": q8_view.square(mark, page_size, reread=True),
            },
            literal={"近くの文字": symbol},
            depends=(crossing, sections.column_record, beam_id),
            mm_per_pt=self.mm_per_pt,
        )
        _need(
            _confirmed(support.record) and support.record["値"] == "柱",
            "5-2",
            "四角を柱として確かめてください",
        )
        center = [((bbox[i] + bbox[i + 2]) / 2 - base[i]) * directions[i] for i in (0, 1)]
        position = self._record(
            "position",
            "S5",
            "建物の原点と柱の位置",
            {"中心_mm": center, "原点_mm": base, "正の向き": directions, "確認者": origin["by"]},
            "人",
            "建物座標の原点と軸で柱の片寄りを保存した",
            (footprint.record, support.record["番号"]),
            bbox=bbox,
        )
        await self._review("S5", {"支え": 1, "中心": 1})

        return position, center

    async def _contacts(self, scenario, footprint, position):
        contacts = self._verified(scenario.get("contacts"), "6-9b", "柱の四側面の接触")
        clear = contacts.get("edges_without_contacts") or []
        _need(
            len(clear) == 4 and set(clear) == set(footprint.edges),
            "6-9b",
            "柱の四側面を確認するまで接続控除を計算できません",
        )
        bbox = footprint.bbox
        corners = [[bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]], [bbox[0], bbox[3]]]
        contact_id = self._record(
            "contacts",
            "S6",
            "柱の辺ごとの接触",
            {"確認者": contacts["by"]},
            "人",
            "柱の四側面を小口と確認した",
            (position, footprint.record),
            bbox=bbox,
        )
        self.records[contact_id]["辺ごとの接する物"] = [
            {"辺": [a, b], "接する物": "小口"} for a, b in zip(corners, corners[1:] + corners[:1])
        ]
        _need(
            _free_sides(self.records[contact_id], bbox),
            "6-9b",
            "接触を確認した辺が四角と合いません",
        )
        await self._review("S6", {"接触が確認済みの辺": 4})

        return contact_id

    async def _height(self, scenario, sections, beam, beam_id, floor, upper_floor, floor_id):
        beam_depth = sections.beam_depth
        levels = self._verified(scenario.get("levels"), "2-10／7-3", "階の床・高さの基準")
        lower, upper, bottom = (levels.get(key) for key in ("floor_mm", "upper_mm", "bottom_mm"))
        _need(
            levels.get("floor") == floor
            and levels.get("upper_floor") == upper_floor
            and levels.get("datum") == "1階FL"
            and _numbers((lower, upper, bottom), 3)
            and lower == bottom
            and upper > lower,
            "2-10／7-3",
            "階高と柱の下端を同じ高さ基準で確かめてください",
        )
        level_id = self._record(
            "levels",
            "S2",
            "1 階の床を基準にした階高と下端",
            {
                "基準": "1階FL",
                "階FL_mm": lower,
                "上階FL_mm": upper,
                "下端_mm": bottom,
                "確認者": levels["by"],
            },
            "人",
            "床の階高と柱の下端の高さを照らした",
            (floor_id,),
        )
        height_deps = [level_id, beam_id, sections.beam_record]
        if levels.get("section"):
            source = levels["section"]
            result = await self._ask(
                "Q10",
                "depth",
                "上階の梁の天端と下端",
                crops=(_crop(source),),
                shown={"符号": beam["symbol"]},
                literal=source.get("literal", {}),
                checks={"levels_mm": source.get("levels_mm", {}), "list_depth_mm": beam_depth},
                depends=height_deps,
            )
            _need(_confirmed(result.record), "7-2", "梁の高さの読取がリストと合いません")
            height_deps.append(result.record["番号"])
        else:
            _need(
                levels.get("upper_beam_top_mm") == upper,
                "7-2",
                "上階の梁天端の基準を確認してください",
            )
        beam_top = upper
        if levels.get("section"):
            top_text = result.record["値"]["天端"]
            beam_top = (
                source.get("levels_mm", {}).get(top_text)
                if top_text
                else levels.get("upper_beam_top_mm")
            )
            _need(beam_top == upper, "7-3", "梁の天端と上階の床の高さが一致しません")
        height = beam_top - bottom - beam_depth
        _need(height > 0, "7-3", "上の梁の下端が柱の下端より高くありません")
        height_id = self._record(
            "height",
            "S7",
            "梁下までの柱の高さ",
            height,
            "リスト",
            "上階の梁天端から梁のせいと柱下端の高さを引いた",
            height_deps,
        )
        await self._review("S7", {"柱の高さ_mm": height})
        return height, (bottom - lower + height / 2) / MM_PER_M, height_id

    async def _calc(self, scenario):
        _need(
            not scenario.get("simulated") or self.simulated,
            "0-1",
            "模擬入力は再生試験でだけ使えます",
        )
        self.source_page, self.figure = next(
            (
                (p, f)
                for p in self.truth["pages"]
                for f in p.get("figures", [])
                if f["number"] == scenario.get("figure")
            ),
            ({}, {}),
        )
        self.page = self.source_page.get("page")
        self.prefix = f"{scenario.get('figure', '柱')}-real-{scenario.get('text_index', '不明')}"
        actual = f"{self.figure.get('number')}-actual"
        guard = s0.measure_guard(self.figure, "2-1", "柱の実寸")
        _need(
            not guard and _confirmed(self.records.get(actual, {})),
            "0-9",
            "保存図の実寸化の記録がありません",
        )
        self._check_intake(actual, scenario)
        self.mm_per_pt = self.figure["mm_per_pt"]
        self.words = self.figure["data"]["texts"]
        self.lines = self.figure["data"]["lines"]
        self.drawing = next((p.get("図番") for p in self.pages if p["page"] == self.page), None)
        drawing = scenario.get("drawing")
        if not self.drawing and drawing:
            if isinstance(drawing, str) and self.simulated:
                self.drawing = drawing
            else:
                self.drawing = self._verified(drawing, "1-1", "図番").get("value")
        index = scenario.get("text_index")
        _need(
            type(index) is int and 0 <= index < len(self.words),
            "0-9",
            "柱の符号の文字を選んでください",
        )
        word = self.words[index]
        symbol, self.word_box = word["text"].strip(), word["bbox_mm"]
        _need(symbol and _numbers(self.word_box, 4), "0-9", "柱の符号と文字の実寸位置がありません")
        await self._review("S0", {"図": 1, "選んだ文字": 1})
        upper_floor, floor, floor_id = await self._role_and_floor(scenario, actual)
        await self._review("S1", {"伏図": 1, "階": 1})
        point, crossing = await self._grid(scenario, actual)
        await self._review("S2", {"通り芯": 2, "交点": 1})

        footprint = self._footprint(scenario, actual, point, crossing)
        sections, beam = await self._sections(
            scenario, footprint, symbol, floor, upper_floor, floor_id, actual
        )
        beam_id = self._record(
            "upper-beam",
            "S4",
            "柱の上に架かる梁",
            {"符号": beam["symbol"], "階": upper_floor, "確認者": beam["by"]},
            "人",
            "上の床で柱を支点にする梁の符号を確認した",
            (floor_id, sections.beam_record, crossing),
        )
        await self._review("S4", {"上に架かる梁": 1})

        position, center = await self._position(
            scenario, footprint, sections, symbol, crossing, beam, beam_id
        )
        if end := beam.get("end_question"):
            end_result = await self._ask(
                "Q9",
                "beam-end",
                "柱に載る梁の端",
                crops=(_crop(end),),
                shown={"符号": beam["symbol"], "向き": end["direction"]},
                checks={"lengths_mm": end["lengths_mm"], "dimension_mm": end["dimension_mm"]},
                depends=(beam_id, position),
            )
            _need(_confirmed(end_result.record), "6-3", "梁の端と寸法を確かめてください")
            beam_id = end_result.record["番号"]
        contact_id = await self._contacts(scenario, footprint, position)
        height, center_z, height_id = await self._height(
            scenario, sections, beam, beam_id, floor, upper_floor, floor_id
        )
        w, d = sections.width, sections.depth
        roots = [position, sections.column_record, contact_id, height_id]
        chain, missing = _record_chain(self.records, roots)
        _need(not missing, "8-2／11-3", "数量の根拠に欠番があります")
        await self._review("S8", {"参照できる記録": len(chain), "欠番": 0})
        await self._review(
            "S9",
            {
                "伏図との差_mm": [
                    abs(w - footprint.dimensions["幅"]),
                    abs(d - footprint.dimensions["せい"]),
                ],
                "許容差_mm": self.flow.tolerance,
            },
        )
        _need(
            all(_confirmed(record) for record in chain),
            "10-門",
            "数量の根拠に確認待ちの記録が残っています",
        )
        await self._review("S10", {"確かめた根拠": len(chain)})
        member = SimpleNamespace(
            id=self.prefix,
            name=symbol,
            pos_x=center[0] / MM_PER_M,
            pos_y=center[1] / MM_PER_M,
            pos_z=center_z,
        )
        computed = EstimationService._calc_column(
            member, w / MM_PER_M, height / MM_PER_M, d / MM_PER_M, []
        )
        _need(
            not computed.has_error and _numbers([computed.net_area, computed.concrete_volume], 2),
            "11-1",
            "柱の積算から使える数量が返りません",
        )
        area, volume = jis_round(computed.net_area, 2), jis_round(computed.concrete_volume, 3)
        amount = self._record(
            "area",
            "S11",
            "柱の型枠面積とコンクリート体積",
            {"㎡": area, "m³": volume},
            "リスト",
            "製品の柱計算で四側面と断面・高さを算出した",
            roots,
            bbox=footprint.bbox,
        )
        await self._review("S11", {"明細": 1, "型枠面積": area, "コンクリート体積": volume})
        return {
            "name": symbol,
            "type": "柱",
            "floor_name": floor,
            "drawing_number": self.drawing,
            "formwork_area": area,
            "concrete_volume": volume,
            "calculation_reasons": computed.reasons,
            "根拠の鎖": [amount, *(record["番号"] for record in chain)],
            "quantity_notes": [
                f"図番 {self.drawing} / 根拠 {amount}",
                "保存記録と模擬入力による試験" if self.simulated else "柱 1 本の試行",
            ],
        }

    async def run(self, scenario):
        rows, stopped = [], None
        try:
            rows.append(await self._calc(scenario))
        except ColumnStop as exc:
            stopped = exc.step
            if not any(
                q["状態"] == "開いている" and q["手"] == exc.step for q in self.human_questions
            ):
                q = s0.question(
                    f"{self.prefix}-stop",
                    "柱 1 本の不足",
                    "選んだ柱",
                    str(exc),
                    str(exc),
                    stops="選んだ柱",
                )
                q.update({"手": stopped, "見せる図": {"図番": self.drawing, "頁": self.page}})
                self.human_questions.append(q)
        return {
            "段": self.stages,
            "止まった手": stopped,
            "明細": rows,
            "試験入力": self.simulated,
            "記録": list(self.records.values()),
            "AIへの問い": self.ai_questions,
            "人への問い": self.human_questions,
            "候補": self.candidates,
            "指摘": self.reviews,
            "審査の戻り先": self.review_routes,
            "費用": self.flow.ledger.summary(),
        }


def export_column(report):
    rows = report["明細"]
    if len(rows) != 1:
        raise ValueError("計算を終えた柱の明細 1 行が必要です")
    result = {
        "details": rows,
        "total_formwork_area": rows[0]["formwork_area"],
        "total_concrete_volume": rows[0]["concrete_volume"],
        "report_status": "draft",
    }
    return ExportService.export_excel(result).getvalue(), ExportService.export_pdf(
        result
    ).getvalue()
