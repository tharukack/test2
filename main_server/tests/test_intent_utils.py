import unittest
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.types.output_llm_type import (
    CleanResponseValidationError,
    ClassificationItem,
    OpenAICleanResponse,
    validate_clean_response_payload,
)
from app.utils.intent_utils import (
    check_connectivity_data_needed,
    check_only_cancel_command,
    check_only_cancel_reconnect_reminder_command,
)


class IntentUtilsTests(unittest.TestCase):
    def test_reconnect_reminder_cancel_is_supported_cancel_command(self):
        classifications = [
            ClassificationItem(
                intent="COMMAND_INTENT",
                category="CANCEL_REMIND_RECONNECT_BUG_CMD",
                subcategory="GENERAL",
                confidence=0.95,
            )
        ]

        self.assertTrue(check_only_cancel_command(classifications))
        self.assertTrue(check_only_cancel_reconnect_reminder_command(classifications))

    def test_other_cancel_command_is_not_reconnect_reminder_cancel(self):
        classifications = [
            ClassificationItem(
                intent="COMMAND_INTENT",
                category="CANCEL_STICKER_ORDER_CMD",
                subcategory="GENERAL",
                confidence=0.95,
            )
        ]

        self.assertTrue(check_only_cancel_command(classifications))
        self.assertFalse(check_only_cancel_reconnect_reminder_command(classifications))

    def test_misplaced_connectivity_category_is_repaired_for_routing(self):
        classifications = [
            ClassificationItem(
                intent="CONNECTIVITY_CMD",
                category="",
                subcategory="",
                confidence=0.95,
            )
        ]

        self.assertEqual(classifications[0].intent, "COMMAND_INTENT")
        self.assertEqual(classifications[0].category, "CONNECTIVITY_CMD")
        self.assertTrue(check_connectivity_data_needed(classifications))

    def test_classification_intent_schema_is_restricted_to_top_level_intents(self):
        schema = ClassificationItem.model_json_schema()

        self.assertEqual(
            set(schema["properties"]["intent"]["enum"]),
            {
                "QUESTION_INTENT",
                "COMMAND_INTENT",
                "INFORM_INTENT",
                "SOCIAL_INTENT",
            },
        )

    def test_classification_schema_restricts_category_and_subcategory_values(self):
        schema = ClassificationItem.model_json_schema()

        self.assertIn("CONNECTIVITY_CMD", schema["properties"]["category"]["enum"])
        self.assertIn("NON_MEDICAL", schema["properties"]["subcategory"]["enum"])

    def test_clean_response_schema_forbids_extra_properties_for_strict_outputs(self):
        schema = OpenAICleanResponse.model_json_schema()

        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["$defs"]["ClassificationItem"]["additionalProperties"])

    def test_invalid_subcategory_relationship_is_rejected(self):
        with self.assertRaises(ValueError):
            ClassificationItem(
                intent="COMMAND_INTENT",
                category="CONNECTIVITY_CMD",
                subcategory="REPEAT_TALK",
                confidence=0.95,
            )

    def test_validate_clean_response_requires_classification_normalized_alignment(self):
        payload = {
            "clean_text": ["Check my connection now."],
            "normalized_text": ["Check my connection now.", "Are my leads connected?"],
            "classification": [
                {
                    "intent": "COMMAND_INTENT",
                    "category": "CONNECTIVITY_CMD",
                    "subcategory": "",
                    "confidence": 0.95,
                }
            ],
            "is_small_talk": False,
            "small_talk_response": "",
            "calming_response": "",
            "needs_web_search": False,
            "remindPeriod": None,
        }

        with self.assertRaises(CleanResponseValidationError):
            validate_clean_response_payload(payload)

    def test_validate_clean_response_repairs_misplaced_category_payload(self):
        payload = {
            "clean_text": ["Check my connection now."],
            "normalized_text": ["Check my connection now."],
            "classification": [
                {
                    "intent": "CONNECTIVITY_CMD",
                    "category": "",
                    "subcategory": "",
                    "confidence": 0.95,
                }
            ],
            "is_small_talk": False,
            "small_talk_response": "",
            "calming_response": "",
            "needs_web_search": False,
            "remindPeriod": None,
        }

        response, repaired_count = validate_clean_response_payload(payload)

        self.assertEqual(repaired_count, 1)
        self.assertEqual(response.classification[0].intent, "COMMAND_INTENT")
        self.assertEqual(response.classification[0].category, "CONNECTIVITY_CMD")
        self.assertTrue(check_connectivity_data_needed(response.classification))

    def test_validate_clean_response_repairs_empty_social_category_payload(self):
        payload = {
            "clean_text": ["Thanks."],
            "normalized_text": ["Thanks."],
            "classification": [
                {
                    "intent": "SOCIAL_INTENT",
                    "category": "",
                    "subcategory": "",
                    "confidence": 0.95,
                }
            ],
            "is_small_talk": True,
            "small_talk_response": "No worries.",
            "calming_response": "",
            "needs_web_search": False,
            "remindPeriod": None,
        }

        response, repaired_count = validate_clean_response_payload(payload)

        self.assertEqual(repaired_count, 1)
        self.assertEqual(response.classification[0].intent, "SOCIAL_INTENT")
        self.assertEqual(response.classification[0].category, "SOCIAL_NON_ENDING")

    def test_validate_clean_response_rejects_bad_reminder_period(self):
        payload = {
            "clean_text": ["Remind me to reconnect in one hour."],
            "normalized_text": ["Remind me to reconnect in one hour."],
            "classification": [
                {
                    "intent": "COMMAND_INTENT",
                    "category": "REMIND_RECONNECT_BUG_CMD",
                    "subcategory": "",
                    "confidence": 0.95,
                }
            ],
            "is_small_talk": False,
            "small_talk_response": "",
            "calming_response": "",
            "needs_web_search": False,
            "remindPeriod": "one hour",
        }

        with self.assertRaises(CleanResponseValidationError):
            validate_clean_response_payload(payload)


if __name__ == "__main__":
    unittest.main()
