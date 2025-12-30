from dataclasses import dataclass, field
from typing import Optional
import time
from typing import List

@dataclass
class BugsySession:
    patientId: str
    currentTranscription: str =""
    isPreviousRespSpoken: bool = False
    isCalmingRespSopken:bool = False
    symptomList: List[str] = field(default_factory=list)
    lastActive: float = field(default_factory=time.time)
    