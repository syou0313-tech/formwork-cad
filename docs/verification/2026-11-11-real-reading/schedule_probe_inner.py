"""隔離環境の処理担当の中で動かす探り（断面リスト）。製品の AI 呼び出しを使い、指示と答えの形だけを変える。

今の製品の指示は、答えに「階」の欄が無く、種類を符号の頭文字で決めさせている。受け取った図面では
  - 同じ符号が階ごとに違う断面を持つ（大梁リスト・柱リスト）
  - 頭文字 B が大梁（大梁リストに載っている）
  - 鉄骨の部材の表が同じ頁にある
ので、階を行ごとに答えさせ、種類は表の見出しで決めさせ、鉄骨かどうかを分けて答えさせる。
依頼は /app/uploads/probe/ の PROBE_JOB のファイル。外へ送るのは頁の画像だけ。
"""
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

from src.services.anthropic_service import AnthropicService

logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="[%(asctime)s: %(levelname)s/probe] %(message)s")
PROBE = Path("/app/uploads/probe")

SYSTEM = """あなたは日本の建築構造図の断面リスト（柱リスト・大梁リスト・小梁リスト・壁リスト・スラブリストなど）を読むエキスパートです。
この画像から、部材の符号と断面寸法の対応表を抽出してください。

ルール:
- symbol: 表に書かれた符号そのまま（大文字・小文字も図面どおり。階の数字や記号を符号に付け足さない）。
  1 つの欄に複数の符号が並んでいれば（例: "SB1,SG1"）、符号ごとに別の行にする。
- list_title: その符号が載っている表の見出しそのまま（例: "大梁リスト"、"小梁リスト（1）"、"RC柱リスト"、"鉄骨柱リスト"）。
- member_type: **表の見出しで決める**。柱リスト=COL／大梁リスト（PC 大梁リストを含む）=GIR／小梁リスト=BEM／
  基礎梁リスト・地中梁リスト=FGB／基礎小梁リスト=FGB／壁リスト=WAL／スラブリスト・床リスト・耐圧スラブリスト=SLB／
  片持梁リスト=符号の頭文字が G なら GIR、それ以外は BEM／片持スラブ=SLB／基礎リスト=FND。
  見出しから決まらない時だけ符号の頭文字で決め、それでも決まらなければ OTH。
- material: "RC"（鉄筋コンクリート。現場で打つ PC 梁も RC とする）か "S"（鉄骨の部材。鉄骨柱リスト・鉄骨部材リスト・
  H 形鋼や鋼管の寸法で書かれた行）。
- floor: 階ごとに断面が違う表（行や列に「2階」「R階」などの見出しがある表）は、行ごとにその階を入れる。
  階の名前は次の中から選ぶ: {floors}。この中に無い階は図面の表記のまま書く。
  表に階の区別が無い符号は null（全階共通）。斜線で消された欄（その階には無い）は行を作らない。
- width_mm / depth_mm: 断面寸法 b×D を mm で（梁は幅 b を width_mm、せい D を depth_mm）。
  壁とスラブは厚さ t を width_mm に入れ、depth_mm は null。鉄骨の部材は null でよい。
- remarks: 寸法の原文（例: "650×1,000"、"t=180"）。端部と中央で断面が違う時は両方を書く。
- confidence: 0.0〜1.0。読めない寸法は null にし、推測の値を作らない。
- 配筋（主筋・帯筋・あばら筋）は抽出しない。表以外（凡例・注記）から符号を創作しない。"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {"schedules": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "symbol": {"type": "STRING"}, "list_title": {"type": "STRING", "nullable": True},
        "member_type": {"type": "STRING"}, "material": {"type": "STRING"},
        "floor": {"type": "STRING", "nullable": True},
        "width_mm": {"type": "NUMBER", "nullable": True}, "depth_mm": {"type": "NUMBER", "nullable": True},
        "remarks": {"type": "STRING", "nullable": True}, "confidence": {"type": "NUMBER", "nullable": True},
    }, "required": ["symbol", "member_type", "material"]}}},
    "required": ["schedules"],
}


async def main():
    job = json.loads((PROBE / os.environ["PROBE_JOB"]).read_text())
    image = (PROBE / job["image"]).read_bytes()
    system = SYSTEM.replace("{floors}", "、".join(job["floors"]))
    started = time.monotonic()
    result = await AnthropicService().analyze_with_prompt(
        image, system, "この断面リストから部材符号と断面寸法の対応表を抽出してください。",
        use_pro=True, response_schema=SCHEMA)
    out = {"label": job["label"], "elapsed_seconds": round(time.monotonic() - started, 1),
           "success": bool(result.get("success")), "error_code": result.get("error_code"), "error": result.get("error"),
           "schedules": result.get("schedules")}
    (PROBE / f"out-{job['label']}.json").write_text(json.dumps(out, ensure_ascii=False) + "\n")
    print(json.dumps({k: out[k] for k in ("label", "elapsed_seconds", "success", "error_code")}
                     | {"rows": len(out["schedules"] or [])}, ensure_ascii=False))


asyncio.run(main())
