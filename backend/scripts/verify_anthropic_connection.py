"""合成図面だけでClaudeの実呼出し経路を確認する（DB変更・実図面送信なし）。"""
import asyncio
import io
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFont
from src.config import settings
from src.services.ai_vision_service import AIVisionService


def synthetic_image(schedule: bool = False) -> bytes:
    image = Image.new("RGB", (1200, 1000), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    if schedule:
        draw.text((100, 80), "COLUMN SCHEDULE", font=font, fill="black")
        draw.rectangle((100, 180, 1000, 400), outline="black", width=3)
        draw.line((100, 280, 1000, 280), fill="black", width=3)
        draw.text((130, 210), "Symbol        Width (mm)        Depth (mm)", font=font, fill="black")
        draw.text((130, 310), "C1                600                      600", font=font, fill="black")
    else:
        draw.text((100, 30), "1F FLOOR PLAN - ALL DIMENSIONS IN mm", font=font, fill="black")
        for x, label in ((250, "X1"), (900, "X2")):
            draw.line((x, 180, x, 870), fill="gray", width=2)
            draw.text((x - 20, 890), label, font=font, fill="black")
        for y, label in ((250, "Y2"), (800, "Y1")):
            draw.line((170, y, 950, y), fill="gray", width=2)
            draw.text((100, y - 10), label, font=font, fill="black")
        draw.text((540, 170), "7000", font=font, fill="black")
        draw.text((970, 510), "6000", font=font, fill="black")
        for x in (250, 900):
            for y in (250, 800):
                draw.rectangle((x-25, y-25, x+25, y+25), outline="black", width=4)
                draw.text((x-70, y+40), "C1 600x600", font=font, fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


async def main() -> int:
    if settings.AI_PROVIDER != "anthropic":
        print(json.dumps({"success": False, "reason": "anthropic provider required"}))
        return 1
    ai = AIVisionService()
    floor = synthetic_image()
    classified = await ai.classify_page(floor)
    schedule = await ai.extract_member_schedule(synthetic_image(True))
    extracted = await ai.extract_anchor_layout(floor, UUID("00000000-0000-4000-a000-000000000001"))
    results = {
        "classification": {"success": classified.get("success"), "model": classified.get("model_used"),
                           "page_type": classified.get("page_type")},
        "schedule": {"success": schedule.get("success"), "model": schedule.get("model_used"),
                     "count": len(schedule.get("schedules", []))},
        "members": {"success": extracted.get("success"), "model": extracted.get("model_used"),
                    "count": len(extracted.get("members", []))},
    }
    passed = (classified.get("success") is True and classified.get("page_type") == "FLOOR_PLAN"
              and schedule.get("success") is True and extracted.get("success") is True
              and len(extracted.get("members", [])) == 4
              and any(row.get("symbol") == "C1" and row.get("width_mm") == 600
                      and row.get("depth_mm") == 600 for row in schedule.get("schedules", [])))
    print(json.dumps({"passed": passed, "results": results}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
