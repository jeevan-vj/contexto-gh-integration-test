from fastapi import HTTPException, status


def enforce_tenant_access(requested_tenant_id: int, authorized_tenant_ids: list[int]) -> None:
    if requested_tenant_id not in authorized_tenant_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant access denied")
