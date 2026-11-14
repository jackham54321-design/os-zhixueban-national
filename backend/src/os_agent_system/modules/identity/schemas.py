from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

_EMAIL_PATTERN_HOST = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
# 邮箱输入常来自网页复制, 需先剥离全部空白(含全角/不间断空格)与零宽字符。
_EMAIL_INVISIBLE_RE = re.compile(r"[\s\u00a0\u1680\u2000-\u200f\u2028-\u202f\u3000\ufeff]+")


def _normalize_email_value(value: str) -> str:
    """剥离不可见字符并归一为小写; 各认证请求的 email validator 共用。"""
    return _EMAIL_INVISIBLE_RE.sub("", value).lower()


def validate_password_strength_value(value: str) -> str:
    """强密码规则: >=8 位且必含大写/小写/数字/特殊字符。注册与改密共用。"""
    if len(value) < 8:
        raise ValueError("密码长度至少 8 位")
    checks = (
        (r"[A-Z]", "大写字母"),
        (r"[a-z]", "小写字母"),
        (r"[0-9]", "数字"),
        (r"[^A-Za-z0-9]", "特殊字符"),
    )
    missing = [label for pattern, label in checks if not re.search(pattern, value)]
    if missing:
        raise ValueError("密码必须包含" + "、".join(missing))
    return value


class RegisterRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)
    email_code: str = Field(min_length=6, max_length=6)
    password: str = Field(min_length=8, max_length=512)
    course_code: str = Field(default="OS-PILOT", min_length=2, max_length=64)
    student_number: str | None = Field(default=None, max_length=80)
    full_name: str | None = Field(default=None, max_length=120)
    consent_version: str | None = Field(default=None, max_length=80)
    policy_sha256: str | None = Field(default=None, max_length=64)
    accepted: StrictBool | None = None

    @field_validator("student_number", "full_name")
    @classmethod
    def _strip_roster_value(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        return validate_password_strength_value(value)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = _normalize_email_value(value)
        if not _EMAIL_PATTERN_HOST.fullmatch(value):
            raise ValueError("invalid_email")
        return value


class RegisterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: str
    scope_type: str
    scope_id: str | None
    access_token: str
    expires_at: str
    roles: list[str] = Field(default_factory=list)


class StudentRosterBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_number: str = Field(min_length=1, max_length=80)
    full_name: str = Field(min_length=1, max_length=120)

    @field_validator("student_number", "full_name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("required")
        return value


class SendCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = _normalize_email_value(value)
        if not _EMAIL_PATTERN_HOST.fullmatch(value):
            raise ValueError("invalid_email")
        return value


class PasswordResetRequest(SendCodeRequest):
    """Request a reset code without revealing whether the account exists."""


class PasswordResetConfirmRequest(PasswordResetRequest):
    email_code: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=8, max_length=512)

    @field_validator("new_password")
    @classmethod
    def validate_new_password_strength(cls, value: str) -> str:
        return validate_password_strength_value(value)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)
    password: str

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = _normalize_email_value(value)
        if not _EMAIL_PATTERN_HOST.fullmatch(value):
            raise ValueError("invalid_email")
        return value


class LoginRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: str
    access_token: str
    expires_at: str
    roles: list[str] = Field(default_factory=list)


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: str | None
    roles: list[str] = Field(default_factory=list)


class GrantRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)
    role: Literal["teacher", "admin"]
    scope_type: Literal["system", "course"] = "course"
    scope_id: str | None = None

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = _normalize_email_value(value)
        if not _EMAIL_PATTERN_HOST.fullmatch(value):
            raise ValueError("invalid_email")
        return value


class GrantRoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: str
    role: str
    scope_type: str
    scope_id: str | None


type GrantableRole = Literal["student", "teacher", "admin"]

class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=8, max_length=512)

    @field_validator("new_password")
    @classmethod
    def validate_new_password_strength(cls, value: str) -> str:
        return validate_password_strength_value(value)
