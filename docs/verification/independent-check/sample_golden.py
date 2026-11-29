"""Draw a reproducible stratified sample and extract source words with Poppler."""
import argparse
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import random
import subprocess
import xml.etree.ElementTree as ET

SEED = 202611290019
COUNT = 100
COORDINATES = ("xMin", "yMin", "xMax", "yMax")


def select(figures, seed):
    strata = defaultdict(list)
    for figure in figures:
        for index, item in enumerate(figure["items"]):
            strata[figure["kind"], item["kind"]].append((figure, index))
    rng = random.Random(seed)
    pools = []
    for key in sorted(strata):
        pool = sorted(strata[key], key=lambda pair: (pair[0]["id"], pair[1]))
        rng.shuffle(pool)
        pools.append(pool)
    if sum(map(len, pools)) < COUNT:
        raise ValueError("Fewer than 100 eligible entries")
    positions = [0] * len(pools)
    chosen = []
    while len(chosen) < COUNT:
        for index in rng.sample(range(len(pools)), len(pools)):
            if positions[index] < len(pools[index]):
                chosen.append(pools[index][positions[index]])
                positions[index] += 1
                if len(chosen) == COUNT:
                    break
    return sorted(chosen, key=lambda pair: (pair[0]["kind"], pair[0]["id"], pair[1]))


@lru_cache(maxsize=None)
def source_words(pdf, page):
    xml = subprocess.check_output(
        ["pdftotext", "-f", str(page), "-l", str(page), "-bbox", str(pdf), "-"]
    )
    return [
        {"text": word.text, "bbox": [float(word.get(key)) for key in COORDINATES]}
        for word in ET.fromstring(xml).findall(".//{*}word")
    ]


def overlaps(box, region):
    x0, y0, x1, y1 = box
    left, top, right, bottom = region
    return x0 < right and x1 > left and y0 < bottom and y1 > top


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shelf", type=Path)
    parser.add_argument("output", type=Path, help="Private file outside the repository")
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    figures = json.loads((args.shelf / "truth-v1.json").read_text())["figures"]
    rows = []
    for number, (figure, index) in enumerate(select(figures, args.seed), 1):
        item = figure["items"][index]
        pdf = args.shelf / "pdf" / (figure["source"] + ".pdf")
        words = source_words(pdf, figure["page"])
        # Keep context outside the stored frame as evidence for checking its boundary.
        x0, y0, x1, y1 = item["bbox"]
        nearby = (x0 - 45, y0 - 32, x1 + 45, y1 + 32)
        rows.append(
            {
                "number": number,
                "figure": figure["id"],
                "kind": figure["kind"],
                "page": figure["page"],
                "frame": figure["frame"],
                "pdf": str(pdf),
                "item_index": index,
                "item": item,
                "words": [
                    {**word, "in_frame": overlaps(word["bbox"], figure["frame"])}
                    for word in words
                    if overlaps(word["bbox"], nearby)
                ],
            }
        )
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    print(f"sample={len(rows)} source_pages={source_words.cache_info().misses}")


if __name__ == "__main__":
    main()
