from app.services.kb_service_hybrid import KnowledgeBaseService
import os, sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))


kbService = KnowledgeBaseService()


if __name__ == "__main__":
    print("hybrid kb service")

    def print_results(query, results):
        print(f"\n=== Query: {query} ===")
        if not results:
            print("- No results found.")
            return
        for i, item in enumerate(results, start=1):
            id_ = item.get("id", "")
            score = item.get("score")
            score_str = f"{score:.4f}" if isinstance(score, (int, float)) else str(score)
            q_text = item.get("question", "")
            short = item.get("short_answer", "")
            tags = ", ".join(item.get("tags", [])) if item.get("tags") else ""

            print(f"- Result {i} — {id_} (score {score_str})")
            if q_text:
                print(f"  Question: {q_text}")
            if short:
                print(f"  Short answer: {short}")
            if tags:
                print(f"  Tags: {tags}")

    default_tests = [
        "what should i do when i feel headaches",
        "can i swim with heartbug",
        "heartbug fell off while sleeping",
        "does heartbug track location",
        "how do i start a manual recording",
        "can i travel with heartbug",
    ]

    for q in default_tests:
        result = kbService.search_best_answer(q)
        print_results(q, result)
        
