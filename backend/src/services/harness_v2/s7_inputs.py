"""高さの数値回答を問いと対象に結び、差し替えの履歴を残す。"""

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256

from .s7_heights import finite, make_record, record_refs


class NumericAnswers:
    def __init__(self, answers, previous):
        self.answers = answers
        self.previous = previous
        self.changed = []

    @staticmethod
    def number(seed, record):
        return f"{seed}-{sha256(record.encode()).hexdigest()[:16]}"

    def apply(self, row, question, replace_values):
        if not question or question["入力の型"] != "I1":
            return row, question, None
        seed = question["番号"]
        number = self.number(seed, row["番号"])
        question.update({"番号": number, "見せる図": row["根拠の位置"]})
        if row["問いの番号"] == seed:
            row["問いの番号"] = number
        submitted = self.answers.get(number)
        if submitted is None:
            return row, question, None
        values = {key: submitted[key] for key in question["受ける形"] if key in submitted} if isinstance(submitted, dict) else {}
        if (not values or not all(finite(n) for n in values.values()) or submitted.get("単位") != "mm"
                or submitted.get("対象") != question["対象"] or replace_values is None):
            question["受けなかった答え"] = "対象と単位 mm を確かめ、必要な欄に数を入力してください"
            return row, question, None

        answer = deepcopy(submitted)
        old = (self.previous.get(f"{number}-answer") or {}).get("差し替え") or {}
        logged_at = old.get("時刻") if old.get("答え") == answer else None
        logged_at = logged_at or datetime.now(timezone.utc).isoformat()
        source = make_record(f"{number}-answer", row["手"], "人が確かめた高さの数", values, "確定", "人の答え",
                             ("D9", "D19", "D59"), "入力した対象と単位を照合した",
                             anchor=row, refs=row["頼った値"], question=number)
        fixed = replace_values(values, source)
        if fixed is None:
            question["受けなかった答え"] = "入力した数が図の他の高さまたは寸法と合いません"
            return row, question, None
        previous = deepcopy(row["値"])
        history = {"前の値": previous, "時刻": logged_at, "問いの番号": number, "答え": answer}
        source["差し替え"] = {**history, "前の値": {key: previous.get(key) for key in values}}
        fixed.update({"差し替え": history, "問いの番号": number,
                      "頼った値": list(dict.fromkeys([*fixed["頼った値"], *record_refs([source])]))})
        question.update({"状態": "閉じた", "答え": answer, "時刻": logged_at, "差し替える記録": [fixed["番号"]]})
        self.changed.append(fixed)
        return fixed, question, source
