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
    connectivityData: ConnectivityData = None
    symptomList: List[str] = field(default_factory=list)
    lastActive: float = field(default_factory=time.time)
    # Update only if in these paths
    # -Check connectivity data
    lastTranscription = None
    lastRequestId = None
    lastLlmOutput=None
    lastNormPairs=None
    lastTurnId=None
    