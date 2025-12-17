from dataclasses import dataclass, field
from typing import Optional
import time

@dataclass
class BugsySession:
    patientId: str
    isPreviousRespSpoken: bool = False
    lastActive: float = field(default_factory=time.time)