import csv, json, datetime
from pathlib import Path
import os, sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

REQUIRED = ["id","question","short_answer","long_answer","aliases","tags","active"]

def split_list(s):
    return [x.strip() for x in s.split(",") if x.strip()]

def csv_to_jsonl_file(csv_path: Path, jsonl_path: Path):
    out = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        for row_num, row in enumerate(reader, start=2):
            # validate required cols exist
            for k in REQUIRED:
                if k not in row:
                    raise ValueError(f"{csv_path.name} Row {row_num}: missing column '{k}'")

            if not row["id"].strip():
                raise ValueError(f"{csv_path.name} Row {row_num}: id is empty")
            if not row["question"].strip():
                raise ValueError(f"{csv_path.name} Row {row_num}: question is empty")

            item = {
                "id": row["id"].strip(),
                "question": row["question"].strip(),
                "aliases": split_list(row.get("aliases","")),
                "short_answer": row.get("short_answer","").strip(),
                "long_answer": row.get("long_answer","").strip(),
                "tags": split_list(row.get("tags","")),
                "active": str(row.get("active","true")).strip().lower() in ["true","1","yes","y"],
                "updated_at": row.get("updated_at","").strip() or datetime.date.today().isoformat()
            }
            out.append(item)

    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("w", encoding="utf-8") as f:
        for item in out:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    print(f"✅ {csv_path.name} -> {jsonl_path.name} ({len(out)} rows)")

def convert_folder_csv_to_jsonl(input_dir: str, output_dir: str = None, recursive: bool = False):
    in_dir = Path(input_dir)
    if not in_dir.exists() or not in_dir.is_dir():
        raise ValueError(f"Input dir not found: {input_dir}")

    out_dir = Path(output_dir) if output_dir else in_dir

    pattern = "**/*.csv" if recursive else "*.csv"
    csv_files = sorted(in_dir.glob(pattern))

    if not csv_files:
        print("No CSV files found.")
        return

    for csv_path in csv_files:
        # keep same relative structure if recursive
        rel = csv_path.relative_to(in_dir)
        jsonl_path = (out_dir / rel).with_suffix(".jsonl")
        csv_to_jsonl_file(csv_path, jsonl_path)

if __name__ == "__main__":
    INPUT_DIR = "knowledge_base/hybrid"   # <- change me
    OUTPUT_DIR = "converters/output"  # or None to write next to input

    convert_folder_csv_to_jsonl(
        input_dir=INPUT_DIR,
        output_dir=OUTPUT_DIR,   # set to None if you want outputs in same folder
        recursive=False          # True if you want subfolders too
    )