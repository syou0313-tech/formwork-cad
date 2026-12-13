"""保存した通し一回分の根拠を、再読取・再計算せず表示用に投影する。"""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

from . import reading_diagnosis


STAGES = tuple(f"S{i}" for i in range(12))
STATES = ("確定", "仮", "不明", "手拾い")
OPEN = {"開いている", "直す待ち", "人の確認待ち"}
MAX_BYTES = 2_000_000
MAX_QUESTIONS = 200
MAX_PER_QUESTION_TEXT = 20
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
    keys = ("番号", "段", "手", "種類", "問い", "理由", "入力の型", "打ち込む型", "候補", "見せる図",
            "頁", "頁番号", "範囲_紙pt", "状態", "答え", "対象", "対象の記録", "差し替える記録",
            "反映先", "頼った値", "質問の記録", "元の回答の問い", "元の問いの番号", "元の問い", "まとめる範囲",
            "単位", "受ける形", "決まり", "宛て", "符号", "後ろの問いの候補")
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
    if needed is not None and number not in needed:
        return None
    keys = ("番号", "段", "対象", "状態", "理由", "出どころ", "問いの番号", "項目の問いの番号", "頼った値", "根拠の位置")
    record = {k: _read_range(reader.file, spans[k]) for k in keys if k in spans}
    pos, _ = spans["値"]
    if os.pread(reader.file.fileno(), 1, pos) != b"{":
        record["値"] = None
        return record
    fields = _field_ranges(path, pos)
    keys = {*DIMS, "種類", "符号", "元の部材", "部材", "符号の札", "階識別子", "床の階", "頁番号",
            "bbox_紙pt", "通り芯の区間", "通り", "図", "棟", "柱の階", "断面の記録", "断面", "断面_mm", "平面寸法_mm",
            "線の照合済み", "同定した線の対", "決めた道", "対象外", "支えの候補外", "探索結果", "両端の接続",
            "棚の記録", "行き先の内訳", "保留の理由", "元の記録",
            "理由", "先に確かめる問い", "線の対", "候補の札", "行き先", "行き先の候補",
            "部材の種類", "部材の番号", "断面の候補", "輪郭候補_mm", "積算入力の根拠", "拾い方", "長さの出どころ",
            "型枠の扱い", "底面の扱い", "小口の扱い", "柱を通す",
            "交点", "両端の支え", "向き_deg", "積算の種類", "端の面の拾い方", "未確認"}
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
                            elif key in ("records", "値の記録"):
                                record = _saved_record(reader, path, needed_records if key == "値の記録" else None)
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


def _pick_targets(material, center):
    if not isinstance(material, dict):
        return []
    def point(p):
        return isinstance(p, (list, tuple)) and len(p) == 2 and all(type(v) in (int, float) and math.isfinite(v) for v in p)
    targets = [p for p in material.get("足りない辺_紙pt") or () if point(p)]
    targets += [p for shape in material.get("四角_紙pt") or () if isinstance(shape, list) for p in shape if point(p)]
    crossings = [p for p in material.get("交点_紙pt") or () if point(p)]
    if crossings and not targets:
        targets.append(min(crossings, key=lambda p: math.dist(p, center)))
    return targets


def _crop(q):
    images = q.get("見せる図") or []
    images = images if isinstance(images, list) else [images]
    page = _page(q.get("頁番号")) or _page(q.get("頁"))
    bounds = _box(q.get("範囲_紙pt"))
    marks, seen = [], set()
    # 通り芯候補の幅か高さがゼロのときは、表示の印だけ線の両側に1点ずつ広げる。
    grid = q.get("手") == "2-1" and q.get("候補") == ["使う（名前を入力する）", "使わない"]

    def mark_box(box):
        if grid:
            x, y, u, v = box
            if x == u and y < v:
                return [max(0, x - 1), y, u + 1, v]
            if y == v and x < u:
                return [x, max(0, y - 1), u, v + 1]
        return box

    if grid and bounds:
        marks.append(mark_box(bounds))
        seen.add(tuple(bounds))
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
                marks.append(mark_box(mark))
    # 表示範囲だけを紙面座標で広げる。原図を測った位置は「印」にそのまま残す。
    if marks:
        x, y = min(b[0] for b in marks), min(b[1] for b in marks)
        u, v = max(b[2] for b in marks), max(b[3] for b in marks)
        # 図の上で指す問いは、指す先（開いた端・候補の四角・いちばん近い交点）も切り出しに入れる。
        for p in _pick_targets(q.get("指す材料"), ((x + u) / 2, (y + v) / 2)):
            x, y, u, v = min(x, p[0]), min(y, p[1]), max(u, p[0]), max(v, p[1])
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

# 一つの答えを束の全件に配ってよい問い（手, 入力の型）と、積算士の目線での理由。
# 答えが符号の性質（リストの一行で決まる断面・厚さ）であり、置かれた場所で変わらない物だけを並べる。
# 長さ・端・位置・線の対・高さ（段差で場所ごとに変わり得る）・手拾い・審査は、同じ符号でも束ねない。
SAME_ANSWER = {
    ("3-2", "I3"): "同じ符号の断面はリストの一行で決まる",
    ("3-5", "I3"): "同じ符号の断面はリストの一行で決まる",
    ("3-5", "I1"): "同じ符号の断面はリストの一行で決まる",
    ("3-7", "I1"): "同じ符号の床の厚さはリストの一行で決まる",
    ("3-8", "I1"): "同じ符号の壁の厚さはリストの一行で決まる",
    ("5-1", "I1"): "同じ符号の支えの断面寸法はリストの一行で決まる",
}
# 表示用の本体に出さず、束ね・並べの判定にだけ使う欄。
HIDDEN = ("対象", "更新先", "手", "符号")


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


def _group_readings(readings, reasons, marks):
    """同一寸法の読みを束ねる。複数の部材が参照する原記録は変更しない。"""
    dimensions = defaultdict(list)
    for item in readings:
        dimensions[(item["名前"], item["単位"])].append(item)
    known, unknown = [], []
    for (name, _unit), items in dimensions.items():
        by_amount = defaultdict(list)
        for item in items:
            by_amount[item["値"]].append(item)
        missing = by_amount.pop(None, [])
        if missing:
            if by_amount or len(missing) > 1:
                reasons.extend(item["決まらない理由"] for item in missing)
            if not by_amount:
                unknown.append(missing[0])
        if len(by_amount) > 1:
            reasons.append(f"{name}の読みが食い違う")
        for matches in by_amount.values():
            # 梁の線を選択していても、値の根拠から符号の文字へ戻れるようにする。
            located = [item for item in matches
                       if item["根拠の位置"]["頁"] and item["根拠の位置"]["bbox_紙pt"]]
            representative = next((item for item in located if item["記録の番号"] in marks),
                                  located[0] if located else matches[0])
            origins = dict.fromkeys(item["出どころ"] for item in matches)
            known.append({**representative, "出どころ": "／".join(origins)})
    return known + unknown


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


def _grid_place(grid):
    """保存した二軸の札が一意に示す通り・端または交点だけを表示する。"""
    if not isinstance(grid, dict):
        return None
    if all(isinstance(grid.get(k), str) and grid[k] for k in ("通り", "から", "まで")):
        return {k: grid[k] for k in ("通り", "から", "まで")}
    if "交点" in grid:
        labels = grid["交点"]
        if isinstance(labels, list) and len(labels) == 2 and all(isinstance(n, str) and n for n in labels):
            return {"交点": labels}
        return None
    x, y = (grid.get(axis) for axis in ("X", "Y"))
    x = [x] if isinstance(x, str) else x
    y = [y] if isinstance(y, str) else y
    if not (isinstance(x, list) and isinstance(y, list) and x and y
            and all(isinstance(n, str) and n for n in (*x, *y))):
        return None
    if len(x) == len(y) == 1:
        return {"交点": [x[0], y[0]]}
    for line, ends in ((x, y), (y, x)):
        if len(line) == 1 and len(ends) == 2 and ends[0] != ends[1]:
            return {"通り": line[0], "から": ends[0], "まで": ends[1]}
    return None


