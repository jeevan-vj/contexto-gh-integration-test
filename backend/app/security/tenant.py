from fastapi import HTTPException, status


def enforce_tenant_access(requested_tenant_id: int, authorized_tenant_ids: list[int]) -> None:
    if requested_tenant_id not in authorized_tenant_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant access denied")


def resolve_tenant_project(
    principal: dict,
    tenant_id_header: int | None,
    project_id_header: int | None,
) -> tuple[int, int | None]:
    """Resolve tenant/project from API key scope or required headers."""
    if principal.get("auth_type") == "api_key":
        tenant_id = principal["api_key_tenant_id"]
        key_project_id = principal.get("api_key_project_id")

        if tenant_id_header is not None and tenant_id_header != tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant mismatch for API key scope",
            )

        if key_project_id is not None:
            if project_id_header is not None and project_id_header != key_project_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Project mismatch for API key scope",
                )
            return tenant_id, key_project_id

        return tenant_id, project_id_header

    if tenant_id_header is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Contexto-Tenant-Id header is required for JWT access",
        )
    enforce_tenant_access(tenant_id_header, principal["tenant_ids"])
    return tenant_id_header, project_id_header
