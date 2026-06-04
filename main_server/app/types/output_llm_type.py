from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from typing import Any, Literal, Optional
from dataclasses import dataclass, field
from datetime import date
import time
from app.types.enum_types import (
    BugsyControlCmdSub,
    BugsyControlQSub,
    CommandIntent,
    CompanyKbQSub,
    ContactMobileCmdSub,
    ContactMobileQSub,
    GeneralQSub,
    InformIntent,
    MainIntentGroup,
    PatientAccountSub,
    QuestionIntent,
    SmallTalkQSub,
    SocialIntent,
    SymptomInformSub,
)


def _enum_values(enum_cls) -> set[str]:
    return {item.value for item in enum_cls}


ClassificationIntent = Literal[
    "QUESTION_INTENT",
    "COMMAND_INTENT",
    "INFORM_INTENT",
    "SOCIAL_INTENT",
]

VALID_CLASSIFICATION_INTENTS = {item.value for item in MainIntentGroup}

INTENT_CATEGORIES: dict[str, set[str]] = {
    MainIntentGroup.QUESTION_INTENT.value: _enum_values(QuestionIntent),
    MainIntentGroup.COMMAND_INTENT.value: _enum_values(CommandIntent),
    MainIntentGroup.INFORM_INTENT.value: _enum_values(InformIntent),
    MainIntentGroup.SOCIAL_INTENT.value: _enum_values(SocialIntent),
}

CATEGORY_TO_INTENT = {
    **{item.value: MainIntentGroup.QUESTION_INTENT.value for item in QuestionIntent},
    **{item.value: MainIntentGroup.COMMAND_INTENT.value for item in CommandIntent},
    **{item.value: MainIntentGroup.INFORM_INTENT.value for item in InformIntent},
    **{item.value: MainIntentGroup.SOCIAL_INTENT.value for item in SocialIntent},
}

SUBCATEGORIES_BY_CLASSIFICATION: dict[tuple[str, str], set[str]] = {
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.SMALL_TALK_Q.value): _enum_values(SmallTalkQSub),
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.COMPANY_KB_Q.value): _enum_values(CompanyKbQSub),
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.BUGSY_CONTROL_Q.value): _enum_values(BugsyControlQSub),
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.CONTACT_MOBILE_Q.value): _enum_values(ContactMobileQSub),
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.PATIENT_ACCOUNT_Q.value): _enum_values(PatientAccountSub),
    (MainIntentGroup.QUESTION_INTENT.value, QuestionIntent.GENERAL_Q.value): _enum_values(GeneralQSub),
    (MainIntentGroup.COMMAND_INTENT.value, CommandIntent.BUGSY_CONTROL_CMD.value): _enum_values(BugsyControlCmdSub),
    (MainIntentGroup.COMMAND_INTENT.value, CommandIntent.CONTACT_MOBILE_CMD.value): _enum_values(ContactMobileCmdSub),
    (MainIntentGroup.COMMAND_INTENT.value, CommandIntent.PATIENT_ACCOUNT_CMD.value): _enum_values(PatientAccountSub),
    (MainIntentGroup.INFORM_INTENT.value, InformIntent.SYMPTOM_INFORM.value): _enum_values(SymptomInformSub),
}

NO_SUBCATEGORY = {""}
REMINDER_CATEGORIES = {
    QuestionIntent.REMIND_RECONNECT_BUG_Q.value,
    CommandIntent.REMIND_RECONNECT_BUG_CMD.value,
}

ClassificationCategory = Literal[*tuple(sorted(CATEGORY_TO_INTENT))]
ClassificationSubcategory = Literal[*tuple(sorted(
    {
        "",
        *_enum_values(PatientAccountSub),
        *_enum_values(SmallTalkQSub),
        *_enum_values(CompanyKbQSub),
        *_enum_values(GeneralQSub),
        *_enum_values(BugsyControlQSub),
        *_enum_values(BugsyControlCmdSub),
        *_enum_values(ContactMobileQSub),
        *_enum_values(ContactMobileCmdSub),
        *_enum_values(SymptomInformSub),
    }
))]


class CleanResponseValidationError(ValueError):
    """Raised when a clean/classification response cannot be trusted."""


def allowed_subcategories(intent: str, category: str) -> set[str]:
    return SUBCATEGORIES_BY_CLASSIFICATION.get((intent, category), NO_SUBCATEGORY)


