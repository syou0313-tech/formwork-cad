"""通し道具の一段の間だけ、大きな段の保存結果を欄・行ごとに読む。"""

from collections import ChainMap
from collections.abc import ItemsView, Mapping, ValuesView
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import mmap
import re
import sys


_STAGE = re.compile(r"S(?:[0-9]|1[01])\.json")
_STRING = rb'"(?:[^"\\]++|\\.)*+"'
_TOKEN = re.compile(_STRING + rb"|[][{}]")
_SPACE = re.compile(rb"[ \t\r\n]*")
_ATOM = re.compile(rb"[^,}\]\s]+")
_ARRAY = ord("[")
_OBJECT = ord("{")
_QUOTE = ord('"')
_MIN_BYTES = 8 * 1024 * 1024
_MAX_SHARED_TEXT = 256
_REFERENCE_FIELDS = frozenset(("頼った値", "決まり", "対象の記録", "元の問いの番号"))


def _keys(pairs):
    # 同じ番号・状態・理由を多数の行が参照する。各行のリストや辞書は別々に保つ。
    row = {}
    for key, value in pairs:
        if isinstance(value, str) and len(value) <= _MAX_SHARED_TEXT:
            value = sys.intern(value)
        elif key in _REFERENCE_FIELDS and isinstance(value, list):
            for i, ref in enumerate(value):
                if isinstance(ref, str) and len(ref) <= _MAX_SHARED_TEXT:
                    value[i] = sys.intern(ref)
        row[sys.intern(key)] = value
    return row


def _space(data, start):
    return _SPACE.match(data, start).end()


def _end(data, start):
    """引用符内の括弧とエスケープを除き、JSON 値の終端を探す。"""
    first = data[start]
    if first == _QUOTE:
        match = _TOKEN.match(data, start)
        if match:
            return match.end()
    elif first not in (_ARRAY, _OBJECT):
        match = _ATOM.match(data, start)
        if match:
            return match.end()
    else:
        depth = 1
        for token in _TOKEN.finditer(data, start + 1):
            char = data[token.start()]
            if char == _QUOTE:
                continue
            if char in (_ARRAY, _OBJECT):
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    return token.end()
    raise ValueError("段の JSON の値が途中で切れています")


def _entries(data, start, stop, *, mapping):
    pos = _space(data, start + 1)
    closing = ord("}") if mapping else ord("]")
    if data[pos] == closing:
        if pos + 1 != stop:
            raise ValueError("段の JSON の末尾に別の値があります")
        return
    while pos < stop:
        key = None
        if mapping:
            if data[pos] != _QUOTE:
                raise ValueError("段の JSON の欄名が不正です")
            end = _end(data, pos)
            key = json.loads(data[pos:end])
            pos = _space(data, end)
            if data[pos] != ord(":"):
                raise ValueError("段の JSON の欄名の後に区切りがありません")
            pos = _space(data, pos + 1)
        end = _end(data, pos)
        yield key, pos, end
        pos = _space(data, end)
        if data[pos] == closing and pos + 1 == stop:
            return
        if data[pos] != ord(","):
            raise ValueError("段の JSON の値の区切りが不正です")
        pos = _space(data, pos + 1)
    raise ValueError("段の JSON が途中で切れています")


class _ReportRow(Mapping):
    """帳票が読む保存行。番号と分類だけを保持し、他の欄は元の位置から読む。"""

    __slots__ = ("_read", "_start", "_end", "_size", "_header")
    _fields = frozenset(("番号", "状態", "段", "手", "対象", "差し替え先", "仮置き"))

    def __init__(self, read, start, end, row):
        self._read, self._start, self._end = read, start, end
        self._size = len(row)
        self._header = {
            key: (Ellipsis if isinstance(value, (dict, list)) else value)
            for key, value in row.items() if key in self._fields
        }

    def __getitem__(self, key):
        if key in self._fields:
            value = self._header[key]
            if value is not Ellipsis:
                return value
        return self._read(self._start, self._end)[key]

    def __len__(self):
        return self._size

    def __iter__(self):
        return iter(self._read(self._start, self._end))


class _Field:
    def __init__(self, data, start, end):
        self.data, self.start, self.end = data, start, end

    def rows(self, *, receipts=False):
        for _, start, end in _entries(self.data, self.start, self.end, mapping=False):
            if receipts and self.data[start] == _OBJECT and end - start >= _MIN_BYTES:
                yield _Object(self.data, start, end)
            else:
                yield json.loads(self.data[start:end], object_pairs_hook=_keys)

    def report_rows(self):
        if hasattr(self, "_report_rows"):
            return self._report_rows

        data = self.data

        @lru_cache(maxsize=1)
        def read(start, end):
            return json.loads(data[start:end], object_pairs_hook=_keys)

        result = []
        for _, start, end in _entries(self.data, self.start, self.end, mapping=False):
            row = read(start, end)
            result.append(_ReportRow(read, start, end, row) if isinstance(row, dict) else row)
        self._report_rows = result
        return result

    def read(self, key):
        kind = self.data[self.start]
        if kind == _ARRAY:
            return list(self.rows(receipts=key == "質問の記録"))
        if kind == _OBJECT and key == "資料" and self.end - self.start >= _MIN_BYTES:
            return _Object(self.data, self.start, self.end)
        return json.loads(self.data[self.start:self.end])


