from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx


DispatchStatus = Literal["dispatched", "ready_for_service", "follow_up_required"]


class InfraiError(Exception):
    def __init__(self, code: str, detail: dict[str, Any], status_code: int) -> None:
        super().__init__(detail.get("message", code))
        self.code = code
        self.detail = detail
        self.status_code = status_code


class InfraiTransportError(Exception):
    pass


class InfraiRealtime:
    base_url = "https://api.infrai.cc"

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10.0,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        for attempt in range(4):
            try:
                response = self._client.request(
                    method=method,
                    url=path,
                    json=payload,
                    headers={"Idempotency-Key": idempotency_key},
                )
            except httpx.HTTPError as exc:
                raise InfraiTransportError(str(exc)) from exc

            try:
                envelope = response.json()
            except ValueError as exc:
                raise InfraiTransportError("Infrai returned a non-JSON response") from exc

            if response.status_code == 429 and attempt < 3:
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after is not None else 0.25 * (2**attempt)
                time.sleep(delay)
                continue

            if not envelope.get("ok"):
                error = envelope.get("error") or {}
                raise InfraiError(
                    code=str(error.get("code", "unknown")),
                    detail=error,
                    status_code=response.status_code,
                )
            if response.status_code >= 500:
                raise InfraiTransportError(f"Infrai transport status {response.status_code}")
            return dict(envelope.get("data") or {})

        raise InfraiTransportError("Infrai rate-limit retry budget exhausted")

    def create_channel(self, channel: str, idempotency_key: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/realtime/channel/create",
            payload={"channel": channel, "type": "presence"},
            idempotency_key=idempotency_key,
        )

    def issue_token(self, client_id: str, channel: str, idempotency_key: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/realtime/token/issue",
            payload={
                "client_id": client_id,
                "channels": [channel],
                "capabilities": ["subscribe", "presence"],
                "ttl_seconds": 3600,
            },
            idempotency_key=idempotency_key,
        )

    def publish(
        self,
        channel: str,
        event: str,
        data: dict[str, Any],
        account_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/realtime/publish",
            payload={"channel": channel, "event": event, "data": data, "account_id": account_id},
            idempotency_key=idempotency_key,
        )


@dataclass(frozen=True)
class Photo:
    asset_id: str
    caption: str


@dataclass(frozen=True)
class Vote:
    technician_id: str
    photo_asset_id: str
    safe_to_start: bool
    note: str | None = None


@dataclass
class PollSession:
    work_order_id: str
    photo: Photo
    quorum: int
    dispatch_status: DispatchStatus = "dispatched"
    votes: dict[str, Vote] = field(default_factory=dict)

    def record(self, vote: Vote) -> None:
        if vote.photo_asset_id != self.photo.asset_id:
            raise ValueError("vote does not refer to this work-order photo")
        if self.dispatch_status != "dispatched":
            raise ValueError("poll is already closed")
        self.votes[vote.technician_id] = vote
        if len(self.votes) >= self.quorum:
            has_safety_objection = any(not item.safe_to_start for item in self.votes.values())
            self.dispatch_status = "follow_up_required" if has_safety_objection else "ready_for_service"

    def result(self) -> dict[str, Any]:
        follow_up = None
        if self.dispatch_status == "follow_up_required":
            follow_up = {
                "action": "request_supervisor_review",
                "work_order_id": self.work_order_id,
                "photo_asset_id": self.photo.asset_id,
            }
        return {
            "work_order_id": self.work_order_id,
            "dispatch_status": self.dispatch_status,
            "votes_received": len(self.votes),
            "quorum": self.quorum,
            "follow_up": follow_up,
        }
