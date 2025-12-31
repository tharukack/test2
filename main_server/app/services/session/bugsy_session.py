from dataclasses import dataclass, field
from typing import Optional
import time
from typing import List
from app.models.message_model import *

@dataclass
class BugsySession:
    patientId: str
    currentTranscription: str =""
    isPreviousRespSpoken: bool = False
    isCalmingRespSopken:bool = False
    patientInfo:PatientInfo = None
    symptomList: List[str] = field(default_factory=list)
    lastActive: float = field(default_factory=time.time)
    