class _Object(dict):
    """通常の dict と同じ欄を、最初の参照時に読み、その後の変更も保持する。"""

    def __init__(self, data, start, end):
        super().__init__((k, _Field(data, a, b)) for k, a, b in _entries(data, start, end, mapping=True))
        self.version = None

    def __getitem__(self, key):
        value = super().__getitem__(key)
        if isinstance(value, _Field):
            value = value.read(key)
            self[key] = value
        return value

    def get(self, key, default=None):
        return self[key] if key in self else default

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def pop(self, key, *default):
        if key in self:
            self[key]
        return super().pop(key, *default)

    def popitem(self):
        if self:
            self[next(reversed(self))]
        return super().popitem()

    # dict の展開・標準の JSON エンコーダにも実値を渡す。
    def __iter__(self):
        return super().__iter__()

    def items(self):
        return ItemsView(self)

    def values(self):
        return ValuesView(self)

    def copy(self):
        return dict(self)

    def __eq__(self, other):
        return dict(self) == other if not isinstance(other, _Object) else dict(self) == dict(other)

    def __ne__(self, other):
        return not self == other

    def __deepcopy__(self, memo):
        return deepcopy(dict(self), memo)


def read_rows(source, key, *, indexed=False):
    """保存配列を変更しない読み手用。既に編集した欄はメモリ上の現行値を使う。"""
    field = dict.get(source, key) if isinstance(source, _Object) else None
    if isinstance(field, _Field) and field.data[field.start] == _ARRAY:
        return field.report_rows() if indexed else field.rows(receipts=key == "質問の記録")
    return iter(source.get(key, ()))


def report_source(source, fields):
    """帳票を組む間だけ、元ファイルの配列を何度も走査できる読取り専用の行索引にする。"""
    if not isinstance(source, _Object):
        return source
    return ChainMap({
        key: read_rows(source, key, indexed=True) for key in fields
        if isinstance(field := dict.get(source, key), _Field) and field.data[field.start] == _ARRAY
    }, source)


def record_rows(saved):
    """追加の台帳も含め、記録のある列だけを従来どおり段の可変の欄にする。"""
    required = ("番号", "段", "対象", "頼った値")

    def is_record(row):
        return isinstance(row, dict) and all(key in row for key in required)

    for key in saved:
        if key == "questions":
            continue
        value = dict.__getitem__(saved, key) if isinstance(saved, _Object) else saved[key]
        if isinstance(value, _Field):
            if value.data[value.start] != _ARRAY:
                continue
            if not any(is_record(row) for row in value.rows(receipts=True)):
                continue
            value = saved[key]
        if isinstance(value, (list, tuple)):
            yield from (row for row in value if is_record(row))


def _version(saved):
    fields = ("records", "questions", "差し替えた記録")
    # 呼出側が取り出した可変の欄は毎回その場の値で照合する。
    pending = isinstance(saved, _Object) and all(
        isinstance(dict.__getitem__(saved, key), _Field) for key in fields if key in saved
    )
    field_ids = tuple(dict.__getitem__(saved, key) for key in fields if key in saved) if pending else ()
    if pending and saved.version and saved.version[0] == field_ids:
        return saved.version[1]
    digest = sha256(b"[")
    encoder = json.JSONEncoder(sort_keys=True, ensure_ascii=False)
    for index, key in enumerate(fields):
        if key not in saved and index == 2:
            continue
        value = dict.__getitem__(saved, key) if isinstance(saved, _Object) else saved[key]
        if isinstance(value, _Field):
            rows = value.rows()
            if index == 2 and _space(value.data, value.start + 1) == value.end - 1:
                continue
        else:
            if index == 2 and not value:
                continue
            rows = value
        digest.update(b", [" if index else b"[")
        for n, row in enumerate(rows):
            if n:
                digest.update(b", ")
            digest.update(encoder.encode(row).encode())
        digest.update(b"]")
    digest.update(b"]")
    value = digest.hexdigest()
    if pending:
        saved.version = field_ids, value
    return value


@contextmanager
def stage_io(*, minimum_bytes=_MIN_BYTES):
    """単一段を実行する CLI プロセスで使用。結果の JSON は通常の入口と共用する。"""
    from . import pipeline

    read = pipeline.read_json
    versions = pipeline.stage_versions
    with ExitStack() as opened:
        def read_stage(path):
            if not _STAGE.fullmatch(path.name) or path.stat().st_size < minimum_bytes:
                return read(path)
            with path.open("rb") as source:
                data = opened.enter_context(mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ))
            start = _space(data, 0)
            end = len(data)
            while end > start and data[end - 1] in b" \r\n\t":
                end -= 1
            if start >= end or data[start] != _OBJECT:
                return read(path)
            return _Object(data, start, end)

        pipeline.read_json = read_stage
        pipeline.stage_versions = lambda before: {stage: _version(saved) for stage, saved in before.items()}
        try:
            yield
        finally:
            pipeline.read_json = read
            pipeline.stage_versions = versions