def repair_classification_payload(value: Any) -> tuple[Any, bool]:
    if not isinstance(value, dict):
        return value, False

    repaired = dict(value)
    repaired_counted = False

    if repaired.get("subcategory") is None:
        repaired["subcategory"] = ""
        repaired_counted = True

    intent = repaired.get("intent")
    category = repaired.get("category")
    subcategory = repaired.get("subcategory")

    if isinstance(intent, str) and intent not in VALID_CLASSIFICATION_INTENTS:
        repaired_intent = CATEGORY_TO_INTENT.get(intent)
        if repaired_intent is not None:
            repaired["intent"] = repaired_intent
            repaired["category"] = intent
            if category and not subcategory:
                repaired["subcategory"] = category
            repaired_counted = True

    intent = repaired.get("intent")
    category = repaired.get("category")
    subcategory = repaired.get("subcategory")

    if (
        intent == MainIntentGroup.SOCIAL_INTENT.value
        and category in ("", None)
    ):
        repaired["category"] = SocialIntent.SOCIAL_NON_ENDING.value
        repaired["subcategory"] = ""
        repaired_counted = True

    intent = repaired.get("intent")
    category = repaired.get("category")
    subcategory = repaired.get("subcategory")

    if (
        isinstance(intent, str)
        and intent in VALID_CLASSIFICATION_INTENTS
        and isinstance(category, str)
        and category in CATEGORY_TO_INTENT
        and CATEGORY_TO_INTENT[category] != intent
    ):
        repaired["intent"] = CATEGORY_TO_INTENT[category]
        repaired_counted = True

    intent = repaired.get("intent")
    category = repaired.get("category")
    subcategory = repaired.get("subcategory")

    allowed_categories = INTENT_CATEGORIES.get(intent, set())
    if (
        isinstance(category, str)
        and category not in allowed_categories
        and isinstance(subcategory, str)
        and subcategory in allowed_categories
    ):
        repaired["category"] = subcategory
        repaired["subcategory"] = ""
        repaired_counted = True

    intent = repaired.get("intent")
    category = repaired.get("category")
    subcategory = repaired.get("subcategory")
    if (
        isinstance(intent, str)
        and isinstance(category, str)
        and allowed_subcategories(intent, category) == NO_SUBCATEGORY
        and subcategory == "GENERAL"
    ):
        repaired["subcategory"] = ""
        repaired_counted = True

    return repaired, repaired_counted


def repair_clean_response_payload(payload: Any) -> tuple[Any, int]:
    if not isinstance(payload, dict):
        return payload, 0

    classifications = payload.get("classification")
    if not isinstance(classifications, list):
        return payload, 0

    repaired_items = []
    repaired_count = 0
    for item in classifications:
        repaired_item, was_repaired = repair_classification_payload(item)
        repaired_items.append(repaired_item)
        if was_repaired:
            repaired_count += 1

    if repaired_count == 0:
        return payload, 0

    repaired_payload = dict(payload)
    repaired_payload["classification"] = repaired_items
    return repaired_payload, repaired_count

class CleanOutput(BaseModel):
  model_config = ConfigDict(extra="forbid")

  clean_text: list[str]
  normalized_text: list[str]


class ResponseOutput(BaseModel):
  model_config = ConfigDict(extra="forbid")

  response: str


class ClassificationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: ClassificationIntent
    category: ClassificationCategory
    subcategory: ClassificationSubcategory
    confidence: float

    @model_validator(mode="before")
    @classmethod
    def repair_misplaced_category(cls, value: Any) -> Any:
        repaired, _ = repair_classification_payload(value)
        return repaired

    @model_validator(mode="after")
    def validate_hierarchy(self) -> "ClassificationItem":
        if self.category not in INTENT_CATEGORIES.get(self.intent, set()):
            raise ValueError(
                f"category {self.category!r} is not valid for intent {self.intent!r}"
            )

        allowed = allowed_subcategories(self.intent, self.category)
        if (self.subcategory or "") not in allowed:
            raise ValueError(
                f"subcategory {self.subcategory!r} is not valid for "
                f"{self.intent!r}/{self.category!r}; allowed={sorted(allowed)!r}"
            )

        return self

class OpenAICleanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clean_text: list[str]
    normalized_text: list[str]
    classification: list[ClassificationItem]
    is_small_talk: bool
    small_talk_response: str
    calming_response: str
    needs_web_search: bool
    remindPeriod: Optional[str]

    @model_validator(mode="after")
    def validate_response_contract(self) -> "OpenAICleanResponse":
        errors: list[str] = []

        if len(self.normalized_text or []) != len(self.classification or []):
            errors.append(
                "classification length must match normalized_text length "
                f"({len(self.classification or [])} != {len(self.normalized_text or [])})"
            )

        has_reminder = any(item.category in REMINDER_CATEGORIES for item in self.classification or [])
        remind_period = self.remindPeriod.strip() if isinstance(self.remindPeriod, str) else None
        if has_reminder:
            if remind_period and not remind_period.isdigit():
                errors.append("remindPeriod must contain only minutes as digits")
        elif self.remindPeriod is not None:
            errors.append("remindPeriod must be null for non-reminder classifications")

        if self.needs_web_search:
            if not self.classification:
                errors.append("needs_web_search requires at least one classification")
            elif not all(
                item.intent == MainIntentGroup.QUESTION_INTENT.value
                and item.category == QuestionIntent.GENERAL_Q.value
                and item.subcategory == GeneralQSub.NON_MEDICAL.value
                for item in self.classification
            ):
                errors.append(
                    "needs_web_search can only be true for GENERAL_Q/NON_MEDICAL question classifications"
                )

        has_symptom = any(
            item.intent == MainIntentGroup.INFORM_INTENT.value
            and item.category == InformIntent.SYMPTOM_INFORM.value
            for item in self.classification or []
        )
        if has_symptom and not (self.calming_response or "").strip():
            errors.append("calming_response is required for SYMPTOM_INFORM classifications")
        if not has_symptom and (self.calming_response or "").strip():
            errors.append("calming_response must be empty when there is no SYMPTOM_INFORM classification")

        if errors:
            raise ValueError("; ".join(errors))

        return self


def validate_clean_response_payload(payload: Any) -> tuple[OpenAICleanResponse, int]:
    repaired_payload, repaired_count = repair_clean_response_payload(payload)
    try:
        return OpenAICleanResponse.model_validate(repaired_payload), repaired_count
    except ValidationError as exc:
        raise CleanResponseValidationError(str(exc)) from exc

class OpenAIWebSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speakable_text:str

class OpenAIAgreementDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["AGREE", "DISAGREE", "UNCERTAIN"]
