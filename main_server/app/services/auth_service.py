"""First-party authentication and patient access verification."""

from datetime import date
import hmac
import logging
import re
from urllib.parse import quote

import httpx

from app.core.config import Config


logger = logging.getLogger(__name__)
PATIENT_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


def object_field(parent, key):
    value = parent.get(key)
    return value if isinstance(value, dict) else {}


class AuthService:
    def __init__(self, refresh_token_url: str | None = None, timeout_s: float | None = None):
        config = Config()
        self.refresh_token_url = refresh_token_url or config.AUTH_REFRESH_TOKEN_URL
        self.patient_details_url = config.AUTH_PATIENT_DETAILS_URL
        self.timeout_s = timeout_s or config.AUTH_TIMEOUT_S
        self.bypass_token = (config.AUTH_TEST_BYPASS_TOKEN or "").strip().encode()

    async def refresh(self, client: httpx.AsyncClient, token: str) -> str | None:
        response = await client.get(self.refresh_token_url, headers={"Authorization": "Bearer " + token})
        response.raise_for_status()
        refreshed = response.json()["data"]["payload"]["accessToken"]
        return refreshed if isinstance(refreshed, str) and refreshed.strip() else None

    def is_test_bypass_token(self, access_token: str) -> bool:
        return bool(self.bypass_token) and hmac.compare_digest(access_token.encode(), self.bypass_token)

    async def validate_access_token(self, access_token: str) -> bool:
        if self.is_test_bypass_token(access_token):
            logger.warning("Auth bypass enabled for configured test token")
            return True
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                return bool(await self.refresh(client, access_token))
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return False

    async def authorized_patient_context(self, token: str, patient_id: str) -> dict | None:
        if not isinstance(patient_id, str) or PATIENT_ID.fullmatch(patient_id) is None:
            return None
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s, trust_env=False) as client:
                refreshed = await self.refresh(client, token)
                if not refreshed:
                    return None
                url = self.patient_details_url.rstrip("/") + "/" + quote(patient_id, safe="")
                response = await client.get(url, headers={"Authorization": "Bearer " + refreshed})
                response.raise_for_status()
                body = response.json()
                profile = body["data"]["payload"]
                if body.get("success") is not True or profile["id"] != patient_id:
                    return None
                preferred = profile.get("preferredName")
                engagement = object_field(profile, "latestEngagement")
                end = engagement.get("endDate")
                try:
                    end = date.fromisoformat(end[:10]).isoformat() if isinstance(end, str) else None
                except ValueError:
                    end = None
                doctor = object_field(object_field(engagement, "doctor"), "clinicUser")
                clinic = object_field(doctor, "clinic")
                doctor_name = " ".join(
                    value.strip() for key in ("title", "firstName", "lastName")
                    if isinstance(value := doctor.get(key), str) and value.strip()
                )
                extras = {
                    "first_name": profile.get("firstName"),
                    "last_name": profile.get("lastName"),
                    "date_of_birth": profile.get("dateOfBirth"),
                    "referring_doctor_name": doctor_name,
                    "clinic_phone": object_field(clinic, "mainContact").get("phone"),
                }
                return {
                    **{key: value for key, value in extras.items() if isinstance(value, str) and value.strip()},
                    "preferred_name": preferred.strip() if isinstance(preferred, str)
                    and re.fullmatch(r"[^\x00-\x1f<>]{1,80}", preferred.strip()) else None,
                    "monitoring_end_date": end,
                }
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.info("Voice patient verification failed kind=%s", type(exc).__name__)
            return None
