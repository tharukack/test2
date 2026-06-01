from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, Union
import time
import uuid
from enum import Enum

class MessageType(str, Enum):

    #Requests
    PROCESS_QUERY = "process_query",
    ACK_BUGSY_SPEAKING = "ack_state_bugsy_speaking_response",
    ACK_USER_SPEAKING = "ack_state_user_speaking",
    PROCESS_AUDIO = "process_audio",
    ACK_BUGSY_STOPPED = "ack_state_stop_bugsy",
    PROCESS_AUDIO_AGREEMENT = "process_audio_agreement",
    PROCESS_PATIENT_INFO = "process_patient_info",
    PROCESS_CONNECTIVITY_DATA = "process_connectivity_data",
    ADD_TO_HISTORY = "add_to_history",
    SYNC_TRANSCRIPTION = "sync_transcription"
    #Response
    STATUS = "status",
    REQUEST_PATIENT_INFO = "request_patient_info",
    PROCESS_QUERY_STREAM = "process_query_stream",
    PROCESS_MANUAL_REC = "process_manual_rec",
    PROCESS_STICKER_ORDER = "process_sticker_order",
    PROCESS_SHOW_HEART = "process_show_heart",
    PROCESS_WEB_FILLER = "process_web_filler",
    PROCESS_END_TALK = "process_end_talk",
    PROCESS_FALSE_SPEECH = "process_false_speech",
    PROCESS_AGREEMENT = "process_agreement",
    PROCESS_CONNECTIVITY_FILLER = "process_connectivity_filler",
    PROCESS_OPEN_DIALER = "process_open_dialer",
    PROCESS_CONNECT_HUMAN = "process_connect_human",
    PROCESS_RECONNECT_REMINDER = "process_reconnect_reminder",
    PROCESS_SYNC_TRANSCRIPTION = "process_sync_transcription"

class TranscriptionData(BaseModel):
    transcription: str
class AudioData(BaseModel):
    isFinal: bool
    chunkIndex: int
class AudioDataAgreement(BaseModel):
    isFinal: bool
    chunkIndex: int
    questionAsked: str
class WelcomeData(BaseModel):
    message: str

class StreamData(BaseModel):
    chunk:str
    isFinal:bool
class ManualRecordingData(BaseModel):
    message: str
    symptoms:list[str]

class WebSearchFiller(BaseModel):
    message:str

class AgreementData(BaseModel):
    message:str

class ConnectivityFiller(BaseModel):
    message:str

class HistoryMessageData(BaseModel):
    message: str

class SyncTranscriptionMessage(BaseModel):
    id: str
    role: str
    text: str
    timestamp: str

class SyncTranscriptionData(BaseModel):
    messages: list[SyncTranscriptionMessage]

class DialerTypeData(BaseModel):
    message: str
class ConnectToHumanData(BaseModel):
    isCommand: bool

class ReconnectReminderData(BaseModel):
    remindPeriod: Optional[str] = None
    responseText: Optional[str] = None
    cancel: Optional[bool] = False

class PatientInfo(BaseModel):
    firstName: Optional[str] = ""
    lastName: Optional[str] = ""
    preferredName: Optional[str] = ""
    dob: Optional[str] = ""
    enrollmentEndDate: Optional[str] = ""
    todaysDate: Optional[str] = ""
    remainingMonitoringPeriod: Optional[int] = 0
    referringDoctorName: Optional[str] = ""
    referringDoctorClinicName: Optional[str] = ""
    referringDoctorClinicMobile: Optional[str] = ""
    mobileOs:Optional[str] = ""
    appVersion:Optional[str] = ""
    mobileOsVersion:Optional[str] = ""

class ConnectivityData(BaseModel):
    isBluetoothConnected:bool = False
    isInternetConnected: bool = False
    isLeadsConnected: bool = False 
    isBugDeviceConnected: bool = False

class WSMessage(BaseModel):
    """Base message structure for all WebSocket communication"""
    type: MessageType = Field(..., description="process_query")
    requestId: Optional[str] = Field(...,description="uuid")
    patientId: Optional[str] = None
    deviceId: Optional[str] = None
    timestamp: int = Field(default_factory=lambda: int(time.time() * 1000))
    data: Optional[
        Union[
            TranscriptionData,
            AudioData,
            AudioDataAgreement,
            PatientInfo,
            ConnectivityData,
            HistoryMessageData,
            SyncTranscriptionData,
            Dict[str, Any],   # fallback for untyped payloads
        ]
    ] = None

class WSResponse(BaseModel):
    """Base message structure for all WebSocket responses"""
    type: MessageType = Field(..., description="process_query")
    requestId: Optional[str] = Field(...,description="uuid")
    timestamp: int = Field(default_factory=lambda: int(time.time() * 1000))
    data: Optional[
        Union[
            WelcomeData,
            ManualRecordingData,
            WebSearchFiller,
            AgreementData,
            ConnectivityFiller,
            DialerTypeData,
            ConnectToHumanData,
            ReconnectReminderData,
            SyncTranscriptionData,
            Dict[str, Any],   # fallback for untyped payloads
        ]
    ] = None

class WSResponseStream(BaseModel):
    """Sreaming Response"""
    type: MessageType = MessageType.PROCESS_QUERY_STREAM
    requestId: Optional[str] = Field(...,description="uuid")
    timestamp: int = int(time.time() * 1000)
    data: StreamData

class WSResponseStreamFinal(BaseModel):
    """Sreaming Response End"""
    type: MessageType = MessageType.PROCESS_QUERY_STREAM
    requestId: Optional[str] = Field(...,description="uuid")
    timestamp: int = int(time.time() * 1000)
    data: StreamData = StreamData(
        chunk="",
        isFinal=True
    )


# === Example Usage ===
# from app.models.message import WSMessage
#
# msg = WSMessage(
#     type="response",
#     action="PROCESS_QUERY",
#     device_id="DVC123",
#     data={"intent": "START_RECORDING", "response": "Starting..."},
#     meta={"processing_time_ms": 15}
# )
# print(msg.model_dump_json(indent=2))
