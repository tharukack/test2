from typing import Literal, Optional

from pydantic import BaseModel, Field


class VoiceFeedAudioData(BaseModel):
    chunkIndex: int = Field(ge=0)
    isFinal: bool


class VoiceFeedMessage(BaseModel):
    type: Literal["process_voice_feed"]
    requestId: str = Field(min_length=1)
    voiceFeedId: str = Field(min_length=1)
    timestamp: Optional[int] = None
    data: VoiceFeedAudioData

