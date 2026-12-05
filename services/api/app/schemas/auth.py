from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=254, description="Work email address")
    password: str = Field(min_length=1, max_length=1024)


class CurrentUserOut(BaseModel):
    employee_id: str
    full_name: str
    email: str
    department_code: str
    role: str
    source_role: str | None
    permissions: list[str]
    session_expires_at: datetime


class SessionOut(BaseModel):
    user: CurrentUserOut
