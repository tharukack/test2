# jsonl_folder_to_csv.py
import json
import csv
from pathlib import Path
from typing import Any, Dict, List

FIELDS = [
    "id",
    "question",
    "aliases",
    "short_answer",
    "long_answer",
    "tags",
    "active",
    "updated_at",
]

def to_csv_list(v: Any) -> str:
    """Convert list/str/None into comma-separated string."""
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(str(x).strip() for x in v if str(x).strip())
    if isinstance(v, str):
        return v.strip()
    return str(v).strip()

def load_jsonl(jsonl_path: Path) -> List[Dict]:
    items = []
    with jsonl_path.open("r", encoding="utf-8-sig") as f:
        for line_num, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError("Line is not a JSON object")
                items.append(obj)
            except Exception as e:
                raise ValueError(f"{jsonl_path.name} line {line_num}: invalid JSON: {e}")
    return items

def jsonl_to_csv_file(jsonl_path: Path, csv_path: Path):
    items = load_jsonl(jsonl_path)

    rows = []
    for obj in items:
        row = {
            "id": str(obj.get("id", "")).strip(),
            "question": str(obj.get("question", "")).strip(),
            "aliases": to_csv_list(obj.get("aliases", "")),
            "short_answer": str(obj.get("short_answer", "")).strip(),
            "long_answer": str(obj.get("long_answer", "")).strip(),
            "tags": to_csv_list(obj.get("tags", "")),
            "active": obj.get("active", True),
            "updated_at": str(obj.get("updated_at", "")).strip(),
        }
        rows.append(row)

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    print(f"✅ {jsonl_path.name} -> {csv_path.name} ({len(rows)} rows)")

def convert_folder_jsonl_to_csv(input_dir: str, output_dir: str = None, recursive: bool = False):
    in_dir = Path(input_dir)
    if not in_dir.exists() or not in_dir.is_dir():
        raise ValueError(f"Input dir not found: {input_dir}")

    out_dir = Path(output_dir) if output_dir else in_dir

    pattern = "**/*.jsonl" if recursive else "*.jsonl"
    jsonl_files = sorted(in_dir.glob(pattern))

    if not jsonl_files:
        print("No JSONL files found.")
        return

    for jsonl_path in jsonl_files:
        rel = jsonl_path.relative_to(in_dir)  # keep subfolder structure
        csv_path = (out_dir / rel).with_suffix(".csv")
        jsonl_to_csv_file(jsonl_path, csv_path)

if __name__ == "__main__":
    INPUT_DIR = "knowledge_base/hybrid"   # <- change me
    OUTPUT_DIR = "converters/output"  # or None to write next to input

    convert_folder_jsonl_to_csv(
        input_dir=INPUT_DIR,
        output_dir=OUTPUT_DIR,
        recursive=False
    )