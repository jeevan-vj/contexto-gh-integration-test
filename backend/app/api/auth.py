from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.models.db import Tenant, User
from app.models.schemas import AuthResponse, LoginRequest, MeResponse, RegisterRequest, TenantOut
from app.security.auth import create_access_token, hash_password, verify_password


router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = get_logger(__name__)


@router.post("/register", response_model=AuthResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    logger.info("register_attempt", email=payload.email, tenant_name=payload.tenant_name)
    existing_user = db.scalar(select(User).where(User.email == payload.email))
    if existing_user:
        logger.warning("register_conflict", email=payload.email)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already in use")

    tenant = db.scalar(select(Tenant).where(Tenant.name == payload.tenant_name))
    if tenant is None:
        tenant = Tenant(name=payload.tenant_name)
        db.add(tenant)
        db.flush()

    user = User(email=payload.email, hashed_password=hash_password(payload.password))
    user.tenants.append(tenant)
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info("user_registered", user_id=user.id, email=user.email, tenant_ids=[t.id for t in user.tenants])

    token = create_access_token(subject=user.email, user_id=user.id, tenant_ids=[t.id for t in user.tenants])
    return AuthResponse(access_token=token)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    logger.info("login_attempt", email=payload.email)
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("login_failed", email=payload.email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    token = create_access_token(subject=user.email, user_id=user.id, tenant_ids=[t.id for t in user.tenants])
    logger.info("login_success", user_id=user.id, tenant_ids=[t.id for t in user.tenants])
    return AuthResponse(access_token=token)


@router.get("/me", response_model=MeResponse)
def me(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> MeResponse:
    logger.info("me_request", user_id=current_user["id"])
    user = db.scalar(select(User).where(User.id == current_user["id"]))
    if user is None:
        logger.warning("me_user_not_found", user_id=current_user["id"])
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    logger.info("me_response", user_id=user.id, tenant_count=len(user.tenants))
    return MeResponse(id=user.id, email=user.email, tenants=[TenantOut(id=t.id, name=t.name) for t in user.tenants])
