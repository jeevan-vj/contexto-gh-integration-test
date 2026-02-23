from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    tenant_name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TenantOut(BaseModel):
    id: int
    name: str


class ProjectOut(BaseModel):
    id: int
    tenant_id: int
    name: str


class CreateTenantRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class MeResponse(BaseModel):
    id: int
    email: EmailStr
    tenants: list[TenantOut]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    tenant_id: int
    project_id: int | None = None


class Citation(BaseModel):
    source_name: str
    source_type: Literal["document", "video", "email"]
    snippet: str
    source_url: str | None = None
    page: int | None = None
    start_time: float | None = None
    end_time: float | None = None


class SolutionCard(BaseModel):
    answer: str
    confidence: float
    citations: list[Citation]
    used_general_knowledge: bool = False


class IngestionStatusOut(BaseModel):
    job_id: int
    status: str
    source_name: str
    source_type: str


class IngestionJobOut(BaseModel):
    id: int
    tenant_id: int
    project_id: int
    source_type: str
    source_name: str
    source_url: str | None = None
    storage_provider: str | None = "local"
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StreamEvent(BaseModel):
    type: Literal["token", "citation", "done", "error"]
    payload: dict[str, Any]