def _bbox_mm(points):
    points = [p for p in points if isinstance(p, (list, tuple)) and len(p) == 2
              and all(type(c) in (int, float) for c in p)]
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _provisional_shape(v):
    """仮の行の場所に使う、梁の線の端または外周の範囲（mm）。"""
    for key in ("線の端_mm", "外周_mm"):
        raw = v.get(key)
        if isinstance(raw, list) and raw:
            flat = [p for item in raw for p in (item if item and isinstance(item[0], (list, tuple)) else [item])]
            if box := _bbox_mm(flat):
                return key == "線の端_mm", box
    return False, None


def _fit_point(v):
    crossing = v.get("交点")
    if isinstance(crossing, dict):
        mm, pt = crossing.get("位置_mm"), crossing.get("位置_紙pt")
        if all(isinstance(p, (list, tuple)) and len(p) == 2 and all(type(c) in (int, float) for c in p)
               for p in (mm, pt)):
            return list(mm), list(pt)
    return None


def _record(row):
    """段をまたいで使うのは表示・突合に要る欄だけ。画像と試行履歴を保持しない。"""
    v = row.get("値") or {}
    v = v if isinstance(v, dict) else {}
    kind = v.get("種類")
    refs = _refs(row.get("頼った値"))
    qids = _refs(row.get("項目の問いの番号") or row.get("問いの番号")) + _refs(v.get("先に確かめる問い"))
    shape = any(v.get(k) for k in ("外周_mm", "断面_mm", "平面寸法_mm", "線の端_mm", "壁芯_mm", "単位変換"))
    span_tags = _refs(v.get("符号の札"))
    if v.get("同定した線の対") and v.get("決めた道") == "符号の札":
        span_tags.extend(n for n in _refs(v.get("候補の札")) if n in refs)
    return dict(excluded=reading_diagnosis.excluded(row), shape_issues=reading_diagnosis.shape_issues(row, v),
                shape=shape or row.get("_形の記録あり", False), tag=v.get("符号の札"), id=row["番号"], symbol=v.get("符号"), kind=kind, floor=v.get("階識別子") or v.get("床の階"),
                loc=_place({**row, "値": v}), grid=_grid_place(v.get("通り芯の区間") or v.get("通り")),
                target=row.get("対象"), scope=(v.get("棟"), v.get("図"), v.get("床の階"), v.get("柱の階")),
                section=v.get("断面の記録"), span_tags=span_tags,
                beam_line=row.get("対象") == "梁のスパン" and (
                    bool(v.get("同定した線の対")) or bool(v.get("線の照合済み")) or row.get("状態") == "確定"),
                origin=v.get("元の部材") or v.get("部材"), refs=refs, questions=qids,
                reads=_readings({**row, "値": v}), handling=_handling(v), reason=v.get("理由") or row.get("理由"),
                state=row.get("状態"), stage=row.get("段"), source_ids=v.get("積算入力の根拠") or {},
                beam_ends=_provisional_shape(v)[0], box_mm=_provisional_shape(v)[1], fit=_fit_point(v),
                crossing=(v.get("交点") or {}).get("通り") if isinstance(v.get("交点"), dict) else None,
                ends=v.get("両端の支え") if isinstance(v.get("両端の支え"), dict) else {},
                heading=v.get("向き_deg"), calc_kind=v.get("積算の種類"),
                end_face=v.get("端の面の拾い方") if isinstance(v.get("端の面の拾い方"), dict) else None,
                unconfirmed=[u for u in v.get("未確認") or [] if isinstance(u, str)]
                if isinstance(v.get("未確認"), list) else [])


def _paper_fit(records):
    """第 5 段の交点の（mm, 紙 pt）の対から、軸ごとの一次式を作る。作れなければ None。"""
    points = [r["fit"] for r in records if r.get("fit")]
    scale = []
    for axis in (0, 1):
        low, high = min(points, key=lambda p: p[0][axis], default=None), max(points, key=lambda p: p[0][axis], default=None)
        if not low or high[0][axis] == low[0][axis]:
            return None
        scale.append((low[0][axis], low[1][axis], (high[1][axis] - low[1][axis]) / (high[0][axis] - low[0][axis])))

    def to_pt(box):
        (x0, y0), (x1, y1) = ((o + (c - a) * k for (a, o, k), c in zip(scale, point)) for point in
                              ((box[0], box[1]), (box[2], box[3])))
        return [round(min(x0, x1), 2), round(min(y0, y1), 2), round(max(x0, x1), 2), round(max(y0, y1), 2)]
    return to_pt


def _split_formula(formula):
    area = formula.get("面積")
    if area and area.get("式") and "／体積 " in area["式"] and formula.get("体積"):
        first, rest = area["式"].split("／体積 ", 1)
        area["式"] = first
        formula["体積"]["式"] = "仮: " + rest


def _end_face(record):
    """梁の端を基礎柱の面までにするか独立基礎の面までにするか。記録の語から組み立てる。"""
    face = record["end_face"]
    chosen = face.get("採った扱い")
    if not face or not isinstance(chosen, str) or not chosen:
        return None
    suffix = "までの内法_mm"
    spans = {k[:-len(suffix)]: face[k] for k in face if k.endswith(suffix) and type(face[k]) in (int, float)}
    text = chosen
    taken = next((name for name in spans if chosen.startswith(name + "まで")), None)
    if taken:
        text += f"。この扱いの内法は {round(spans[taken], 1)}mm"
        for name, amount in spans.items():
            if name != taken:
                text += f"。{name}までにすると内法は {round(amount, 1)}mm"
    return {"項目": "梁の端の面", "採った扱い": text, "既定": "既定" in chosen}


def _provisional(row, history, quantity, data, to_pt):
    """第 11 段の仮の数量の行を、場所・式・拾い方まで見せられる形にする。値は変えない。"""
    reasons = row["決まらない理由"]
    for item in row["読んだ値"]:
        if isinstance(item.get("値"), float):
            item["値"] = round(item["値"], 1)
    _split_formula(row["数式"])
    shaped = next((r for r in history if r["beam_ends"] and r["box_mm"]), None) or \
        next((r for r in history if r["box_mm"]), None)
    box = None
    if shaped and to_pt:
        box = to_pt(shaped["box_mm"])
    elif shaped:
        reasons.append("交点の紙座標から mm を紙座標へ直せないため、場所の枠を出せない")
    elif quantity:
        reasons.append("線の端・外周の記録がないため、場所の枠を出せない")
    handling = []
    if shaped and shaped["beam_ends"]:
        grid = None
        names, crossings = [], []
        for end in ("始端", "終端"):
            support = data.get(shaped["ends"].get(end))
            if support:
                names.append(f'{support["symbol"]}（{support["calc_kind"] or support["kind"]}）')
                crossings.append(support["crossing"])
        along = "Y" if abs(shaped["heading"] or 0) == 90 else "X"
        other = "X" if along == "Y" else "Y"
        if len(crossings) == 2 and all(isinstance(c, dict) and c.get(along) and c.get(other) for c in crossings) \
                and crossings[0][other] == crossings[1][other]:
            grid = {"通り": crossings[0][other], "から": crossings[0][along], "まで": crossings[1][along]}
        else:
            reasons.append("両端の支えが通り芯の交点に結べていないため、通り芯の区間を出せない")
        row["場所"] = {"頁": row["場所"]["頁"], "bbox_紙pt": box, "通り芯の区間": grid}
        if names:
            handling.append({"項目": "梁の長さ", "採った扱い": f"両端の支え（{'・'.join(names)}）の面から面まで（内法）", "既定": True})
        handling.append({"項目": "型枠の面", "採った扱い": "両側面（仮の計算。底面と小口は入れていない）", "既定": False})
        if shaped["end_face"] and (face := _end_face(shaped)):
            handling.append(face)
    elif shaped:
        row["場所"] = {**row["場所"], "bbox_紙pt": box}
        handling.append({"項目": "型枠の面", "採った扱い": "側面（外周の長さ × 厚さ・高さ。仮の計算。底面は入れていない）", "既定": False})
    handling += [{"項目": "未確認", "採った扱い": u, "既定": False} for u in quantity["unconfirmed"]]
    row["拾い方"] = [*row["拾い方"], *(h for h in handling if h not in row["拾い方"])]


