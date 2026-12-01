"""依存する記録と答えが同じ部分の計算を再利用する。"""

import hashlib
import json
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


class StageParts:
    def __init__(self, records, source, stage, provider, previous, answers):
        self.records = {row["番号"]: row for row in records}
        self.record_versions = {}
        self.answers = answers
        self.previous = previous
        self.output = {}
        root = Path(__file__).parent
        modules = sorted(root.glob("*.py")) + sorted(root.glob("*.json")) + sorted((root / "prompts").glob("*.*"))
        self.version = fingerprint([source, stage, provider,
                                    [hashlib.sha256(path.read_bytes()).hexdigest() for path in modules]])

    def calculate(self, key, dependencies, inputs, calculation):
        old = self.previous.get(key, {})
        # 旧い記録に参照が無い場合は読み直して、既知の依存と同じとはみなさない。
        references = list(dict.fromkeys(dependencies))
        record_versions = []
        for number in references:
            if number in self.records:
                if number not in self.record_versions:
                    self.record_versions[number] = fingerprint(self.records[number])
                record_versions.append([number, self.record_versions[number]])
        complete = bool(references) and len(record_versions) == len(references)
        version = fingerprint([self.version, record_versions, inputs])
        submitted = {number: self.answers[number] for number in old.get("問い", ()) if number in self.answers}
        if complete and old.get("版") == version and old["答え"] == submitted:
            # 今回の上流計算が後で結果を更新するため、保存する値と返す値は同じ入れ物を共有しない。
            result = json.loads(json.dumps(old["結果"], ensure_ascii=False))
            self.output[key] = old
            return result

        result, questions = calculation()
        self.output[key] = {
            "版": version,
            "頼った値": references,
            "問い": sorted(questions),
            "答え": {number: self.answers[number] for number in questions if number in self.answers},
            "結果": json.loads(json.dumps(result, ensure_ascii=False)),
        }
        return result
