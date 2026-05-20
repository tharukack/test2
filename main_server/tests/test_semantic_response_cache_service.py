import sys
import types
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda: None)

try:
    import asyncpg  # noqa: F401
except ModuleNotFoundError:
    sys.modules["asyncpg"] = types.SimpleNamespace(Pool=object)

from app.services.semantic_response_cache_service import SemanticResponseCacheService
from app.services.small_talk_cache_service import SmallTalkCacheService
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse


def _embed_stub(_query: str) -> list[float]:
    return [0.0] * 1024


def _clean_response(
    *,
    normalized_text: list[str],
    classification: list[ClassificationItem],
    needs_web_search: bool = False,
) -> OpenAICleanResponse:
    return OpenAICleanResponse(
        clean_text=normalized_text,
        normalized_text=normalized_text,
        classification=classification,
        is_small_talk=False,
        small_talk_response="",
        calming_response="",
        needs_web_search=needs_web_search,
        remindPeriod=None,
    )


class SemanticResponseCacheServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = SemanticResponseCacheService(_embed_stub)

    def test_company_kb_question_is_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                )
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertEqual(reason, "cacheable")
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.normalized_query, "can i shower with heartbug?")

    def test_web_search_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["What is the weather today?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="GENERAL_Q",
                    subcategory="NON_MEDICAL",
                    confidence=0.95,
                )
            ],
            needs_web_search=True,
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "web_search")

    def test_multi_intent_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Order stickers."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="COMMAND_INTENT",
                    category="STICKER_ORDER_CMD",
                    subcategory="",
                    confidence=0.95,
                ),
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "multi_or_empty_intent")

    def test_symptom_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["I feel dizzy."],
            classification=[
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="SYMPTOM_INFORM",
                    subcategory="DIZZY",
                    confidence=0.95,
                )
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "not_cacheable:INFORM_INTENT:SYMPTOM_INFORM:DIZZY")


class SmallTalkCacheServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = SmallTalkCacheService(_embed_stub)

    def test_short_greeting_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("hello bugsy")

        self.assertTrue(safe)
        self.assertEqual(status, "greeting")

    def test_symptom_message_is_blocked_before_lookup(self):
        safe, status = self.service.is_safe_lookup_text("hi I feel dizzy")

        self.assertFalse(safe)
        self.assertEqual(status, "blocked_keyword")

    def test_unknown_short_text_does_not_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("can you")

        self.assertFalse(safe)
        self.assertEqual(status, "unknown_small_talk_type")

    def test_repeated_words_are_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("Hey hey hey, how are you?")

        self.assertEqual(cleaned, "hey how are you")

    def test_filler_words_are_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("Um uh mmm hey, how are you?")

        self.assertEqual(cleaned, "hey how are you")

    def test_only_filler_words_are_not_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("um uh mmm")

        self.assertFalse(safe)
        self.assertEqual(status, "empty")

    def test_repeated_phrase_is_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("How are you? How are you?")

        self.assertEqual(cleaned, "how are you")

    def test_repeated_safe_text_can_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("Hey hey hey, how are you?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_repeated_blocked_text_is_still_blocked(self):
        safe, status = self.service.is_safe_lookup_text("Hi dizzy dizzy dizzy")

        self.assertFalse(safe)
        self.assertEqual(status, "blocked_keyword")

    def test_all_right_acknowledgement_is_safe_after_cleanup(self):
        cleaned = self.service.clean_lookup_text("No, no, no, no, I say that's all right.")
        safe, status = self.service.is_safe_lookup_text("No, no, no, no, I say that's all right.")

        self.assertEqual(cleaned, "no i say that's all right")
        self.assertTrue(safe)
        self.assertEqual(status, "acknowledgement")

    def test_pure_question_small_talk_is_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["Hello."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                )
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Hi, how can I help?"

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertTrue(eligible)
        self.assertEqual(item.category, "SMALL_TALK_Q")

    def test_all_small_talk_classifications_are_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["How are you?", "How's it going?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "I'm good, thanks for asking."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertTrue(eligible)
        self.assertEqual(item.category, "SMALL_TALK_Q")

    def test_mixed_small_talk_classifications_are_not_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["Hello.", "I feel dizzy."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="SYMPTOM_INFORM",
                    subcategory="DIZZY",
                    confidence=1.0,
                ),
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Hi."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertFalse(eligible)
        self.assertIsNone(item)

    def test_hows_it_going_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("How's it going?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_patient_profile_small_talk_is_not_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["What is my name?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="PATIENT_PROFILE",
                    confidence=0.95,
                )
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Your name is Sam."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertFalse(eligible)
        self.assertIsNone(item)


if __name__ == "__main__":
    unittest.main()