class Members:
    def __init__(self):
        self.data = {}
        self.marks = {}
        self.spans = set()
        self.supports = set()
        self.shapes = {}
        self.parents = {}
        self.heights = defaultdict(list)
        self.quantities = {}
        self.ai_counts = defaultdict(Counter)
        self.ai_checks = defaultdict(dict)
        self.member_issues = Counter()
        self.pending_fields = {}
        self.waiting_supports = {}
        self.coverage = reading_diagnosis.Coverage(_place)

    def add_receipt(self, stage, receipt):
        status = reading_diagnosis.classify(receipt)
        self.ai_counts[stage][status] += 1
        if status not in reading_diagnosis.GUIDANCE or (receipt.get("指示文") or {}).get("型") == "Q12":
            return
        for link in receipt.get("採用した段の記録") or ():
            if link.get("番号") and link.get("状態") != "確定" and not link.get("支えの候補外"):
                self.ai_checks[link["番号"]][status] = None

    def add(self, stage, field, raw):
        if raw.get("差し替え先") or (raw.get("仮置き") or {}).get("行き先") in ("参考として残した", "関係しない"):
            return
        if raw.get("対象") in SKIP_TARGETS or not isinstance(raw.get("値"), dict):
            return
        if stage == "S4" and field != "符号" and raw.get("対象") != "梁のスパン":
            return
        if stage in ("S6", "S7"):
            for key in ("厚さ", "積算の種類"):
                inquiry = raw["値"].get(key + "の問い")
                if isinstance(inquiry, str) and inquiry:
                    self.pending_fields[inquiry] = key + "の回答待ち"
        r = _record(raw)
        number = r["id"]
        self.data[number] = r
        if stage == "S5" and raw.get("対象") == "交点の支え":
            self.supports.add(number)
            if field == "records":
                return
        if stage == "S4" and field != "符号":
            self.spans.add(number)
        elif stage == "S4":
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
            r["issue_stages"] = reading_diagnosis.issue_stages(raw, self.pending_fields)
            self.member_issues.update(r["issue_stages"].keys())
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

    def _crossings_by_mark(self):
        # S5 が輪郭内の札を取ったのと同じ紙面上の範囲で、同じ符号の一枚に限って結ぶ。
        marks = defaultdict(list)
        for number in self.marks:
            mark = self.data[number]
            loc = mark["loc"]
            if loc["頁"] and loc["bbox_紙pt"] and mark["symbol"] and mark["scope"][1]:
                marks[loc["頁"], mark["scope"], mark["symbol"]].append(mark)
        crossings = defaultdict(set)
        for number in self.supports.intersection(self.data):
            support = self.data[number]
            grid = support["grid"] or {}
            if support["target"] != "交点の支え" or "交点" not in grid:
                continue
            loc = support["loc"]
            if not loc["bbox_紙pt"] or not loc["頁"]:
                continue
            left, top, right, bottom = loc["bbox_紙pt"]
            labels = _refs(support["tag"])
            if len(labels) != 1:
                continue
            matches = []
            for mark in marks[loc["頁"], support["scope"], labels[0]]:
                # 同じ図でも、柱札の階識別子は柱の階、未分類の輪郭は床の階になる。
                if (not any(mark["scope"][2:]) and mark["floor"] and support["floor"]
                        and mark["floor"] != support["floor"]):
                    continue
                x, y, u, v = mark["loc"]["bbox_紙pt"]
                if left <= (x + u) / 2 <= right and top <= (y + v) / 2 <= bottom:
                    matches.append(mark["id"])
            if len(matches) == 1:
                crossings[matches[0]].add(tuple(grid["交点"]))
        return {n: {"交点": list(next(iter(points)))} for n, points in crossings.items() if len(points) == 1}

    def project(self):
        rows, linked, asking = [], defaultdict(set), defaultdict(set)
        discarded, origin_counts = Counter(), Counter()
        areas = {"仮": Decimal(0), "確定": Decimal(0)}
        crossings = self._crossings_by_mark()
        spans = {n: self.data[n] for n in self.spans if n in self.data and self.data[n]["beam_line"]}
        spans_by_mark = defaultdict(set)
        for n, span in spans.items():
            for tag in span["span_tags"]:
                spans_by_mark[tag].add(n)
        # 同一符号の別の札を消さない。対応するスパンの番号と、交点に一意に入った札だけを見る。
        represented = set(crossings)
        for n, field in self.shapes.items():
            if field == "梁":
                beam = self.data[n]
                for ref in _refs(beam["origin"]) + beam["refs"][:1]:
                    if ref in spans:
                        represented.update(spans[ref]["span_tags"])
        covered = set()
        fit = _paper_fit(self.data.values())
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
            grid = first("grid") or next((crossings[n] for n in sources if n in crossings), None)
            if category in ("基礎梁", "大梁", "小梁") or self.shapes.get(member) == "梁":
                # 5-4 の最初の依存は元の梁。後続の支え・数量の依存は別部材も含む。
                related = {n for r in history if self.shapes.get(r["id"]) == "梁"
                           for n in (_refs(r["origin"]) +
                                     (r["refs"][:1] if r["target"] == "梁端と支えの照合" else []))
                           if n in spans and spans[n]["symbol"] in (None, symbol)}
                if not related:
                    related = {n for mark in sources for n in spans_by_mark.get(mark, ())
                               if spans[n]["symbol"] in (None, symbol)}
                if len(related) == 1:
                    span = spans[next(iter(related))]
                    if span["loc"]["頁"] and span["loc"]["bbox_紙pt"]:
                        loc = span["loc"]
                    grid = span["grid"] or grid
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
            readings = []
            handling = []
            for r in [*reversed(history), *(self.data[n] for n in dict.fromkeys(extra) if n in self.data)]:
                linked[r["id"]].add(number)
                if state != "確定" and r["state"] != "確定":
                    for status in self.ai_checks.get(r["id"], ()):
                        reasons.append(f"読取時の記録（{status}）{reading_diagnosis.GUIDANCE[status]}")
                for qid in r["questions"]:
                    asking[qid].add(number)
                readings.extend(r["reads"].values())
                for treatment in r["handling"]:
                    if type(treatment["既定"]) is bool:
                        if treatment not in handling:
                            handling.append(treatment)
                    else:
                        reasons.append(f"{treatment['項目']}は「{treatment['採った扱い']}」。既定かどうかの記録がない")
            if quantity:
                # 形の表示区分は維持し、数量の記録で実際に採用した帳票上の種類だけを併記する。
                report_kind = quantity["kind"]
                if (state != "不明" and category in KINDS and report_kind != category and any(formula.values())):
                    from .s11_reports import KNOWN_TYPES

                    if report_kind in KNOWN_TYPES:
                        handling.append({"項目": "帳票の区分", "採った扱い": report_kind, "既定": False})
                if state != "確定":
                    reasons.extend(reading_diagnosis.MEMBER_GUIDANCE[k] for k in quantity["issue_stages"])
                for name, item in formula.items():
                    if item and name == "面積" and state in areas:
                        areas[state] += Decimal(str(item["値"]))
                    if item and not item["式"]:
                        reasons.append(f"{name}は{item['値']}{item['単位']}。数字を入れた式の記録がない")
                        formula[name] = None
            grouped_readings = _group_readings(readings, reasons, self.marks)
            row = {"番号": number, "区分": category, "符号": symbol, "階": first("floor"),
                   "場所": {**loc, "通り芯の区間": grid}, "読んだ値": grouped_readings,
                   "拾い方": handling, "数式": formula, "状態": state,
                   "決まらない理由": list(dict.fromkeys(reasons)), "先に答える問い": []}
            if quantity and state == "仮":
                _provisional(row, history, quantity, self.data, fit)
                row["決まらない理由"] = list(dict.fromkeys(row["決まらない理由"]))
            waiting = self.waiting_supports.get(member)
            if waiting and member in self.marks:
                linked[waiting["id"]].add(number)
                for qid in waiting["questions"]:
                    asking[qid].add(number)
            row["読取診断"] = reading_diagnosis.diagnose(
                history, quantity, [self.data[n] for n in extra if n in self.data and self.data[n]["stage"] == "S7"],
                mark_only=member in self.marks and not quantity,
                represented=member in represented, waiting=bool(waiting))
            rows.append(row)
            origin_counts[(quantity or history[0])["stage"]] += 1
        return rows, linked, asking, discarded, origin_counts, {k: float(v) for k, v in areas.items()}


