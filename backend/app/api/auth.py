import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.config import get_settings
from app.logging import get_logger
from app.models.db import Tenant, User, user_tenants
from app.models.schemas import (
    AuthResponse,
    LoginRequest,
    MeResponse,
    OidcConfigOut,
    OidcExchangeRequest,
    RegisterRequest,
    TenantOut,
)
from app.security.auth import create_access_token, hash_password, verify_password
from app.security.membership import load_tenant_roles, membership_role_for_new_tenant
from app.security.oidc import (
    build_authorize_url,
    create_oidc_exchange_code,
    create_oidc_state,
    decode_oidc_exchange_code,
    decode_oidc_state,
    fetch_oidc_token,
    parse_id_token_email,
)
from app.security.rbac import ROLE_MEMBER


router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = get_logger(__name__)


@router.post("/register", response_model=AuthResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    logger.info("register_attempt", email=payload.email, tenant_name=payload.tenant_name)
    existing_user = db.scalar(select(User).where(User.email == payload.email))
    if existing_user:
        logger.warning("register_conflict", email=payload.email)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already in use")

    existing_tenant = db.scalar(select(Tenant).where(Tenant.name == payload.tenant_name))
    if existing_tenant is not None:
        logger.warning("register_tenant_conflict", tenant_name=payload.tenant_name)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tenant name already exists")

    tenant = Tenant(name=payload.tenant_name)
    db.add(tenant)
    db.flush()

    user = User(email=payload.email, hashed_password=hash_password(payload.password))
    user.tenants.append(tenant)
    db.add(user)
    db.flush()
    db.execute(
        update(user_tenants)
        .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
        .values(role=membership_role_for_new_tenant(is_new_tenant=True))
    )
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

    tenant_roles = load_tenant_roles(db, user.id)
    logger.info("me_response", user_id=user.id, tenant_count=len(user.tenants))
    return MeResponse(
        id=user.id,
        email=user.email,
        tenants=[
            TenantOut(id=t.id, name=t.name, role=tenant_roles.get(t.id, ROLE_MEMBER))
            for t in user.tenants
        ],
        tenant_roles=tenant_roles,
    )


@router.get("/oidc/config", response_model=OidcConfigOut)
def oidc_config() -> OidcConfigOut:
    settings = get_settings()
    if not settings.oidc_enabled or not settings.oidc_issuer or not settings.oidc_client_id:
        return OidcConfigOut(enabled=False)
    return OidcConfigOut(enabled=True, login_url="/api/auth/oidc/login")


@router.get("/oidc/login")
def oidc_login() -> RedirectResponse:
    settings = get_settings()
    if not settings.oidc_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="OIDC not enabled")
    nonce = secrets.token_urlsafe(16)
    state = create_oidc_state(nonce=nonce)
    url = build_authorize_url(
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        redirect_uri=settings.oidc_redirect_uri,
        state=state,
        nonce=nonce,
        scopes=settings.oidc_scopes,
    )
    return RedirectResponse(url)


@router.get("/oidc/callback")
def oidc_callback(
    code: str,
    state: str,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    try:
        state_payload = decode_oidc_state(state)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OIDC state")

    tokens = fetch_oidc_token(
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret,
        redirect_uri=settings.oidc_redirect_uri,
        code=code,
    )
    try:
        email = parse_id_token_email(
            id_token=tokens["id_token"],
            issuer=settings.oidc_issuer,
            audience=settings.oidc_client_id,
            nonce=state_payload["nonce"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OIDC id_token") from exc
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, hashed_password=hash_password(secrets.token_urlsafe(32)))
        db.add(user)
        db.flush()
        if settings.oidc_default_tenant_id:
            tenant = db.get(Tenant, settings.oidc_default_tenant_id)
            if tenant:
                user.tenants.append(tenant)
                db.flush()
                db.execute(
                    update(user_tenants)
                    .where(user_tenants.c.user_id == user.id, user_tenants.c.tenant_id == tenant.id)
                    .values(role=ROLE_MEMBER)
                )
        db.commit()
        db.refresh(user)
    else:
        db.refresh(user)

    exchange_code = create_oidc_exchange_code(
        user_id=user.id,
        email=user.email,
        tenant_ids=[t.id for t in user.tenants],
    )
    redirect = f"{settings.frontend_base_url.rstrip('/')}/login?code={exchange_code}"
    return RedirectResponse(redirect)


@router.post("/oidc/exchange", response_model=AuthResponse)
def oidc_exchange(payload: OidcExchangeRequest) -> AuthResponse:
    try:
        claims = decode_oidc_exchange_code(payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OIDC exchange code") from exc

    token = create_access_token(
        subject=claims["email"],
        user_id=claims["user_id"],
        tenant_ids=claims["tenant_ids"],
    )
    return AuthResponse(access_token=token)
