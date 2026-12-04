"""保存した通し一回分の根拠を、再読取・再計算せず表示用に投影する。"""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sqlite3
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory


STAGES = tuple(f"S{i}" for i in range(12))
STATES = ("確定", "仮", "不明", "手拾い")
OPEN = {"開いている", "直す待ち", "人の確認待ち"}
MAX_BYTES = 2_000_000
MAX_QUESTIONS = 200
NAME = "表示用のまとめ.json"

# 文字列内の括弧は深さに含めない。ブロック末尾で分かれた引用符・エスケープも扱う。
_STRING_END = rb'(?:[^"\\]++|\\[\s\S])*+(?:(")|(\\?)\Z)'
_TOKEN = re.compile(rb'[][{}]|"' + _STRING_END)
_TAIL = re.compile(_STRING_END)
_ATOM = re.compile(rb'[^\s,\]}]+')
_SPACE = re.compile(rb'\s*')


class _Reader:
    def __init__(self, file):
        self.file = file
        self.buf = b""
        self.pos = 0

    def more(self):
        self.buf = self.file.read(256 * 1024)
        self.pos = 0
        return bool(self.buf)

    def peek(self):
        while self.pos < len(self.buf) or self.more():
            self.pos = _SPACE.match(self.buf, self.pos).end()
            if self.pos < len(self.buf):
                return self.buf[self.pos:self.pos + 1]
        return b""

    def take(self, char):
        if self.peek() != char:
            raise ValueError(f"保存記録の JSON に {char.decode()} がありません")
        self.pos += 1

    def value(self, read):
        first = self.peek()
        if not first:
            raise ValueError("保存記録が途中で切れています")
        pieces = bytearray() if read else None
        depth = 0
        string = escape = False
        while True:
            start = self.pos
            if string:
                match = _TAIL.match(self.buf, start + int(escape))
                self.pos = match.end()
                string, escape = not match[1], bool(match[2])
                if not string and not depth:
                    break
            elif first not in (b"{", b"[", b'"'):
                match = _ATOM.match(self.buf, start)
                if not match:
                    raise ValueError("保存記録の値が不正です")
                self.pos = match.end()
                if self.pos < len(self.buf):
                    break
            if not string and first in (b"{", b"[", b'"'):
                for match in _TOKEN.finditer(self.buf, self.pos):
                    self.pos = match.end()
                    opening = self.buf[match.start()]
                    if opening == 34:
                        string, escape = not match[1], bool(match[2])
                        if string or depth:
                            continue
                    elif opening in (91, 123):
                        depth += 1
                        continue
                    else:
                        depth -= 1
                        if depth:
                            continue
                    break
                else:
                    self.pos = len(self.buf)
                if not depth and not string:
                    break
            if read:
                pieces.extend(self.buf[start:])
            if not self.more():
                if first not in (b"{", b"[", b'"'):
                    return json.loads(pieces) if read else None
                raise ValueError("保存記録が途中で切れています")
        if read:
            pieces.extend(self.buf[start:self.pos])
            return json.loads(pieces)


def _offset(reader):
    return reader.file.tell() - len(reader.buf) + reader.pos


class _QuestionItems:
    """一つの束だけで数万件ある。親の JSON と独立したカーソルで一件ずつ読む。"""
    def __init__(self, path, offset):
        self.path, self.offset = path, offset

    def __iter__(self):
        with self.path.open("rb") as source:
            source.seek(self.offset)
            reader = _Reader(source)
            reader.take(b"[")
            if reader.peek() != b"]":
                while True:
                    yield _question_entry(reader, self.path)
                    if reader.peek() == b"]":
                        break
                    reader.take(b",")


def _field_ranges(path, start):
    ranges = {}
    with path.open("rb") as source:
        source.seek(start)
        obj = _Reader(source)
        obj.take(b"{")
        while obj.peek() != b"}":
            key = obj.value(True)
            obj.take(b":")
            obj.peek()
            pos = _offset(obj)
            obj.value(False)
            ranges[key] = pos, _offset(obj) - pos
            if obj.peek() != b"}":
                obj.take(b",")
    return ranges


def _read_range(file, span):
    pos, size = span
    return json.loads(os.pread(file.fileno(), size, pos))


