# OIDC / SSO (P5)

Contexto supports enterprise login via OpenID Connect (Azure AD–compatible issuers).

## Enable

```bash
OIDC_ENABLED=true
OIDC_ISSUER=https://login.microsoftonline.com/{tenant-id}/v2.0
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
OIDC_REDIRECT_URI=http://localhost:8000/api/auth/oidc/callback
OIDC_DEFAULT_TENANT_ID=1   # optional: auto-join new SSO users to this tenant as member
FRONTEND_BASE_URL=http://localhost:3000
```

## Flow

1. Frontend loads `GET /api/auth/oidc/config` → `{ enabled, login_url }`
2. User opens `/api/auth/oidc/login` → IdP consent
3. IdP redirects to `/api/auth/oidc/callback?code=...&state=...`
4. Backend verifies signed `state` + nonce, validates the ID token signature and claims (`iss`, `aud`, `exp`, `nonce`) using IdP JWKS, then redirects to `{FRONTEND_BASE_URL}/login?code=...` with a short-lived exchange code.
5. Login page posts the exchange code to `POST /api/auth/oidc/exchange`, receives app JWT, stores it, and navigates to dashboard.

## Password self-registration

`POST /api/auth/register` creates a new tenant and makes the registering user its `admin`. It cannot join an existing tenant.

- A `tenant_name` that already exists returns `409` with `{"detail": "Tenant name already exists"}`. No user or membership is created.
- A duplicate email returns `409` with `{"detail": "Email already in use"}`.
- To add a person to an existing tenant, use SSO with `OIDC_DEFAULT_TENANT_ID` or an admin-managed membership. Invitations are not implemented.

## Notes

- New SSO users get a random password hash (password login disabled unless reset).
- Assign `curator` / `admin` via `PATCH /api/tenants/{tenant_id}/members/{user_id}/role` (admin only).
- Issuer must expose `/oauth2/v2.0/authorize` and `/oauth2/v2.0/token` (Azure AD pattern).
- Issuer must expose `/discovery/v2.0/keys` for JWKS signature verification.