def _candidate_reason(raw, value):
    # 種類は線種・図の種類と区別する。適用先・札・断面候補が残る物は個別確認に残す。
    target = raw.get("対象")
    if target not in ("線の対の照合保留", "探索を保留した対", "線の対の行き先", "支えの輪郭の観測"):
        return None
    if any(value.get(k) not in (None, "", "不明", "未確認", [], {}) for k in (
            "符号", "種類", "部材の種類", "符号の札", "候補の札", "部材の番号", "断面の候補",
            "断面の記録", "先に確かめる問い")):
        return None
    if target == "支えの輪郭の観測":
        if not value.get("輪郭候補_mm") or "種類" not in value:
            return None
    else:
        pair = value.get("線の対")
        if not (isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
                and all(type(n) in (str, int) and n != "" for n in pair)):
            return None
        if target == "線の対の照合保留" and ("符号" not in value or value.get("候補の札") != []):
            return None
        if target == "線の対の行き先" and (value.get("行き先の候補") != {} or value.get("行き先") != "質問"):
            return None
    return raw.get("理由") or target


def _label(value, loc):
    """束ねの鍵にする（符号・棟・適用図・図・階）と種類。階が分からない記録は None（束ねない）。

    伏図の札・部材は 床の階／柱の階／階識別子、断面リストの行（s3_lists）は 階・適用図・部材の種類 を持つ。
    同じリスト頁でも階や適用図が違えば別の行（別の断面）なので、どちらも鍵に入れる。
    """
    symbol = value.get("符号")
    if not isinstance(symbol, str) or symbol in ("", "不明"):
        return None
    floor = next((value[k] for k in ("床の階", "柱の階", "階識別子", "階")
                  if value.get(k) not in (None, "", "不明", [], {})), None)
    sheet = value.get("図") or _page(loc.get("頁番号")) or _page(value.get("頁番号")) or _page(loc.get("頁"))
    if floor is None or not sheet:
        return None
    kind = value.get("種類") or value.get("部材の種類")
    return _json([symbol, value.get("棟"), value.get("適用図"), sheet, floor]), kind


def _same_answer_key(item, labels, parents):
    """同じ答えで済むと図面の上で言える問いの鍵と理由。言えなければ (None, None)。

    手と入力の型が SAME_ANSWER にあり、対象の記録がすべて同じ符号・棟・図・階を指し、
    問いの文・受ける形（選ぶ問いは候補も）が同じ時だけ束ねる。
    """
    rule = SAME_ANSWER.get((item.get("手"), item.get("入力の型")))
    if not rule or item.get("答え") is not None:
        return None, None
    # 符号の欄だけで記録を指さない問いは、階が分からないので束ねない（安全側）。
    known = [t for t in item["対象"] if t in parents]
    if not known or not all(labels.get(t) for t in known):
        return None, None
    scopes = {labels[t][0] for t in known}
    kinds = {labels[t][1] for t in known} - {None, "", "不明", "未確認"}
    if len(scopes) != 1 or len(kinds) > 1:
        return None, None
    scope, = scopes
    shape = [item["段"], item["手"], item["入力の型"], item["問いの文"], item.get("受ける形"), scope, sorted(kinds)]
    if item["入力の型"] == "I3":
        shape.append(item["候補"])
    return _json(shape), f"{rule}（符号 {json.loads(scope)[0]}）"


