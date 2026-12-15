"""Download labelled invoice images from a public dataset for evaluation on data we didn't generate.

    python evaluation/fetch_public_invoices.py evaluation/public_invoices --count 40

Source: Hugging Face `mychen76/invoices-and-receipts_ocr_v1` (417 invoice scans with field labels;
the rest of the dataset is receipts, which are skipped). Check the dataset card's licence before
redistributing the images. The folder is gitignored; only the reports are committed.
"""

import argparse
import ast
import json
import random
import urllib.request
from pathlib import Path

DATASET = "mychen76/invoices-and-receipts_ocr_v1"
ROWS = f"https://datasets-server.huggingface.co/rows?dataset={DATASET}&config=default&split=train"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    invoices = []
    for offset in range(0, 2300, 100):
        page = json.load(urllib.request.urlopen(f"{ROWS}&offset={offset}&length=100", timeout=60))
        for item in page.get("rows", []):
            row = item["row"]
            try:
                label = ast.literal_eval(json.loads(row["parsed_data"])["json"])  # data, never eval
            except (ValueError, SyntaxError, KeyError):
                continue
            if isinstance(label, dict) and "header" in label:
                invoices.append((item["row_idx"], label, row["image"]["src"]))

    labels = {}
    for idx, label, src in random.Random(args.seed).sample(invoices, args.count):
        name = f"real_{idx:04d}"
        urllib.request.urlretrieve(src, args.out / f"{name}.jpg")
        labels[name] = label
    (args.out / "raw_labels.json").write_text(json.dumps(labels))
    print(f"saved {len(labels)} of {len(invoices)} invoices to {args.out}")


if __name__ == "__main__":
    main()
