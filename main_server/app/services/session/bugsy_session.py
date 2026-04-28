from dataclasses import dataclass, field
from typing import Any, Optional, List
import time
import json
from app.models.message_model import *
from app.types.output_llm_type import OpenAICleanResponse


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=str)

@dataclass
class BugsySession:
    patientId: str
    sessionId: Optional[str] = None
    currentTranscription: str = ""
    isPreviousRespSpoken: bool = False
    isCalmingRespSopken: bool = False
    patientInfo: Optional[PatientInfo] = None
    connectivityData: ConnectivityData = None
    symptomList: List[str] = field(default_factory=list)
    lastActive: float = field(default_factory=time.time)
    lastTranscription: Optional[str] = None
    lastRequestId: Optional[str] = None
    lastLlmOutput: Optional[OpenAICleanResponse] = None
    lastNormPairs: Optional[List[tuple[Any, str]]] = None
    lastTurnId: Optional[Any] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "patientId": self.patientId,
            "sessionId": self.sessionId,
            "currentTranscription": self.currentTranscription,
            "isPreviousRespSpoken": self.isPreviousRespSpoken,
            "isCalmingRespSopken": self.isCalmingRespSopken,
            "patientInfo": self.patientInfo.model_dump() if self.patientInfo is not None else None,
            "connectivityData": self.connectivityData.model_dump() if self.connectivityData is not None else None,
            "symptomList": self.symptomList,
            "lastActive": self.lastActive,
            "lastTranscription": self.lastTranscription,
            "lastRequestId": self.lastRequestId,
            "lastLlmOutput": self.lastLlmOutput.model_dump() if self.lastLlmOutput is not None else None,
            "lastNormPairs": [list(pair) for pair in self.lastNormPairs] if self.lastNormPairs is not None else None,
            "lastTurnId": self.lastTurnId,
        }

    def to_redis_hash(self) -> dict[str, str]:
        payload = self.to_dict()
        return {
            key: _json_dumps(value)
            for key, value in payload.items()
            if value is not None
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "BugsySession":
        patient_info = payload.get("patientInfo")
        connectivity_data = payload.get("connectivityData")
        last_llm_output = payload.get("lastLlmOutput")
        last_norm_pairs = payload.get("lastNormPairs")
        if last_llm_output is not None:
            if "remindPeriod" not in last_llm_output:
                old_payload = last_llm_output.pop("payload", {}) or {}
                last_llm_output["remindPeriod"] = old_payload.get("remindPeriod")
            remind_period = last_llm_output["remindPeriod"]
            if remind_period is not None:
                last_llm_output["remindPeriod"] = str(remind_period)

        return cls(
            patientId=payload["patientId"],
            sessionId=payload.get("sessionId"),
            currentTranscription=payload.get("currentTranscription", ""),
            isPreviousRespSpoken=payload.get("isPreviousRespSpoken", False),
            isCalmingRespSopken=payload.get("isCalmingRespSopken", False),
            patientInfo=PatientInfo(**patient_info) if patient_info is not None else None,
            connectivityData=ConnectivityData(**connectivity_data) if connectivity_data is not None else None,
            symptomList=payload.get("symptomList", []),
            lastActive=payload.get("lastActive", time.time()),
            lastTranscription=payload.get("lastTranscription"),
            lastRequestId=payload.get("lastRequestId"),
            lastLlmOutput=OpenAICleanResponse(**last_llm_output) if last_llm_output is not None else None,
            lastNormPairs=[tuple(pair) for pair in last_norm_pairs] if last_norm_pairs is not None else None,
            lastTurnId=payload.get("lastTurnId"),
        )

    @classmethod
    def from_redis_hash(cls, payload: dict[str, str]) -> "BugsySession":
        return cls.from_dict({
            key: json.loads(value)
            for key, value in payload.items()
        })