class Dependencies:
    """添付資料と図面本体を持たず、採用された値の番号・依存・問いだけを引く。"""
    def __init__(self):
        self.parents = {}
        self.stages = {}
        self.pending = {}
        self.first_questions = {}
        self.review_targets = defaultdict(set)
        self.candidates = {}
        self.destinations = set()
        self.incomplete = set()
        self.labels = {}

    def add(self, raw):
        number = raw["番号"]
        value = raw.get("値")
        if isinstance(value, list):
            for finding in value:
                if (isinstance(finding, dict) and isinstance(finding.get("行"), str)
                        and isinstance(finding.get("問いの番号"), str)):
                    self.review_targets[finding["問いの番号"]].add(finding["行"])
        value = value if isinstance(value, dict) else {}
        self.parents[number] = tuple(_refs(raw.get("頼った値")))
        self.stages[number] = raw.get("段")
        qids = _refs(raw.get("項目の問いの番号") or raw.get("問いの番号"))
        self.pending[number] = tuple(qids)
        self.first_questions[number] = tuple(_refs(value.get("先に確かめる問い")))
        self.candidates.pop(number, None)
        self.destinations.discard(number)
        if raw.get("対象") == "線の対の行き先":
            self.destinations.add(number)
        self.incomplete.discard(number)
        loc = raw.get("根拠の位置")
        self.labels[number] = _label(value, loc if isinstance(loc, dict) else {})
        if reason := _candidate_reason(raw, value):
            self.candidates[number] = reason
        elif ("頼った値" not in raw or raw.get("対象") in ("線の対の行き先", "探索を保留した対")
              and not value.get("線の対")):
            self.incomplete.add(number)

    def classify_questions(self, questions):
        aliases = dict(self._aliases(questions.db))
        closed = {i for i, in questions.db.execute("SELECT id FROM closed")}
        # 所有者と証拠は別。別段の部材を問いの対象としても、その部材の読み自体は上書きしない。
        open_stages = {}
        owners = defaultdict(set)
        reverse = defaultdict(set)
        for number, stage, body in questions.db.execute("SELECT id,stage,body FROM question"):
            item = json.loads(body)
            if number in closed or item["状態"] not in OPEN:
                continue
            open_stages[number] = stage
            for ref in item["対象"]:
                if self.stages.get(ref) == STAGES[stage]:
                    owners[ref].add(number)
                    reverse[number].add(ref)
        # 明示的な共通回答を閉じたらその子も閉じる。名寄せの先頭だけを閉じた場合は個別に扱う。
        closed_groups = {i for i, in questions.db.execute("SELECT id FROM question WHERE weight=0")
                         if i not in open_stages}
        replaced = {i for i, in questions.db.execute("SELECT id FROM alias WHERE same_scope=0")}
        for child, root in aliases.items():
            if root in closed_groups or child in replaced and root not in open_stages:
                open_stages.pop(child, None)
                closed.add(child)
        for ref, numbers in self.pending.items():
            for qid in numbers:
                if qid in open_stages:
                    reverse[qid].add(ref)

        @lru_cache(maxsize=4096)
        def ancestors(roots):
            pending = list(roots)
            seen, blockers = set(), set()
            missing = False
            while pending:
                ref = pending.pop()
                if ref in seen:
                    continue
                seen.add(ref)
                if ref not in self.parents:
                    missing = True
                    continue
                missing |= ref in self.incomplete
                blockers.update(owners.get(ref, ()))
                blockers.update(self.pending[ref])
                blockers.update(self.first_questions[ref])
                pending.extend(self.parents[ref])
            return blockers, missing

        def classify(item, family):
            number = item["番号"]
            stage = STAGES.index(item["段"])
            targets = {t for t in item["対象"] if t in self.parents}
            review = self.review_targets.get(number, ())
            targets.update(ref for ref in review if ref in self.parents)
            # 履歴に同じ問いが残る後段の行から、前段の問いへ依存を逆流させない。
            targets.update(t for t in reverse.get(number, ()) if self.stages.get(t) == item["段"])
            missing = not targets or any(t not in self.parents for t in (*review, *item["更新先"]))
            # 行き先の照合結果だけでは、参照元に部材や札が付いていないとは言えない。
            pair_sources = {ref for t in targets if t in self.destinations for ref in self.parents[t]}
            missing |= any(not self.parents[t] for t in targets if t in self.destinations)
            if not missing and all(t in self.candidates for t in targets | pair_sources):
                return "candidate", "／".join(sorted({self.candidates[t] for t in targets}))
            parents = set()
            possible = set()
            for ref in targets:
                parents.update(self.parents[ref])
                possible.update(qid for qid in self.pending[ref] if open_stages.get(
                    qid, open_stages.get(aliases.get(qid), stage)) < stage)
                possible.update(self.first_questions[ref])
                # 自分と同じ対象を指す同段の問いは、互いの前提ではない。
                possible.update(i for i in owners.get(ref, ()) if open_stages.get(i, stage) < stage)
                missing |= ref in self.incomplete
            parents.difference_update(targets)
            above, broken = ancestors(tuple(sorted(parents)))
            possible.update(above)
            blockers = set()
            for qid in possible - family:
                parent = aliases.get(qid, qid)
                if parent not in open_stages:
                    parent = qid
                if parent in family or qid in closed:
                    continue
                prior = open_stages.get(qid, open_stages.get(parent))
                if prior is None or prior > stage:
                    continue
                if prior == stage:
                    # 循環する参照から双方を待ちにしない。
                    backrefs = reverse.get(qid, ())
                    if any(number in ancestors(self.parents[r])[0] for r in backrefs):
                        continue
                blockers.add(parent)
            if blockers:
                return "waiting", blockers
            return ("unknown" if missing or broken else "ready"), None

        return classify

    @staticmethod
    def _aliases(db):
        links = dict(db.execute("SELECT id,parent FROM alias"))
        for child, parent in links.items():
            seen = {child}
            while parent in links and parent not in seen:
                seen.add(parent)
                parent = links[parent]
            yield child, parent


