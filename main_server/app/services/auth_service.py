import logging

import httpx

from app.core.config import Config


logger = logging.getLogger(__name__)


class AuthService:
    def __init__(
        self,
        refresh_token_url: str | None = None,
        timeout_s: float | None = None,
    ):
        config = Config()
        self.refresh_token_url = refresh_token_url or config.AUTH_REFRESH_TOKEN_URL
        self.timeout_s = timeout_s or config.AUTH_TIMEOUT_S
        self.bypass_token = (config.AUTH_TEST_BYPASS_TOKEN or "").strip()

    async def validate_access_token(self, access_token: str) -> bool:
        if self.bypass_token and access_token == self.bypass_token:
            logger.warning("Auth bypass enabled for configured test token")
            return True

        headers = {"Authorization": f"Bearer {access_token}"}

        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                response = await client.get(self.refresh_token_url, headers=headers)

            response.raise_for_status()

            try:
                payload = response.json()
            except ValueError:
                logger.warning("Auth refresh-token endpoint returned a non-JSON response")
                return False

            if not isinstance(payload, dict):
                logger.warning("Auth refresh-token endpoint returned an unexpected JSON shape")
                return False

            refreshed_token = (
                payload.get("data", {})
                .get("payload", {})
                .get("accessToken")
            )
            if not isinstance(refreshed_token, str) or not refreshed_token.strip():
                logger.warning("Auth refresh-token endpoint returned success without data.payload.accessToken")
                return False

            return True
        except httpx.HTTPStatusError as exc:
            error_messages = None
            error_message = None
            try:
                error_payload = exc.response.json()
                if isinstance(error_payload, dict):
                    error_messages = error_payload.get("messages")
                    error_message = error_payload.get("message")
            except ValueError:
                error_payload = None

            logger.warning(
                "Auth validation failed with status=%s message=%s messages=%s",
                exc.response.status_code,
                error_message,
                error_messages
            )
            return False
        except httpx.RequestError as exc:
            logger.error("Auth service request failed: %s", exc)
            return False
        except Exception:
            logger.exception("Unexpected auth validation failure")
            return False
