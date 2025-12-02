import json
import psycopg2
from sentence_transformers import SentenceTransformer
from tqdm import tqdm
from app.core.config import Config
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2 import sql
import os
import numpy as np

config = Config()

MODEL_NAME = config.EMBEDDING_MODEL
KB_DIR = "knowledge_base"
duplicateIncrement = 1

# ---------- Connect or Create Database ----------
try:
    conn = psycopg2.connect(config.db_url)
    print(f"✅ Connected to existing database: {config.DB_NAME}")
except psycopg2.OperationalError:
    print(f"⚠️ Database '{config.DB_NAME}' not found. Creating it...")
    default_conn = psycopg2.connect(
        dbname="postgres",
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        host=config.DB_HOST,
        port=config.DB_PORT,
    )
    default_conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cur = default_conn.cursor()
    cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.DB_NAME)))
    cur.close()
    default_conn.close()
    conn = psycopg2.connect(config.db_url)
    print(f"✅ Database '{config.DB_NAME}' created successfully.")

cur = conn.cursor()


cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
cur.execute("""
CREATE TABLE IF NOT EXISTS knowledge_base (
  id TEXT PRIMARY KEY,
  question TEXT,
  original_question TEXT,
  answer TEXT,
  intent_path TEXT,
  embedding vector(1024)
);
""")
conn.commit()


print("🧠 Loading embedding model...")
model = SentenceTransformer(MODEL_NAME)


print("📘 Reading KB file...")
entries = []

for filename in os.listdir(KB_DIR):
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

print(f"💾 Embedding and inserting {len(entries)} records...")
for e in tqdm(entries):

    # --- Check for existing ID ---
    cur.execute("SELECT 1 FROM knowledge_base WHERE id = %s;", (e["id"],))
    exists = cur.fetchone()

    kb_id = e["id"]
    if exists:
        kb_id = f"{e['id']}_v{duplicateIncrement}"
        duplicateIncrement+1

    emb = model.encode(e["question"])
    emb = emb / np.linalg.norm(emb)  # <-- normalize
    emb = emb.tolist()
    md = e.get("metadata", {})
    cur.execute("""
        INSERT INTO knowledge_base (id, question, original_question, answer, intent_path, embedding)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO NOTHING;
    """, (
        e["id"], e["question"], e["original_question"],e["answer"],
        md.get("intent_path"), emb
    ))

conn.commit()
print("✅ Knowledge base built successfully!")
cur.close()
conn.close()