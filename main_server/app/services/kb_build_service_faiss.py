import json
import numpy as np
import faiss
from sentence_transformers import SentenceTransformer
from app.core.config import Config
from tqdm import tqdm
import os

config = Config()

MODEL_NAME = config.EMBEDDING_MODEL
KB_DIR = "knowledge_base/unique"

# ---- Load Local BGE Large ----
print("Loading embedding model (BGE-Large)...")
model = SentenceTransformer(MODEL_NAME)
model.max_seq_length = 512

# ---- Load Knowledge Base ----
entries = []
questions = []
ids = []
answers = []

def embed(text):
    return model.encode(text, normalize_embeddings=True)

for filename in tqdm(os.listdir(KB_DIR), desc="Loading KB files"):
    if not (filename.endswith(".jsonl") or filename.endswith(".json")):
        continue  # skip unrelated files

    file_path = os.path.join(KB_DIR, filename)
    print(f"📄 Loading {file_path}...")

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            continue

        try:
            # Handle array-style JSON ([ ... ])
            if content.startswith("["):
                data = json.loads(content)
            else:  # JSONL format (one JSON object per line)
                data = [json.loads(line) for line in content.splitlines() if line.strip()]

            entries.extend(data)
        except json.JSONDecodeError as err:
            print(f"⚠️ Skipping {filename}: invalid JSON ({err})")

# Combine question + answer into a single searchable text
for item in entries:
    q = item["question"].strip().lower()
    questions.append(q)
    ids.append(item["id"])
    answers.append(item["answer"].strip().lower())

# ---- Embed the questions ----
# Show progress during embedding for better visibility on long runs
vectors = np.array([embed(ans) for ans in tqdm(answers, desc="Embedding answers")]).astype("float32")

# ---- Build FAISS index ----
d = vectors.shape[1]
index = faiss.IndexFlatIP(d)    # cosine similarity (dot product with normalized vectors)
index.add(vectors)

# ---- Save index + metadata ----
faiss.write_index(index, "knowledge_base/faiss_data/kb.index")

meta = {
    "ids": ids,
    "questions": questions,
    "answers": answers
}

json.dump(meta, open("knowledge_base/faiss_data/kb_meta.json", "w"))
print("Index built and saved successfully.")