def _array_has_values(path, offset):
    with path.open("rb") as source:
        source.seek(offset)
        reader = _Reader(source)
        reader.take(b"[")
        return reader.peek() != b"]"


def _question_entry(reader, path):
    reader.peek()
    start = _offset(reader)
    reader.value(False)
    length = _offset(reader) - start
    if length <= 512 * 1024:
        return json.loads(os.pread(reader.file.fileno(), length, start))

    # キーの順序には頼らず束か単独かを見分ける。個別回答の親にある巨大な資料・
    # 頼った値・切り出し配列は表示しない。各子が自身の入力と根拠を持つ。
    spans = _field_ranges(path, start)
    def value(key):
        return _read_range(reader.file, spans[key])

    children = next((key for key in ("項目", "問いの項目") if key in spans
                     and os.pread(reader.file.fileno(), 1, spans[key][0]) == b"["
                     and _array_has_values(path, spans[key][0])), None)
    number = value("番号")
    if children and not (number.startswith("Q-S10-group-") and "質問の記録" in spans):
        return {"番号": number, "項目": _QuestionItems(path, spans[children][0])}
    keys = ("番号", "段", "手", "問い", "理由", "入力の型", "打ち込む型", "候補", "見せる図",
            "頁", "頁番号", "範囲_紙pt", "状態", "答え", "対象", "対象の記録", "差し替える記録",
            "反映先", "質問の記録", "元の回答の問い", "元の問いの番号", "元の問い", "まとめる範囲",
            "単位", "受ける形", "決まり", "宛て")
    result = {key: value(key) for key in keys if key in spans}
    if children:
        result["項目"] = _QuestionItems(path, spans[children][0])
    return result


def _saved_record(reader, path, needed):
    """管理台帳に複製された巨大な門・審査の中身を部材として展開しない。"""
    reader.peek()
    start = _offset(reader)
    reader.value(False)
    size = _offset(reader) - start
    if size <= 512 * 1024:
        return _read_range(reader.file, (start, size))
    spans = _field_ranges(path, start)
    number = _read_range(reader.file, spans["番号"])
    if number not in needed:
        return None
    keys = ("番号", "段", "対象", "状態", "理由", "出どころ", "問いの番号", "根拠の位置")
    record = {k: _read_range(reader.file, spans[k]) for k in keys if k in spans}
    pos, _ = spans["値"]
    if os.pread(reader.file.fileno(), 1, pos) != b"{":
        record["値"] = None
        return record
    fields = _field_ranges(path, pos)
    keys = {*DIMS, "種類", "符号", "元の部材", "部材", "符号の札", "階識別子", "床の階", "頁番号",
            "bbox_紙pt", "通り芯の区間", "断面の記録", "断面", "断面_mm", "平面寸法_mm",
            "理由", "先に確かめる問い", "積算入力の根拠", "拾い方", "長さの出どころ",
            "型枠の扱い", "底面の扱い", "小口の扱い", "柱を通す"}
    keys.update(k + "の既定" for k in ("型枠の扱い", "底面の扱い", "小口の扱い", "柱を通す"))
    # 外周そのものは画面へ転記しない。符号なしでも種類と形があるかの判定は保つ。
    for key in ("外周_mm", "線の端_mm", "壁芯_mm"):
        if key in fields:
            offset, _ = fields[key]
            if os.pread(reader.file.fileno(), 1, offset) == b"[" and _array_has_values(path, offset):
                record["_形の記録あり"] = True
                break
    record["値"] = {k: _read_range(reader.file, fields[k]) for k in keys if k in fields}
    return record


