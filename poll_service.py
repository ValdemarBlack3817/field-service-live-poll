from __future__ import annotations

import os
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from field_poll import InfraiError, InfraiRealtime, Photo, PollSession, Vote


class PhotoRequest(BaseModel):
    asset_id: str = Field(min_length=1)
    caption: str = Field(min_length=1, max_length=240)


class SessionRequest(BaseModel):
    work_order_id: str = Field(min_length=1)
    photo: PhotoRequest
    quorum: int = Field(default=2, ge=1, le=20)


class SessionResponse(BaseModel):
    work_order_id: str
    channel: str
    client_token: dict[str, object]
    dispatch_status: Literal["dispatched"]


class VoteRequest(BaseModel):
    technician_id: str = Field(min_length=1)
    photo_asset_id: str = Field(min_length=1)
    safe_to_start: bool
    note: str | None = Field(default=None, max_length=500)


class FollowUp(BaseModel):
    action: Literal["request_supervisor_review"]
    work_order_id: str
    photo_asset_id: str


class PollResult(BaseModel):
    work_order_id: str
    dispatch_status: Literal["dispatched", "ready_for_service", "follow_up_required"]
    votes_received: int
    quorum: int
    follow_up: FollowUp | None


app = FastAPI(title="Field-service live poll")
sessions: dict[str, PollSession] = {}


def realtime_client() -> InfraiRealtime:
    api_key = os.environ.get("INFRAI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="INFRAI_API_KEY is required")
    return InfraiRealtime(api_key)


def map_infrai_error(exc: InfraiError) -> HTTPException:
    status = exc.status_code if 400 <= exc.status_code < 500 else 502
    return HTTPException(status_code=status, detail={"code": exc.code, "error": exc.detail})


@app.post("/sessions", response_model=SessionResponse, status_code=201)
def create_session(request: SessionRequest) -> SessionResponse:
    if request.work_order_id in sessions:
        raise HTTPException(status_code=409, detail="work order already has a poll")
    channel = f"field-service.{request.work_order_id}"
    client = realtime_client()
    try:
        client.create_channel(channel, f"session:{request.work_order_id}:channel")
        token = client.issue_token(
            client_id=f"work-order:{request.work_order_id}",
            channel=channel,
            idempotency_key=f"session:{request.work_order_id}:token",
        )
    except InfraiError as exc:
        raise map_infrai_error(exc) from exc
    finally:
        client.close()

    sessions[request.work_order_id] = PollSession(
        work_order_id=request.work_order_id,
        photo=Photo(**request.photo.model_dump()),
        quorum=request.quorum,
    )
    return SessionResponse(
        work_order_id=request.work_order_id,
        channel=channel,
        client_token=token,
        dispatch_status="dispatched",
    )


@app.post("/sessions/{work_order_id}/votes", response_model=PollResult)
def submit_vote(work_order_id: str, request: VoteRequest) -> PollResult:
    session = sessions.get(work_order_id)
    if session is None:
        raise HTTPException(status_code=404, detail="poll session not found")
    try:
        session.record(Vote(**request.model_dump()))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    result = session.result()
    channel = f"field-service.{work_order_id}"
    client = realtime_client()
    try:
        vote_number = len(session.votes)
        client.publish(
            channel=channel,
            event="poll.vote.accepted",
            data={
                "work_order_id": work_order_id,
                "technician_id": request.technician_id,
                "votes_received": vote_number,
            },
            account_id=work_order_id,
            idempotency_key=f"vote:{work_order_id}:{request.technician_id}",
        )
        client.publish(
            channel=channel,
            event="poll.result.updated",
            data=result,
            account_id=work_order_id,
            idempotency_key=f"result:{work_order_id}:{vote_number}",
        )
    except InfraiError as exc:
        raise map_infrai_error(exc) from exc
    finally:
        client.close()
    return PollResult.model_validate(result)