class Questions:
    """段ごとに複製された問いと元番号を一時ファイル上で照合する。"""
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE question(id TEXT PRIMARY KEY, stage INTEGER, body TEXT, weight INTEGER);
            CREATE TABLE alias(id TEXT PRIMARY KEY, parent TEXT, same_scope INTEGER);
            CREATE TABLE bundle_item(parent TEXT, item TEXT, PRIMARY KEY(parent,item)) WITHOUT ROWID;
            CREATE TABLE closed(id TEXT PRIMARY KEY);
            CREATE TABLE answer(id TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE follow(parent TEXT, child TEXT, PRIMARY KEY(parent,child)) WITHOUT ROWID;
        """)

    def add(self, stage, q):
        number = q["番号"]
        children = q.get("項目") or q.get("問いの項目") or []
        # 第10段が同じ答えを適用できると判定した束。ほかの段の個別入力欄は別々の問い。
        shared = stage == "S10" and q.get("質問の記録") and number.startswith("Q-S10-group-")
        if children and not shared:
            for child in children:
                self.db.execute("INSERT OR IGNORE INTO bundle_item VALUES(?,?)", (number, child["番号"]))
                self.add(stage, child)
            return
        origin = q.get("段") if q.get("段") in STAGES else stage
        targets = set(_refs(q.get("対象の記録")) + _refs(q.get("差し替える記録")) + _refs(q.get("対象")))
        updates = set(_refs(q.get("対象の記録")) + _refs(q.get("差し替える記録")))
        targets.update(_refs(q.get("反映先")))
        ids = []
        for child in children:
            self.add(stage, child)
            ids.append(child["番号"])
            targets.update(_refs(child.get("対象の記録")) + _refs(child.get("対象")))
        # 共通回答の子は別々に数える。管理へ移した同じ問いの旧番号は数えない。
        if stage == "S10" and q.get("元の回答の問い"):
            originals = _refs(q.get("元の問いの番号")) + _refs(q["元の回答の問い"])
            original = q.get("元の問い") or {}
            targets.update(_refs(original.get("対象の記録")) + _refs(original.get("対象")))
            self.db.executemany("INSERT OR REPLACE INTO alias VALUES(?,?,0)",
                                ((i, number) for i in originals if i != number))
        groups = q.get("まとめる範囲")
        if groups and not children and q.get("状態") in OPEN and q.get("答え") is None:
            key = _json([origin, groups, *[q.get(k) for k in (
                "手", "入力の型", "問い", "理由", "候補", "単位", "受ける形", "決まり", "宛て", "状態")]])
            self.db.execute("CREATE TABLE IF NOT EXISTS scope(key TEXT PRIMARY KEY, id TEXT)")
            self.db.execute("INSERT OR IGNORE INTO scope VALUES(?,?)", (key, number))
            parent, = self.db.execute("SELECT id FROM scope WHERE key=?", (key,)).fetchone()
            if parent != number:
                self.db.execute("INSERT OR REPLACE INTO alias VALUES(?,?,1)", (number, parent))
        # 第10段が「答えに頼る後ろの問い」と並べた子。親を先に見せ、子は後に回す。
        self.db.executemany("INSERT OR IGNORE INTO follow VALUES(?,?)",
                            ((number, child) for child in _refs(q.get("後ろの問いの候補")) if child != number))
        body = {"番号": number, "段": origin, "問いの文": q.get("問い") or "",
                "理由": q.get("理由") or "", "入力の型": q.get("入力の型") or q.get("打ち込む型"),
                "候補": q.get("候補") or [], "見せる図": _crop(q), "状態": q.get("状態"),
                "答え": q.get("答え"), "対象": sorted(targets), "更新先": sorted(updates),
                "手": q.get("手"), "符号": _refs(q.get("符号"))}
        if q.get("受ける形"):
            body["受ける形"] = q["受ける形"]
        if isinstance(q.get("宛て"), str) and q["宛て"]:
            # 管理者宛ての問い（門の判断など）は、画面の保存で利用者が閉じないよう宛てを残す。
            body["宛て"] = q["宛て"]
        if isinstance(q.get("対象"), str):
            body["対象の名"] = q["対象"]
        # 画面の欄を段の受け取りと同じ確かめにするための材料。第8段の線の対は照合済みの部材の候補、
        # 第11段の手拾いは記録にある図番と、通り・切り出しが有るか（有る／無い／不正）と証明の不足。
        if isinstance(q.get("部材の候補"), list) and all(isinstance(n, str) for n in q["部材の候補"]):
            body["部材の候補"] = q["部材の候補"]
        if isinstance(q.get("手拾いの場所"), dict):
            body["手拾いの場所"] = q["手拾いの場所"]
        # 第9段の小口の辺・読み直しの採れる候補、第2段の階ごとの高さの欄も、受け取りと同じ確かめの材料として載せる。
        for key, kind in (("選べる辺", list), ("採れる候補", list), ("ほかの階の高さ_mm", dict), ("指す材料", dict)):
            if isinstance(q.get(key), kind):
                body[key] = q[key]
        # 後段の複製で内容を更新しても、最初の記録順（rowid）は変えない。
        self.db.execute("""INSERT INTO question VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                           stage=excluded.stage, body=excluded.body, weight=excluded.weight""",
                        (number, STAGES.index(origin), _json(body), int(not shared)))
        self.db.executemany("INSERT OR REPLACE INTO alias VALUES(?,?,1)",
                            ((i, number) for i in ids if i != number))

    def resolved(self, graph, linked, asking, rows, counts):
        classify = graph.classify_questions(self)
        closed = {i for i, in self.db.execute("SELECT id FROM closed")}
        by_number = {r["番号"]: r for r in rows}
        self.db.execute("CREATE INDEX alias_parent ON alias(parent)")

        def affected(item):
            found = set(asking.get(item["番号"], ()))
            for ref in item["対象"]:
                found.update(linked.get(ref, ()))
            return found

        # 行に直結する問いが待ちのときは、一覧に出る先祖まで番号をたどって案内する。
        self.db.execute("CREATE TEMP TABLE visible(id TEXT PRIMARY KEY, body TEXT, required INTEGER DEFAULT 0)")
        ready_ids, waits = {}, {}
        self.shown = {}
        row_questions = defaultdict(set)

        self.db.execute("ALTER TABLE visible ADD COLUMN items INTEGER DEFAULT 1")
        self.db.execute("ALTER TABLE visible ADD COLUMN bundle TEXT")
        self.db.execute("ALTER TABLE visible ADD COLUMN rule TEXT")
        for column in ("area REAL DEFAULT 0", "blocked INTEGER DEFAULT 0", "later INTEGER DEFAULT 0"):
            self.db.execute(f"ALTER TABLE visible ADD COLUMN {column}")
        ids_of = defaultdict(list)
        split_roots = {}

        def keep(item, row_ids, ids, items=1):
            number = item["番号"]
            for ident in ids:
                ready_ids[ident] = number
                ids_of[number].append(ident)
            for rid in row_ids:
                row_questions[rid].add(number)
            display = {k: v for k, v in item.items() if k not in HIDDEN}
            answer = self.db.execute("SELECT value FROM answer WHERE id=?", (number,)).fetchone()
            if answer:
                display["答え"] = json.loads(answer[0])
            key, rule = _same_answer_key({**item, "答え": display["答え"]}, graph.labels, graph.parents)
            self.db.execute("INSERT INTO visible(id,body,items,bundle,rule) VALUES(?,?,?,?,?)",
                            (number, _json(display), items, key, rule))

        query = """SELECT q.id, body, weight FROM question q LEFT JOIN alias a ON a.id=q.id
                   WHERE a.id IS NULL ORDER BY stage, q.id"""
        for number, body, is_item in self.db.execute(query):
            root = json.loads(body)
            root_open = number not in closed and root["状態"] in OPEN
            if not root_open and not is_item:
                continue
            family = {number}
            units = [root] if is_item and root_open else []
            whole_group = root_open
            rows_for_group = affected(root)
            children = self.db.execute(
                """WITH RECURSIVE children(id,individual) AS
                   (SELECT id,same_scope FROM alias WHERE parent=?
                    UNION SELECT a.id,a.same_scope FROM alias a JOIN children c ON a.parent=c.id)
                   SELECT c.id, c.individual, q.body, q.weight FROM children c
                   LEFT JOIN question q ON q.id=c.id ORDER BY c.id""", (number,))
            for child, individual, raw, child_is_item in children:
                family.add(child)
                rows_for_group.update(asking.get(child, ()))
                if raw:
                    item = json.loads(raw)
                    rows_for_group.update(affected(item))
                    if individual and child_is_item:
                        if child not in closed and item["状態"] in OPEN:
                            units.append(item)
                        else:
                            whole_group = False
            if not units:
                continue
            counts["open"] += 1
            visible = []
            for item in units:
                stage = item["段"]
                kind, detail = classify(item, family)
                counts["before"] += 1
                if kind == "candidate":
                    counts["reasons"][detail] += 1
                elif kind == "waiting":
                    counts["waiting"][stage] += 1
                    counts["blockers"].update(detail)
                    waits[item["番号"]] = detail
                    for rid in affected(item):
                        row_questions[rid].add(item["番号"])
                else:
                    visible.append(item)
                    counts["ready"][stage] += 1
                    counts["texts"][stage, item["問いの文"]] += 1
                    counts["forms"][stage, item["入力の型"] or "不明", item["状態"]] += 1
                    if kind == "unknown":
                        counts["unknown"][stage] += 1
            if whole_group and len(visible) == len(units):
                keep(root, rows_for_group, family, len(units))
            else:
                for item in visible:
                    if len(units) > 1:
                        # 同じ親でも、上流待ちなどのため共通回答にできない。非表示の子も含む数を残す。
                        split_roots[item["番号"]] = (number, len(units))
                    keep(item, affected(item), (item["番号"],))
                if not is_item and not visible:
                    waits[number] = set().union(*(waits.get(item["番号"], ()) for item in units))

        hidden = self._bundle(ready_ids, ids_of, row_questions, counts)
        hidden.update(self._defer(ready_ids, ids_of, waits, counts))

        # 問い本体も置換先も記録されていない番号は、行からたどれるリンクにできない。
        for qid, row_ids in asking.items():
            if qid in ready_ids or qid in closed:
                continue
            # 個別に答える束の番号は回答先ではない。札や問いの対象から子に結べた行だけを案内する。
            items = {i for i, in self.db.execute("""
                WITH RECURSIVE children(id) AS (
                    SELECT item FROM bundle_item WHERE parent=?
                    UNION SELECT item FROM bundle_item JOIN children ON parent=id
                ) SELECT id FROM children""", (qid,))}
            if items:
                identified = {rid for i in items for rid in asking.get(i, ())}
                item_links = items | {ready_ids[i] for i in items if i in ready_ids}
                for rid in row_ids - identified:
                    if not item_links.intersection(row_questions[rid]):
                        by_number[rid]["決まらない理由"].append(f"問い {qid} のうち、この行に対応する項目を特定できない")
                continue
            known = self.db.execute("""SELECT 1 FROM question WHERE id=? UNION ALL
                                       SELECT 1 FROM alias WHERE id=? UNION ALL
                                       SELECT 1 FROM answer WHERE id=? LIMIT 1""", (qid, qid, qid)).fetchone()
            if not known:
                for rid in row_ids:
                    by_number[rid]["決まらない理由"].append(f"先に答える問い {qid} の記録が見つからない")

        def available_questions(initial):
            pending = list(initial)
            seen, available = set(), set()
            while pending:
                ident = pending.pop()
                if ident in seen:
                    continue
                seen.add(ident)
                if ident in ready_ids:
                    available.add(ready_ids[ident])
                else:
                    pending.extend(waits.get(ident, ()))
            return sorted(available)

        affected_rows = defaultdict(list)
        for rid, initial in row_questions.items():
            available = available_questions(initial)
            by_number[rid]["先に答える問い"] = available
            for ident in available:
                affected_rows[ident].append(rid)
        self.db.executemany("UPDATE visible SET required=1 WHERE id=?", ((i,) for i in affected_rows))
        # 数量に効く順: 確定を止めている行がある問い → その行の仮の面積 → 止めている行の数 → 後に回した問いの数。
        states = {r["番号"]: r["状態"] for r in rows}
        area_of = {r["番号"]: (r["数式"].get("面積") or {}).get("値") or 0 for r in rows if r["状態"] == "仮"}
        later = Counter()
        for blockers in waits.values():
            later.update({ready_ids[b] for b in blockers if b in ready_ids})
        self.db.executemany("UPDATE visible SET area=?, blocked=?, later=? WHERE id=?", (
            (round(sum(area_of.get(r, 0) for r in row_ids), 2),
             sum(states.get(r) != "確定" for r in row_ids), later[number], number)
            for number, row_ids in affected_rows.items()))
        self.db.executemany("UPDATE visible SET later=? WHERE id=?",
                            ((n, number) for number, n in later.items() if number not in affected_rows))
        members = defaultdict(list)
        for number, rep in self.db.execute("SELECT id, target FROM hidden WHERE kind='束' ORDER BY rowid"):
            members[rep].append(number)
        display_order = """SELECT v.id,v.body,v.required,v.items,v.rule,v.area,v.blocked,v.later
                           FROM visible v JOIN question q ON q.id=v.id
                           ORDER BY v.required DESC,v.area DESC,v.blocked DESC,v.later DESC,q.stage,q.rowid"""
        for number, raw, required, items, rule, area, blocked, after in self.db.execute(display_order):
            item = json.loads(raw)
            key = item["段"], item["問いの文"]
            if required or counts["listed"][key] < MAX_PER_QUESTION_TEXT:
                counts["listed"][key] += 1
                counts["shown"] += 1
                represented = items + sum(hidden.get(n, 0) for n in members.get(number, ()))
                counts["shown_items"] += represented
                counts["first"] += bool(required)
                extra = {"答えると決まる行": sorted(affected_rows.get(number, ())),
                         "数量に効く": {"確定を止めている行": blocked, "仮の面積_㎡": area,
                                      "後に回した問い": after, "先に答える": bool(required)}}
                if represented > 1:
                    # 共通回答の元の問いは一覧に出ない。回答を保存した時にも個別の件数を引けるようにする。
                    extra["受け持つ問いの件数"] = represented
                split = Counter(split_roots[n] for n in (number, *members.get(number, ())) if n in split_roots)
                if split:
                    extra["分けた問いの内訳"] = [
                        {"親": parent, "全体": total, "この回答で受け持つ数": count}
                        for (parent, total), count in split.items()]
                if members.get(number):
                    # 代表への答えは、束の全部の問いの番号へ配る（spread_bundled_answers）。
                    extra.update(束ねた問い=members[number], 束ねた理由=rule)
                for ident in (number, *ids_of[number], *members.get(number, ())):
                    self.shown[ident] = number
                yield item | extra
            else:
                counts["capped"] += items + sum(hidden.get(n, 0) for n in members.get(number, ()))

        # 表示上限で本文を省いた問いも未回答。待ちの問いには一覧にある上流の回答先だけを結ぶ。
        for ident in ready_ids:
            self.shown.setdefault(ident, None)
        for ident in waits:
            self.shown[ident] = next((qid for qid in available_questions([ident]) if self.shown.get(qid)), None)

    def _bundle(self, ready_ids, ids_of, row_questions, counts):
        """同じ答えで済む問いを、最初に記録された一件に束ねる。外した問いは番号と理由を残す。"""
        self.db.execute("CREATE TEMP TABLE hidden(id TEXT PRIMARY KEY, kind TEXT, target TEXT, reason TEXT, items INTEGER)")
        groups = defaultdict(list)
        for number, key, rule, items in self.db.execute(
                """SELECT v.id, v.bundle, v.rule, v.items FROM visible v JOIN question q ON q.id=v.id
                   WHERE v.bundle IS NOT NULL ORDER BY q.stage, q.rowid"""):
            groups[key].append((number, rule, items))
        hidden = {}
        for entries in groups.values():
            if len(entries) < 2:
                continue
            (rep, rule, _), others = entries[0], entries[1:]
            counts["bundles"] += 1
            for number, _, items in others:
                for ident in ids_of.pop(number, ()):
                    ready_ids[ident] = rep
                    ids_of[rep].append(ident)
                hidden[number] = items
                counts["bundled"][rule.split("（")[0]] += items
                self.db.execute("INSERT INTO hidden VALUES(?,?,?,?,?)", (number, "束", rep, rule, items))
                self.db.execute("DELETE FROM visible WHERE id=?", (number,))
        # 行から外した問いへの案内は、代表の問いへ付け替える。
        if hidden:
            for questions in row_questions.values():
                moved = questions & hidden.keys()
                if moved:
                    questions.difference_update(moved)
                    questions.update(ready_ids[n] for n in moved)
        return hidden

    def _defer(self, ready_ids, ids_of, waits, counts):
        """第10段が親の答えに頼ると記録した子の問いを、親が一覧にある間は後に回す。"""
        children = defaultdict(set)
        for parent, child in self.db.execute("SELECT parent, child FROM follow"):
            first, then = ready_ids.get(parent), ready_ids.get(child)
            if first and then and first != then:
                children[first].add(then)
        # 互いに相手の後ろにある組は、どちらも後に回さない。
        children = {first: {c for c in nodes if first not in children.get(c, ())}
                    for first, nodes in children.items()}
        parents = defaultdict(set)
        for first, nodes in children.items():
            for child in nodes:
                parents[child].add(first)
        # 一覧に残る親からたどり着ける子だけを後に回す（一周する組を全部隠さない）。
        pending = [n for n in children if n not in parents]
        reached = set()
        while pending:
            for child in children.get(pending.pop(), ()):
                if child not in reached:
                    reached.add(child)
                    pending.append(child)
        hidden = {}
        reason = "前の問いの答えで、この問いが確かめる値が変わる（第10段の後ろの問い）"
        for child in sorted(reached):
            # 束の代表を後に回す時は、束に入れた問いも一緒に後に回したと数える。
            items, = self.db.execute("""SELECT v.items + COALESCE((SELECT SUM(h.items) FROM hidden h
                                        WHERE h.kind='束' AND h.target=v.id), 0)
                                        FROM visible v WHERE v.id=?""", (child,)).fetchone()
            for ident in ids_of.pop(child, ()):
                ready_ids.pop(ident, None)
                waits[ident] = {child}
            waits[child] = parents[child]
            hidden[child] = items
            counts["deferred"][reason] += items
            self.db.execute("INSERT INTO hidden VALUES(?,?,?,?,?)",
                            (child, "後回し", "／".join(sorted(parents[child])), reason, items))
            self.db.execute("DELETE FROM visible WHERE id=?", (child,))
        return hidden


def _load(source, members, questions, graph):
    missing = [s for s in STAGES if not (source / f"{s}.json").is_file()]
    if missing:
        raise ValueError("段の記録本体が不足しています（" + "、".join(missing) + "）。測定表から行と問いを復元できません")
    progress, fingerprints = [], set()
    parts = {"S1": {"pages"}, "S3": {"records"}, "S4": {"符号", "スパン", "形の観測用スパン"}, "S5": MEMBERS, "S6": MEMBERS,
             "S7": HEIGHTS, "S10": {"値の記録", "除いた記録"}, "S11": {"数量"}}
    for stage in STAGES:
        path = source / f"{stage}.json"
        metric = fingerprint = None
        scalars = {"通しの測定", "原本の指紋"}
        if stage in ("S0", "S1", "S8", "S9"):
            scalars.add("gate")
        for key, value in stage_fields(path, {"questions", "答えで閉じた問い", "records", "質問の記録"} | parts.get(stage, set()),
                                       scalars,
                                       {"人の答え"} if stage in ("S10", "S11") else set()):
            if key == "質問の記録":
                members.add_receipt(stage, value)
            elif key == "gate":
                members.coverage.gate(stage, value)
            elif key == "pages":
                members.coverage.page(value)
            elif key == "通しの測定":
                metric = value
            elif key == "原本の指紋":
                fingerprint = value
            elif key == "値の記録":
                members.adopt(value)
                members.coverage.record(value.get("段"), value)
                graph.add(value)
            elif key == "除いた記録":
                if isinstance(value, str):
                    graph.parents.pop(value, None)
                    graph.pending.pop(value, None)
                    graph.stages.pop(value, None)
                    members.coverage.ignored.add(value)
                    members.shapes.pop(value, None)
                    members.marks.pop(value, None)
                    members.data.pop(value, None)
            elif key == "人の答え":
                number, accepted = value
                questions.db.execute("INSERT OR REPLACE INTO answer VALUES(?,?)", (number, _json(accepted)))
            elif key == "questions":
                questions.add(stage, value)
                if (stage == "S1" and value.get("種類") == "頁の役目"
                        and type(value.get("頁")) is int and value["頁"] > 0):
                    members.coverage.role_questions[value["頁"]].append(value["番号"])
            elif key == "答えで閉じた問い":
                questions.db.execute("INSERT OR IGNORE INTO closed VALUES(?)", (value,))
            else:
                graph.add(value)
                if key == "records":
                    members.coverage.record(stage, value)
                if stage == "S5" and value.get("対象") == "支え符号の交点待ち" and not reading_diagnosis.excluded(value):
                    for ref in _refs(value.get("頼った値")):
                        if ref in members.marks:
                            members.waiting_supports[ref] = _record(value)
                if (key in parts.get(stage, ()) or key == "records" and
                        ((stage, value.get("対象")) in (("S4", "梁のスパン"), ("S5", "交点の支え")))):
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


def spread_bundled_answers(summary, answers):
    """束の代表に入った答えを、束ねた全部の問いの番号へ配る。答えの辞書をその場で足す。

    束ねた問いに別の答えが既にある時は、その答えを保ち、食い違いとして返す（黙って上書きしない）。
    返り値は（配った番号の一覧, 食い違いの一覧）。
    """
    spread, conflicts = [], []
    for question in summary.get("問い") or []:
        number = question.get("番号") if isinstance(question, dict) else None
        if number not in answers:
            continue
        for member in question.get("束ねた問い") or []:
            if member not in answers:
                answers[member] = json.loads(_json(answers[number]))
                spread.append({"番号": member, "代表の問い": number})
            elif answers[member] != answers[number]:
                conflicts.append({"番号": member, "理由": f"束の代表 {number} と違う答えが既にあるため、配らずに残した"})
    return spread, conflicts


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
            graph = Dependencies()
            fingerprint, progress = _load(source, members, questions, graph)
            rows, linked, asking, discards, by_stage, areas = members.project()
            question_counts = Counter()
            stats = {k: Counter() for k in ("ready", "waiting", "unknown", "reasons", "blockers", "texts", "listed",
                                            "forms")}
            stats.update({k: Counter() for k in ("bundled", "deferred")})
            stats.update(open=0, before=0, bundles=0, shown=0, shown_items=0, first=0, capped=0)
            total = 0
            # 行が指す問いは上限を超えてもすべて出力し、そのほかは文ごとの件数で残す。
            body = folder / "questions.jsonl"
            with body.open("wb") as spool:
                for q in questions.resolved(graph, linked, asking, rows, stats):
                    if total:
                        spool.write(b",")
                    spool.write(_json(q).encode())
                    question_counts[q["段"]] += 1
                    total += 1
        unlisted = members.coverage.project(rows, linked, graph, questions.shown)
        counts = {"AI判定の内訳": dict(members.ai_counts),
                  "行のない読取診断": unlisted,
                  "読取診断の件数": dict(Counter(d["項目"] for r in rows for d in r["読取診断"])),
                  "読取診断のある行": sum(bool(r["読取診断"]) for r in rows),
                  "部材ごとの未確認項目の件数": dict(members.member_issues),
                  "区分ごとの行": dict(Counter(r["区分"] for r in rows)),
                  "状態ごとの行": {state: 0 for state in STATES} | dict(Counter(r["状態"] for r in rows)),
                  "面積": areas, "開いている問い": stats["open"],
                  "束ねる前の開いている問い": stats["before"],
                  "今答えられる問い": stats["ready"].total(), "上流の答え待ち": stats["waiting"].total(),
                  "人に聞く物ではない候補": stats["reasons"].total(),
                  "判定できなかった問い": stats["unknown"].total(),
                  "今答えられる段ごとの件数": dict(stats["ready"]),
                  "問いの文ごとの件数": [
                      {"段": stage, "問いの文": wording, "件数": count, "一覧に入れた件数": stats["listed"][stage, wording]}
                      for (stage, wording), count in stats["texts"].most_common()],
                  "答え待ちの段ごとの件数": dict(stats["waiting"]),
                  "待っている上流の問いの番号ごとの上位": dict(sorted(
                      stats["blockers"].items(), key=lambda pair: (-pair[1], pair[0]))[:10]),
                  "候補の理由ごとの件数": dict(sorted(stats["reasons"].items())),
                  "判定できなかった段ごとの件数": dict(stats["unknown"]),
                  "今答えられる問いの段・型・状態ごとの件数": [
                      {"段": stage, "入力の型": form, "状態": state, "件数": count}
                      for (stage, form, state), count in sorted(stats["forms"].items(), key=lambda p: (-p[1], p[0]))],
                  "人に見せる問い": stats["shown"],
                  "先に答える問いの件数": stats["first"],
                  # 一覧から外した問いも未回答のまま数える。今答えられる問い＝一覧が受け持つ＋後回し＋同じ文の上限。
                  "絞り方": {
                      "今答えられる問い": stats["ready"].total(),
                      "一覧の問いが受け持つ問い": stats["shown_items"],
                      "束": stats["bundles"],
                      "束に入れて一覧から外した問い": stats["bundled"].total(),
                      "束ねた理由ごとの件数": dict(sorted(stats["bundled"].items())),
                      "後に回した問い": stats["deferred"].total(),
                      "後に回した理由ごとの件数": dict(sorted(stats["deferred"].items())),
                      "同じ文の上限で一覧に入れなかった問い": stats["capped"],
                      "上流の答え待ちで一覧に入れなかった問い": stats["waiting"].total()},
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
                size = body.stat().st_size + 2
                if total > MAX_QUESTIONS or size > MAX_BYTES:
                    counts["多すぎる"] = {"問い": total, "判定時のバイト数": size,
                                      "段ごとの件数": {s: {"行": by_stage[s], "問い": question_counts[s]} for s in STAGES}}
                out.write(_json(counts).encode() + b"}")
                out.flush()
                os.replace(tmp, destination / NAME)
            finally:
                tmp.unlink(missing_ok=True)
        return {"数": counts, "束ねる前の開いている問い": stats["before"], "根拠が4つそろった行": sum(map(_complete, rows)),
                "バイト数": (destination / NAME).stat().st_size}