def stage_fields(path, arrays, scalars, mappings=(), *, needed_records=None):
    """指定した直下の配列は一項目ずつ、それ以外は読み飛ばす。"""
    with path.open("rb") as source:
        reader = _Reader(source)
        reader.take(b"{")
        if reader.peek() != b"}":
            while True:
                key = reader.value(True)
                reader.take(b":")
                if key in arrays:
                    reader.take(b"[")
                    if reader.peek() != b"]":
                        while True:
                            if key == "questions":
                                yield key, _question_entry(reader, path)
                            elif key == "値の記録" and needed_records is not None:
                                record = _saved_record(reader, path, needed_records)
                                if record is not None:
                                    yield key, record
                            else:
                                yield key, reader.value(True)
                            if reader.peek() == b"]":
                                break
                            reader.take(b",")
                    reader.take(b"]")
                elif key in mappings:
                    reader.take(b"{")
                    if reader.peek() != b"}":
                        while True:
                            name = reader.value(True)
                            reader.take(b":")
                            yield key, (name, reader.value(True))
                            if reader.peek() == b"}":
                                break
                            reader.take(b",")
                    reader.take(b"}")
                elif key in scalars:
                    yield key, reader.value(True)
                else:
                    reader.value(False)
                if reader.peek() == b"}":
                    break
                reader.take(b",")
        reader.take(b"}")
        if reader.peek():
            raise ValueError("保存記録の末尾に別の値があります")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _page(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and (m := re.fullmatch(r"p?(\d+)", value)):
        return int(m[1])
    return None


def _box(value):
    if isinstance(value, list) and len(value) == 4 and all(type(n) in (float, int) for n in value):
        return value
    return None


def _place(record):
    value = record.get("値") or {}
    loc = record.get("根拠の位置") or {}
    paper = loc.get("紙の上の位置") or {}
    return {"頁": _page(loc.get("頁番号")) or _page(value.get("頁番号")) or _page(loc.get("頁")),
            "bbox_紙pt": _box(paper.get("bbox_pt")) or _box(value.get("bbox_紙pt"))}


def _crop(q):
    images = q.get("見せる図") or []
    images = images if isinstance(images, list) else [images]
    page = _page(q.get("頁番号")) or _page(q.get("頁"))
    bounds = _box(q.get("範囲_紙pt"))
    marks, seen = [], set()
    for image in images:
        if not isinstance(image, dict):
            continue
        image_page = _page(image.get("頁番号")) or _page(image.get("頁"))
        if page and image_page and page != image_page:
            continue
        page = page or image_page
        bounds = bounds or _box(image.get("範囲_紙pt"))
        paper = image.get("紙の上の位置") or {}
        for mark in [*(image.get("印") or []), image.get("bbox_紙pt"), paper.get("bbox_pt")]:
            if _box(mark) and tuple(mark) not in seen:
                seen.add(tuple(mark))
                marks.append(mark)
    # 表示範囲だけを紙面座標で広げる。原図を測った位置は「印」にそのまま残す。
    if marks:
        x, y = min(b[0] for b in marks), min(b[1] for b in marks)
        u, v = max(b[2] for b in marks), max(b[3] for b in marks)
        pad = max(20, (u - x) / 4, (v - y) / 4)
        if not bounds or not (bounds[0] < x and bounds[1] < y and bounds[2] > u and bounds[3] > v):
            expanded = [max(0, x - pad), max(0, y - pad), u + pad, v + pad]
            bounds = expanded if not bounds else [
                min(bounds[0], expanded[0]), min(bounds[1], expanded[1]),
                max(bounds[2], expanded[2]), max(bounds[3], expanded[3])]

    return {"頁": page, "範囲_紙pt": bounds, "印": marks}


DIMS = {"幅_mm": "幅", "せい_mm": "せい", "長さ_mm": "長さ", "内法の長さ_mm": "内法の長さ",
        "高さ_mm": "高さ", "厚さ_mm": "厚さ", "柱の高さ_mm": "柱の高さ",
        "端部の長さ_mm": "端部の長さ", "中央の長さ_mm": "中央の長さ",
        "天端の床からの高さ_mm": "天端（階相対）", "下端の床からの高さ_mm": "下端（階相対）",
        "天端_1階基準_mm": "天端", "下端_1階基準_mm": "下端", "下端_階相対_mm": "下端（階相対）"}
KINDS = {"基礎梁", "独立基礎", "柱の台", "柱", "大梁", "小梁", "床", "壁"}
MEMBERS = {"支え", "梁", "基礎", "床", "壁", "階段", "その他"}
HEIGHTS = {"梁の高さ", "柱の高さ", "床の高さ"}
ORIGINS = {"文字": "図面の文字", "線": "図面の線", "人": "人の答え", "仮置き": "仮の値"}
SKIP_TARGETS = {"床の面積の検算", "床の閉じない辺", "床の輪郭待ち", "基礎の部材と接続順"}


def _readings(record):
    v = record.get("値") or {}
    source = record.get("出どころ")
    origin = "AI の答え" if str(source).startswith("AI") else ORIGINS.get(source, source)
    dims = dict(v)
    names = dict(DIMS)
    section = v.get("断面")
    if isinstance(section, dict) and not v.get("断面の記録"):
        dims.update(section)
        if isinstance(section.get("断面"), dict):
            dims.update(section["断面"])
        for part in ("端部", "中央"):
            detail = section.get(part)
            if isinstance(detail, dict):
                for key, label in DIMS.items():
                    if key in detail:
                        names[part + key] = f"{part}の{label}"
                        dims[part + key] = detail[key]
    for field, labels in (("断面_mm", ("断面の幅", "断面の奥行")), ("平面寸法_mm", ("平面の幅", "平面の奥行"))):
        pair = v.get(field)
        if isinstance(pair, list) and len(pair) == 2:
            for label, amount in zip(labels, pair):
                key = f"{label}_mm"
                names[key], dims[key] = label, amount
    result = {}
    for key, name in names.items():
        if key not in dims:
            continue
        amount = dims[key]
        if amount is not None and type(amount) not in (int, float):
            continue
        unit = "mm（1階の床から）" if "1階基準" in key else "mm"
        item = {"名前": name, "値": amount, "単位": unit, "出どころ": origin,
                "根拠の位置": _place(record), "記録の番号": record["番号"]}
        if key == "端部の長さ_mm" and dims.get("長さの出どころ"):
            item["出どころ"] = dims["長さの出どころ"]
        if amount is None:
            item.update(出どころ=None, 決まらない理由=record.get("理由") or "読み取った値の記録がない")
        elif not item["出どころ"]:
            item["出どころ"] = "出どころ未記録"
        if q := record.get("問いの番号"):
            item["問いの番号"] = q
        result[key] = item
    return result


def _handling(v):
    result = []
    for item in v.get("拾い方") or []:
        if isinstance(item, dict) and type(item.get("既定")) is bool:
            result.append({k: item[k] for k in ("項目", "採った扱い", "既定")})
    for key in ("型枠の扱い", "底面の扱い", "小口の扱い", "柱を通す"):
        if key in v and v[key] is not None:
            default = v.get(key + "の既定")
            result.append({"項目": key, "採った扱い": str(v[key]), "既定": default})
    return result


def _formula(v, unit):
    amount = v.get(unit)
    if type(amount) not in (int, float):
        return None
    evidence = v.get("手拾いの数量根拠") or {}
    formula = evidence.get("計算式")
    if not formula:
        units = ("㎡", "m²", "m2") if unit == "㎡" else ("m³", "m3", "㎥")
        lines = [line for line in v.get("計算の根拠") or [] if isinstance(line, str)
                 and any(mark in line for mark in units) and re.search(r"\d", line)]
        if any(re.search(r"[×÷+*/＝=]", line) for line in lines):
            formula = "\n".join(lines)
    return {"式": formula, "値": amount, "単位": unit}


def _refs(value):
    if isinstance(value, str):
        return [value]
    return [ref for ref in value if isinstance(ref, str)] if isinstance(value, (list, tuple)) else []


def _record(row):
    """段をまたいで使うのは表示・突合に要る欄だけ。画像と試行履歴を保持しない。"""
    v = row.get("値") or {}
    v = v if isinstance(v, dict) else {}
    kind = v.get("種類")
    refs = _refs(row.get("頼った値"))
    qids = _refs(row.get("問いの番号")) + _refs(v.get("先に確かめる問い"))
    shape = any(v.get(k) for k in ("外周_mm", "断面_mm", "平面寸法_mm", "線の端_mm", "壁芯_mm", "単位変換"))
    return dict(shape=shape or row.get("_形の記録あり", False), tag=v.get("符号の札"), id=row["番号"], symbol=v.get("符号"), kind=kind, floor=v.get("階識別子") or v.get("床の階"),
                loc=_place({**row, "値": v}), grid=v.get("通り芯の区間"), section=v.get("断面の記録"),
                origin=v.get("元の部材") or v.get("部材"), refs=refs, questions=qids,
                reads=_readings({**row, "値": v}), handling=_handling(v), reason=v.get("理由") or row.get("理由"),
                state=row.get("状態"), stage=row.get("段"), source_ids=v.get("積算入力の根拠") or {})


class Members:
    def __init__(self):
        self.data = {}
        self.marks = {}
        self.shapes = {}
        self.parents = {}
        self.heights = defaultdict(list)
        self.quantities = {}

    def add(self, stage, field, raw):
        if raw.get("差し替え先") or (raw.get("仮置き") or {}).get("行き先") in ("参考として残した", "関係しない"):
            return
        if raw.get("対象") in SKIP_TARGETS or not isinstance(raw.get("値"), dict):
            return
        r = _record(raw)
        number = r["id"]
        self.data[number] = r
        if stage == "S4":
            self.marks[number] = r
        elif stage in ("S5", "S6"):
            self.shapes[number] = field
            # 接する柱を梁の別名にしない。前段の同じ部材、またはその符号の札だけ。
            tag = r["tag"] if isinstance(r["tag"], str) else None
            links = _refs(r["origin"]) + _refs(tag) + r["refs"]
            parents = [n for n in links if
                       (self.shapes.get(n) == field and self.data[n]["stage"] != stage) or
                       (n in self.marks and r["symbol"] and self.marks[n]["symbol"] == r["symbol"])]
            self.parents[number] = list(dict.fromkeys(parents))
        elif stage == "S7":
            for ref in _refs(r["origin"]) or [n for n in r["refs"] if n in self.shapes]:
                self.heights[ref].append(number)
        elif stage == "S11":
            v = raw["値"]
            member = v["部材の記録"]
            if member in self.quantities:
                raise ValueError("同じ部材に複数の現行数量があります")
            self.quantities[member] = r, {k: _formula(v, u) for k, u in (("面積", "㎡"), ("体積", "m³"))}

    def adopt(self, raw):
        number = raw.get("番号")
        if number in self.data:
            self.data[number] = _record(raw)

    def lineage(self, number):
        pending = [number]
        seen = set()
        while pending:
            item = pending.pop()
            if item not in seen:
                seen.add(item)
                yield item
                pending.extend(reversed(self.parents.get(item, ())))

    def project(self):
        rows, linked, asking = [], defaultdict(set), defaultdict(set)
        discarded, origin_counts = Counter(), Counter()
        areas = {"仮": Decimal(0), "確定": Decimal(0)}
        covered = set()
        for member in [*self.quantities, *reversed(self.shapes), *self.marks]:
            if member in covered:
                continue
            sources = list(self.lineage(member))
            covered.update(sources)
            quantity, formula = self.quantities.get(member, (None, {"面積": None, "体積": None}))
            history = [self.data[n] for n in sources if n in self.data]
            if quantity:
                history.append(quantity)
            def first(key):
                return next((r[key] for r in history if r[key] not in (None, "", "不明")), None)

            symbol = next((r["symbol"] for r in history if r["symbol"] and
                           r["symbol"] not in self.data and r["symbol"] not in (member, r["id"], "不明")), None)
            kind = first("kind")
            if not symbol and (kind in (None, "その他", "種類が未確認", "未確認") or
                               not any(r["shape"] for r in history)):
                # 後段の「形を保持した」より、元の輪郭を確かめた段で記録した理由を使う。
                original = next((r["reason"] for r in reversed(history) if r is not quantity and r["reason"]), None)
                discarded[original or first("reason") or "種類と符号の記録がない"] += 1
                continue
            number = f"R-{len(rows) + 1:04}"
            # 種類「基礎」だけでは独立基礎か布基礎かは決まらない。
            category = {"スラブ": "床", "床板": "床", "基礎の上の台": "柱の台"}.get(kind, kind)
            if category not in KINDS:
                category = "種類が未確認"
            loc = next((r["loc"] for r in history if r["loc"]["bbox_紙pt"]), history[0]["loc"])
            state = quantity["state"] if quantity and quantity["state"] in STATES else "不明"
            reasons = []
            if quantity and state == "確定":
                for field, ref in quantity["source_ids"].items():
                    source = self.data.get(ref) if isinstance(ref, str) else None
                    if source and (source["state"] == "仮" or
                                   source["reads"].get(field, {}).get("出どころ") == "仮の値"):
                        state = "仮"
                        reasons.append("積算入力の根拠に仮の値がある")
                        break
            if state != "確定":
                reasons.append((quantity or history[0])["reason"] or "確定した数量の記録がない")
            if not quantity:
                reasons.append("この部材の数量記録がない")
            if category == "種類が未確認":
                reasons.append("表示区分を確かめられる種類の記録がない")
            extra = []
            for r in history:
                extra.extend(_refs(r["section"]))
                extra.extend(self.heights.get(r["id"], ()))
                extra.extend(_refs(list(r["source_ids"].values())))
            readings = {}
            handling = []
            for r in [*reversed(history), *(self.data[n] for n in dict.fromkeys(extra) if n in self.data)]:
                linked[r["id"]].add(number)
                for qid in r["questions"]:
                    asking[qid].add(number)
                for value in r["reads"].values():
                    readings[(value["名前"], value["記録の番号"])] = value
                for treatment in r["handling"]:
                    if type(treatment["既定"]) is bool:
                        if treatment not in handling:
                            handling.append(treatment)
                    else:
                        reasons.append(f"{treatment['項目']}は「{treatment['採った扱い']}」。既定かどうかの記録がない")
            if quantity:
                for name, item in formula.items():
                    if item and name == "面積" and state in areas:
                        areas[state] += Decimal(str(item["値"]))
                    if item and not item["式"]:
                        reasons.append(f"{name}は{item['値']}{item['単位']}。数字を入れた式の記録がない")
                        formula[name] = None
            row = {"番号": number, "区分": category, "符号": symbol, "階": first("floor"),
                   "場所": {**loc, "通り芯の区間": first("grid")}, "読んだ値": list(readings.values()),
                   "拾い方": handling, "数式": formula, "状態": state,
                   "決まらない理由": list(dict.fromkeys(reasons)), "先に答える問い": []}
            rows.append(row)
            origin_counts[(quantity or history[0])["stage"]] += 1
        return rows, linked, asking, discarded, origin_counts, {k: float(v) for k, v in areas.items()}


class Questions:
    """段ごとに複製された問いと元番号を一時ファイル上で照合する。"""
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE question(id TEXT PRIMARY KEY, stage INTEGER, body TEXT, weight INTEGER);
            CREATE TABLE alias(id TEXT PRIMARY KEY, parent TEXT, same_scope INTEGER);
            CREATE TABLE closed(id TEXT PRIMARY KEY);
            CREATE TABLE answer(id TEXT PRIMARY KEY, value TEXT);
        """)

    def add(self, stage, q):
        number = q["番号"]
        children = q.get("項目") or q.get("問いの項目") or []
        # 第10段が同じ答えを適用できると判定した束。ほかの段の個別入力欄は別々の問い。
        shared = stage == "S10" and q.get("質問の記録") and number.startswith("Q-S10-group-")
        if children and not shared:
            for child in children:
                self.add(stage, child)
            return
        origin = q.get("段") if q.get("段") in STAGES else stage
        targets = set(_refs(q.get("対象の記録")) + _refs(q.get("差し替える記録")) + _refs(q.get("対象")))
        targets.update(_refs(q.get("反映先")))
        ids = []
        for child in children:
            ids.append(child["番号"])
            targets.update(_refs(child.get("対象の記録")) + _refs(child.get("対象")))
        weight = max(1, len(ids))
        if stage == "S10" and q.get("元の回答の問い"):
            ids.extend(_refs(q.get("元の問いの番号")) + _refs(q["元の回答の問い"]))
            original = q.get("元の問い") or {}
            targets.update(_refs(original.get("対象の記録")) + _refs(original.get("対象")))
        ids = list(dict.fromkeys(ids))
        groups = q.get("まとめる範囲")
        if groups and not children and q.get("状態") in OPEN and q.get("答え") is None:
            # 明記された共通回答の適用範囲を使う。文章だけで同一視しない。
            key = _json([origin, groups, *[q.get(k) for k in (
                "手", "入力の型", "問い", "理由", "候補", "単位", "受ける形", "決まり", "宛て", "状態")]])
            self.db.execute("CREATE TABLE IF NOT EXISTS scope(key TEXT PRIMARY KEY, id TEXT)")
            self.db.execute("INSERT OR IGNORE INTO scope VALUES(?,?)", (key, number))
            parent, = self.db.execute("SELECT id FROM scope WHERE key=?", (key,)).fetchone()
            if parent != number:
                ids.append(number)
                number = parent
        state = q.get("状態")
        body = {"番号": number, "段": origin, "問いの文": q.get("問い") or "",
                "理由": q.get("理由") or "", "入力の型": q.get("入力の型") or q.get("打ち込む型"),
                "候補": q.get("候補") or [], "見せる図": _crop(q), "状態": state,
                "答え": q.get("答え"), "対象": sorted(targets)}
        if ids and number != q["番号"]:
            old = self.db.execute("SELECT body FROM question WHERE id=?", (number,)).fetchone()
            if old:
                previous = json.loads(old[0])
                previous["対象"] = sorted(set(previous["対象"]) | targets)
                body = previous
        self.db.execute("INSERT OR REPLACE INTO question VALUES(?,?,?,?)",
                        (number, STAGES.index(origin), _json(body), weight))
        same_scope = not shared and bool(groups) and not q.get("元の回答の問い")
        self.db.executemany("INSERT OR REPLACE INTO alias VALUES(?,?,?)",
                            ((i, number, int(same_scope)) for i in ids if i != number))

    def resolved(self, linked, asking, rows):
        by_number = {r["番号"]: r for r in rows}
        query = """SELECT q.id, body, weight FROM question q LEFT JOIN alias a ON a.id=q.id
                   WHERE a.id IS NULL ORDER BY stage, q.id"""
        self.db.execute("CREATE INDEX alias_parent ON alias(parent)")
        for number, body, weight in self.db.execute(query):
            question = json.loads(body)
            targets = question.pop("対象")
            aliases = list(self.db.execute(
                """WITH RECURSIVE children(id,same_scope) AS
                   (SELECT id,same_scope FROM alias WHERE parent=?
                    UNION SELECT a.id,a.same_scope FROM alias a JOIN children c ON a.parent=c.id)
                   SELECT id,same_scope FROM children""", (number,)))
            ids = [number, *(ident for ident, _ in aliases)]
            affected = set().union(*(linked[t] for t in targets if t in linked))
            for ident in ids:
                affected.update(asking.get(ident, ()))
            question["答えると決まる行"] = sorted(affected)
            answer = self.db.execute("SELECT value FROM answer WHERE id=?", (number,)).fetchone()
            if answer:
                question["答え"] = json.loads(answer[0])
                if self.db.execute("SELECT 1 FROM closed WHERE id=?", (number,)).fetchone():
                    question["状態"] = "閉じた"
            elif self.db.execute("SELECT 1 FROM closed WHERE id=?", (number,)).fetchone():
                question["状態"] = "閉じた"
            if question["状態"] in OPEN:
                for row in question["答えると決まる行"]:
                    by_number[row]["先に答える問い"].append(number)
            yield question, weight + sum(scope for _, scope in aliases)


def _load(source, members, questions):
    missing = [s for s in STAGES if not (source / f"{s}.json").is_file()]
    if missing:
        raise ValueError("段の記録本体が不足しています（" + "、".join(missing) + "）。測定表から行と問いを復元できません")
    progress, fingerprints = [], set()
    parts = {"S3": {"records"}, "S4": {"符号"}, "S5": MEMBERS, "S6": MEMBERS,
             "S7": HEIGHTS, "S10": {"値の記録", "除いた記録"}, "S11": {"数量"}}
    for stage in STAGES:
        path = source / f"{stage}.json"
        metric = fingerprint = None
        for key, value in stage_fields(path, {"questions", "答えで閉じた問い"} | parts.get(stage, set()),
                                       {"通しの測定", "原本の指紋"},
                                       {"人の答え"} if stage in ("S10", "S11") else set(),
                                       needed_records=members.data):
            if key == "通しの測定":
                metric = value
            elif key == "原本の指紋":
                fingerprint = value
            elif key == "値の記録":
                members.adopt(value)
            elif key == "除いた記録":
                if isinstance(value, str):
                    members.shapes.pop(value, None)
                    members.marks.pop(value, None)
                    members.data.pop(value, None)
            elif key == "人の答え":
                number, accepted = value
                questions.db.execute("INSERT OR REPLACE INTO answer VALUES(?,?)", (number, _json(accepted)))
            elif key == "questions":
                questions.add(stage, value)
            elif key == "答えで閉じた問い":
                questions.db.execute("INSERT OR IGNORE INTO closed VALUES(?)", (value,))
            else:
                members.add(stage, key, value)
        if metric is None and (measured := source / f"{stage}-測定.json").is_file():
            metric = dict(stage_fields(measured, set(), {"段", "門", "決まった", "全部"}))
        if not metric or metric.get("段") != stage or not isinstance(metric.get("門"), str) or any(
                type(metric.get(k)) is not int for k in ("決まった", "全部")):
            raise ValueError(f"{stage} の門と件数が不足しています")
        if not isinstance(fingerprint, str) or not fingerprint:
            raise ValueError(f"{stage} の原本の指紋がありません")
        fingerprints.add(fingerprint)
        if len(fingerprints) != 1:
            raise ValueError(f"{stage} の原本の指紋が一致しません")
        progress.append({k: metric[k] for k in ("段", "門", "決まった", "全部")})
    return fingerprints.pop(), progress


def _complete(row):
    loc = row["場所"]
    return bool(loc["頁"] and loc["bbox_紙pt"] and any(
        r["値"] is not None and r["出どころ"] not in (None, "出どころ未記録") and
        r["根拠の位置"]["頁"] and r["根拠の位置"]["bbox_紙pt"] for r in row["読んだ値"])
        and row["拾い方"] and all(f and f["式"] for f in row["数式"].values()))


def make_view(source: Path, destination: Path, revision: str):
    """完成した JSON を原子的に配置し、束ねる前の数と検証用の実測を返す。"""
    with TemporaryDirectory(prefix="formwork-view-") as work:
        folder = Path(work)
        with closing(sqlite3.connect(folder / "questions.sqlite")) as db:
            members, questions = Members(), Questions(db)
            fingerprint, progress = _load(source, members, questions)
            rows, linked, asking, discards, by_stage, areas = members.project()
            question_counts = Counter()
            opened = before = total = 0
            # 大量の問いがある失敗例も、JSON 全体をメモリに載せず全件を残す。
            body = folder / "questions.jsonl"
            with body.open("wb") as spool:
                for q, weight in questions.resolved(linked, asking, rows):
                    if total:
                        spool.write(b",")
                    spool.write(_json(q).encode())
                    question_counts[q["段"]] += 1
                    if q["状態"] in OPEN:
                        opened += 1
                        before += weight
                    total += 1
        counts = {"区分ごとの行": dict(Counter(r["区分"] for r in rows)),
                  "状態ごとの行": {state: 0 for state in STATES} | dict(Counter(r["状態"] for r in rows)),
                  "面積": areas, "開いている問い": opened,
                  "行にしなかった記録": [{"理由": k, "件数": v} for k, v in sorted(discards.items())],
                  "多すぎる": None}
        head = {"版": 1, "原本の指紋": fingerprint, "作った版": revision,
                "作った時刻": datetime.now(timezone.utc).isoformat(timespec="seconds"), "進み": progress, "行": rows}
        destination.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=destination, prefix=".view-", delete=False) as out:
            tmp = Path(out.name)
            try:
                out.write(_json(head)[:-1].encode() + ',"問い":['.encode())
                with body.open("rb") as spool:
                    shutil.copyfileobj(spool, out)
                out.write('],"数":'.encode())
                size = out.tell() + len(_json(counts).encode()) + 1
                if total > MAX_QUESTIONS or size > MAX_BYTES:
                    counts["多すぎる"] = {"問い": total, "判定時のバイト数": size,
                                      "段ごとの件数": {s: {"行": by_stage[s], "問い": question_counts[s]} for s in STAGES}}
                out.write(_json(counts).encode() + b"}")
                out.flush()
                os.replace(tmp, destination / NAME)
            finally:
                tmp.unlink(missing_ok=True)
        return {"数": counts, "束ねる前の開いている問い": before, "根拠が4つそろった行": sum(map(_complete, rows)),
                "バイト数": (destination / NAME).stat().st_size}
