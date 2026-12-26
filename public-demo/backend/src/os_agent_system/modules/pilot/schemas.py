from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ConsentGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent_version: str
    policy_sha256: str
    accepted: Literal[True]
    # Retain the historical field without making age a learning-access gate.
    adult_confirmed: bool = False


class ConsentEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    consent_version: str
    policy_sha256: str
    decision: str
    adult_confirmed: bool
    occurred_at: datetime


class ConsentPolicyRead(BaseModel):
    consent_version: str
    policy_sha256: str
    document: str
    learning_notice: str | None = None


class PilotStatusRead(BaseModel):
    roles: list[str]
    current_consent_granted: bool
    latest_consent_decision: str | None
    deletion_request_status: str | None
    learning_access_allowed: bool | None = None
    roster_required: bool = False
    roster_bound: bool = False


class WithdrawalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delete_data: Literal[True]


class WithdrawalRead(BaseModel):
    consent_decision: str
    deletion_request_id: str
    deletion_request_status: str
