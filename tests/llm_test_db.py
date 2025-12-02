import json
import numpy as np
import faiss
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

class KnowledgeBaseService:
    def __init__(self):
        print("Loading BGE-Large model...")
        self.model = SentenceTransformer("BAAI/bge-large-en-v1.5")
        print("Loading FAISS index...")
        self.index = faiss.read_index("knowledge_base/faiss_data/kb.index")
        print("Loading metadata...")
        with open("knowledge_base/faiss_data/kb_meta.json") as f:
            self.meta = json.load(f)
        self.model.max_seq_length = 512

    def embed(self,text):
        return self.model.encode(text, normalize_embeddings=True)

    def search_best_answer(self, query: str, top_k: int = 5):
        q = "question: " + query.lower().strip()
        q_emb = self.embed(q).astype("float32")
        q_emb = np.expand_dims(q_emb, axis=0)

        scores, idxs = self.index.search(q_emb, top_k)

        results = []
        for score, i in zip(scores[0], idxs[0]):
            results.append({
                "id": self.meta["ids"][i],
                "question": self.meta["questions"][i],
                "answer": self.meta["answers"][i],
                "score": float(score)
            })
        return results
    
TEST_INPUTS = [
    "What is arrhythmia?",
    "Do you know about atrial fibrillation?",
    "What do you know about atrial fibrillation?",
    "tell me about hertbug",
    "What can the HeartBug device do?",
    "What can you do?",
    "can you hear me?",
    "can i wear it?",
    "can i wear heartbug?",
    "can i wear it",
    "can i wear heartbug",
    "who are you?",
    "what are you?",
    "who are you",
    "what are you",
    "What is the HeartBug device",
    "what does heartbug monitor?",
    "question:what does it monitor",
    "why my doctor prescribe heartbug?",
    "Is my data safe?",
    "Is my data safe Heartbug?",
    "Can I wear it while swimming?",
    "can I wear it while swimming?",
    "can I wear it while swimming",
    "Can I wear heartbug while swimming?",
    "can I wear heartbug while swimming?",
    "can I wear heartbug while swimming",
    "Can you store what i said?",
    "Can you remember my voice?",
    "How do i order stickers?",
    "Who built you?",
    "Who programmed you?",
    "What can you do?",
    "What are you made of?",
    "Can you play music?",
    "who are you?",
    "can i call you bugsy?",
    "Do i need to wear everyday?",
    "are you boxy from heartbug",
    "can i call you buksy bug",
    "do you love me",
    "can you go offline",
    "How do I start a recording"
]

TEST_INPUTS2 = [
    "can patient wear heartbug?"
]

kb = KnowledgeBaseService()

def _truncate(text: str, limit: int = 140) -> str:
    t = (text or "").strip().replace("\n", " ")
    return t if len(t) <= limit else t[: limit - 3] + "..."

for i, sentence in enumerate(TEST_INPUTS2, 1):
    print()
    print(f"🗣️ Input {i}: {sentence}")
    results = kb.search_best_answer(sentence)
    if not results:
        print("  (no results)")
    else:
        for rank, r in enumerate(results, 1):
            rid = r.get("id", "?")
            score = r.get("score", 0.0)
            question = r.get("question","?")
            snippet = _truncate(r.get("answer", ""))
            print(f"  {rank}. [{rid}] score={score:.4f} — {question}: {snippet}")
    print("-" * 80)
