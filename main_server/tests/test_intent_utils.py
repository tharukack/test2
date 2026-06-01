import unittest
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.types.output_llm_type import ClassificationItem
from app.utils.intent_utils import (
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


if __name__ == "__main__":
    unittest.main()
