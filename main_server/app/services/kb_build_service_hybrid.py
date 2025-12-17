import json, pickle
from pathlib import Path
from sentence_transformers import SentenceTransformer
import faiss
from rank_bm25 import BM25Okapi
from app.core.config import Config
from tqdm import tqdm
import os

config = Config()

def load_kb():
    records = []
    for filename in tqdm(os.listdir(config.KB_DIR), desc="Loading KB files"):
        if not (filename.endswith(".jsonl") or filename.endswith(".json")):
            continue  # skip unrelated files

        file_path = os.path.join(config.KB_DIR, filename)
        print(f"📄 Loading {file_path}...")

        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                records.append(json.loads(line))
    return records

def make_retrieval_text(rec):
    # key idea: embed question + aliases + tags + 1 sentence summary
    aliases = rec.get("aliases", [])
    tags = rec.get("tags", [])
    summary = rec.get("short_answer", "")
    parts = [
        rec["question"],
        "\n".join(aliases),
        " ".join(tags),
        summary[:240]   # keep summary short
    ]
    return "\n".join([p for p in parts if p])

def build_faiss(records):
    model = SentenceTransformer(config.EMBEDDING_MODEL)
    texts = [make_retrieval_text(r) for r in records]
    vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=True)

    dim = vecs.shape[1]
    index = faiss.IndexFlatIP(dim)  # cosine via inner product on normalized vectors
    index.add(vecs)

    Path(config.INDEX_DIR).mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(Path(config.INDEX_DIR) / "faiss.index"))


    meta = [{
        "id": r["id"],
        "question": r["question"],
        "short_answer": r["short_answer"],
        "long_answer": r.get("long_answer",""),
        "aliases": r.get("aliases",[]),
        "tags": r.get("tags",[]),
        "updated_at": r.get("updated_at"),
    } for r in records]

    (Path(config.INDEX_DIR) / "faiss_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

def build_bm25(records):
    texts = [make_retrieval_text(r) for r in records]
    tokenized = [t.lower().split() for t in texts]
    bm25 = BM25Okapi(tokenized)

    with (Path(config.INDEX_DIR) / "bm25.pkl").open("wb") as f:
        pickle.dump({
            "bm25": bm25,
            "texts": texts
        }, f)

def main():
    records = load_kb()
    build_faiss(records)
    build_bm25(records)
    print("Indexes built.")

if __name__ == "__main__":
    main()