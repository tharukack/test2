from pydantic import BaseModel
from typing import Literal, Optional
from dataclasses import dataclass, field
from datetime import date
import time

class CleanOutput(BaseModel):
  clean_text: list[str]
  normalized_text: list[str]


class ResponseOutput(BaseModel):
  response: str


class ClassificationItem(BaseModel):
    intent: str
    category: str
    subcategory: str
    confidence: float

class OpenAICleanResponse(BaseModel):
    clean_text: list[str]
    normalized_text: list[str]
    classification: list[ClassificationItem]
    is_small_talk: bool
    small_talk_response: str
    calming_response: str
    needs_web_search: bool
    remindPeriod: Optional[str]

class OpenAIWebSearchResponse(BaseModel):
    speakable_text:str

class OpenAIAgreementDecision(BaseModel):
    decision: Literal["AGREE", "DISAGREE", "UNCERTAIN"]
