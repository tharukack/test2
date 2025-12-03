import onnxruntime as ort
import numpy as np
from transformers import AutoTokenizer
import joblib
import torch
import torch.nn.functional as F

class ClassifierService:
    # def __init__(
    #     self,
    #     model_path: str = "ml_model/bugsy_intent_classifier.onnx",
    #     max_len: int = 64
    # ):

    #     self.session = ort.InferenceSession(model_path,providers=["CPUExecutionProvider"])
    #     self.tokenizer = AutoTokenizer.from_pretrained("microsoft/deberta-v3-base", use_fast=True)

    #     self.max_len = max_len
    #     self.le_l1 = joblib.load("ml_model/encoders/le_l1.pkl")
    #     self.le_l2 = joblib.load("ml_model/encoders/le_l2.pkl")
    #     self.le_l3 = joblib.load("ml_model/encoders/le_l3.pkl")

    #     # Log model inputs (optional)
    #     for inp in self.session.get_inputs():
    #         print(f"[ONNX Input] {inp.name}: {inp.type}, shape={inp.shape}")

    # def predict(self, text: str):
    #     """
    #     Returns tuple (l1_label, l2_label, l3_label, probs)
    #     """

    #     # === 1️⃣ Tokenize ===
    #     enc = self.tokenizer(
    #         text,
    #         return_tensors="np",
    #         truncation=True,
    #         padding="max_length",
    #         max_length=self.max_len,
    #     )

    #     # === 2️⃣ Prepare input dict ===
    #     inputs = {
    #         "input_ids": enc["input_ids"].astype(np.int64),
    #         "attention_mask": enc["attention_mask"].astype(np.float32),
    #     }

    #     # === 3️⃣ Run ONNX model ===
    #     logits_l1, logits_l2, logits_l3 = self.session.run(None, inputs)

    #     # === 4️⃣ Postprocess ===
    #     p1 = torch.sigmoid(torch.tensor(logits_l1)).squeeze(0)
    #     p2 = F.softmax(torch.tensor(logits_l2), dim=-1).squeeze(0)
    #     p3 = F.softmax(torch.tensor(logits_l3), dim=-1).squeeze(0)

    #     # === 5️⃣ Get predictions ===
    #     l1_idx, l2_idx, l3_idx = (
    #         p1.argmax().item(),
    #         p2.argmax().item(),
    #         p3.argmax().item(),
    #     )

    #     if self.le_l1 and self.le_l2 and self.le_l3:
    #         l1_label = self.le_l1.inverse_transform([l1_idx])[0]
    #         l2_label = self.le_l2.inverse_transform([l2_idx])[0]
    #         l3_label = self.le_l3.inverse_transform([l3_idx])[0]
    #     else:
    #         l1_label, l2_label, l3_label = str(l1_idx), str(l2_idx), str(l3_idx)

    #     # === 6️⃣ Print debug (optional) ===
    #     print(f"\n🧩 Input: {text}")
    #     print(f"→ L1: {l1_label} ({p1.max():.2f})")
    #     print(f"→ L2: {l2_label} ({p2.max():.2f})")
    #     print(f"→ L3: {l3_label} ({p3.max():.2f})")

    #     # === 7️⃣ Return results ===
    #     return {
    #         "L1": l1_label,
    #         "L2": l2_label,
    #         "L3": l3_label,
    #         "confidence": {
    #             "L1": float(p1.max()),
    #             "L2": float(p2.max()),
    #             "L3": float(p3.max()),
    #         },
    #     }
    print("Commented out")

classifier = ClassifierService()
