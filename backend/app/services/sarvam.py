"""Phones buyers through Sarvam (https://docs.sarvam.ai/voice-agents).

Sarvam runs the conversation and posts the result to /webhooks/voice. It offers no way to end a
call from outside, so the two minutes are a setting of the agent there (docs/sarvam_setup.md).
services/call_lock.py stops all calls if one ever runs over.
"""

import logging
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from app.config import Settings
from app.services.voice import (
    OPENING,
    CallResult,
    Dialing,
    VoiceError,
    VoiceProvider,
    script_values,
)

log = logging.getLogger("arq.worker")
API = "https://apps.sarvam.ai/api/"
MINUTE, HALF_MINUTE = Decimal("3.50"), Decimal("0.20")  # the agent and the phone line, without GST
OPENING_HINDI = (
    "नमस्ते। यह कॉल एक AI असिस्टेंट कर रहा है, {seller} की ओर से। क्या अभी 30 सेकंड बात हो सकती है?"
)
# Where a call from a stranger is best started in Hindi. The assistant follows the buyer's language
HINDI_STATES = {
    "bihar", "chandigarh", "chhattisgarh", "delhi", "gujarat", "haryana", "himachal pradesh",
    "jharkhand", "madhya pradesh", "maharashtra", "rajasthan", "uttar pradesh", "uttarakhand",
}  # fmt: skip


class SarvamVoice(VoiceProvider):
    name = "sarvam"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._workspace = (settings.sarvam_org_id, settings.sarvam_workspace_id)
        self._http = httpx.AsyncClient(
            base_url=API,
            headers={"X-API-Key": settings.sarvam_api_key},
            timeout=15,
            transport=transport,
        )

    async def close(self) -> None:
        await self._http.aclose()

    def cost(self, seconds: int) -> Decimal:
        """Every started minute and half minute counts in full."""
        return math.ceil(seconds / 60) * MINUTE + math.ceil(seconds / 30) * HALF_MINUTE

    async def place_call(
        self, to_phone: str, script_id: str, metadata: dict[str, Any]
    ) -> CallResult | Dialing:
        s, values = self._settings, script_values(metadata)
        hindi = (metadata.get("state") or "").strip().casefold() in HINDI_STATES
        opening = (OPENING_HINDI if hindi else OPENING).replace("{seller}", values["seller"])
        org, workspace = self._workspace
        try:
            response = await self._http.post(
                f"outbounds/v1/orgs/{org}/workspaces/{workspace}/outbounds",
                json={
                    "app_config": {
                        "app_id": s.sarvam_agent_id,
                        "app_version": s.sarvam_agent_version,
                        "connection_config": {
                            "connection_id": s.sarvam_connection_id,
                            "agent_phone_number": s.sarvam_phone_number,
                        },
                        "agent_variables": {
                            "seller_name": values["seller"],
                            "product": values["product"],
                        },
                        "app_overrides": {
                            "initial_bot_message": opening,
                            "initial_language_name": "Hindi" if hindi else "English",
                        },
                    },
                    "user_config": {"user_phone_number": to_phone},
                    "webhook_config": {"url": metadata["report_url"]},
                },
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            log.warning("Sarvam could not be reached")
            return CallResult("failed")
        except httpx.HTTPError as exc:
            log.warning("No answer from Sarvam: %s", type(exc).__name__)
            return Dialing()  # the phone may be ringing
        if response.is_success:
            try:
                return Dialing(str(response.json()["attempt_id"]))
            except (ValueError, KeyError, TypeError):
                return Dialing()
        log.error("Sarvam refused a call: status %s", response.status_code)
        if response.status_code >= 500:
            return Dialing()
        # Too many at once is not a mistake in the setup; anything else would hit every lead
        return CallResult("failed", refused=response.status_code != 429)

    async def _get(self, path: str, **params) -> dict:
        try:
            response = await self._http.get(f"analytics/v1/{path}", params=params)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise VoiceError(f"status {exc.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as exc:
            raise VoiceError(type(exc).__name__) from None
        if not isinstance(data, dict):
            raise VoiceError("unexpected answer")
        return data

    async def _attempts(self, start: datetime) -> list[dict]:
        page = await self._get(
            f"{'/'.join(self._workspace)}/{self._settings.sarvam_agent_id}/attempts",
            start_datetime=start.isoformat(),
            end_datetime=datetime.now(UTC).isoformat(),
            limit=1000,
        )
        items = page.get("items")
        return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []

    async def check(self) -> None:
        """VoiceError if the key or one of the IDs is wrong. Calls nobody."""
        await self._attempts(datetime.now(UTC) - timedelta(hours=1))

    async def look_up(self, call_id: str, started_at: datetime) -> CallResult | None:
        for attempt in await self._attempts(started_at - timedelta(minutes=2)):
            if attempt.get("attempt_id") != call_id:
                continue
            report = {
                "attempt_id": call_id,
                "status": attempt.get("connectivity_status"),
                "failure_reason": attempt.get("failure_reason"),
                "duration": attempt.get("duration_in_seconds"),
                "final_agent_variables": attempt.get("agent_variables"),
            }
            if report["status"] == "connected":
                if not attempt.get("end_datetime"):
                    return None  # still talking
                agent, interaction = self._settings.sarvam_agent_id, attempt.get("interaction_id")
                said = await self._get(
                    f"{'/'.join(self._workspace)}/{agent}/transcripts/{interaction}"
                )
                report["interaction_transcript"] = [
                    {"role": turn.get("role"), "en_text": turn.get("content", "")}
                    for turn in said.get("messages") or ()
                    if isinstance(turn, dict)
                ]
            return self.read_report(report)
        return None
