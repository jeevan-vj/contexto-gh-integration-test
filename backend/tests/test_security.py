import pytest
from fastapi import HTTPException

from app.security.guardrails import redact_pii, redact_tenant_leaks
from app.security.tenant import enforce_tenant_access


class TestRedactPII:
    def test_redacts_ssn(self):
        text = "User SSN is 123-45-6789 and should be hidden."
        result = redact_pii(text)
        assert "123-45-6789" not in result
        assert "[REDACTED]" in result

    def test_redacts_credit_card(self):
        text = "Card number: 4111 1111 1111 1111 for payment."
        result = redact_pii(text)
        assert "4111 1111 1111 1111" not in result
        assert "[REDACTED]" in result

    def test_redacts_email(self):
        text = "Contact john.doe@company.com for support."
        result = redact_pii(text)
        assert "john.doe@company.com" not in result
        assert "[REDACTED]" in result

    def test_redacts_multiple_pii(self):
        text = "SSN: 111-22-3333, email: test@test.com, card: 5500 0000 0000 0004"
        result = redact_pii(text)
        assert result.count("[REDACTED]") == 3

    def test_preserves_clean_text(self):
        text = "This is a normal message without any PII."
        result = redact_pii(text)
        assert result == text

    def test_empty_string(self):
        assert redact_pii("") == ""


class TestRedactTenantLeaks:
    def test_redacts_forbidden_tenant_name(self):
        text = "Data from Acme Corp shows increased usage."
        result = redact_tenant_leaks(text, ["Acme Corp", "Other Inc"])
        assert "Acme Corp" not in result
        assert "[REDACTED_TENANT]" in result

    def test_case_insensitive_redaction(self):
        text = "ACME CORP and acme corp both appear here."
        result = redact_tenant_leaks(text, ["Acme Corp"])
        assert "ACME CORP" not in result
        assert "acme corp" not in result
        assert result.count("[REDACTED_TENANT]") == 2

    def test_multiple_forbidden_tenants(self):
        text = "Comparing Acme Corp with Beta Inc results."
        result = redact_tenant_leaks(text, ["Acme Corp", "Beta Inc"])
        assert "Acme Corp" not in result
        assert "Beta Inc" not in result

    def test_empty_forbidden_list(self):
        text = "Any tenant name here."
        result = redact_tenant_leaks(text, [])
        assert result == text

    def test_handles_none_in_list(self):
        text = "Acme Corp mentioned."
        result = redact_tenant_leaks(text, ["Acme Corp", None, ""])
        assert "Acme Corp" not in result

    def test_preserves_allowed_content(self):
        text = "Our internal team discussed the project."
        result = redact_tenant_leaks(text, ["External Corp"])
        assert result == text


class TestEnforceTenantAccess:
    def test_allows_authorized_tenant(self):
        enforce_tenant_access(1, [1, 2, 3])

    def test_denies_unauthorized_tenant(self):
        with pytest.raises(HTTPException) as exc_info:
            enforce_tenant_access(5, [1, 2, 3])
        assert exc_info.value.status_code == 403
        assert "Tenant access denied" in exc_info.value.detail

    def test_empty_authorized_list(self):
        with pytest.raises(HTTPException) as exc_info:
            enforce_tenant_access(1, [])
        assert exc_info.value.status_code == 403

    def test_single_authorized_tenant(self):
        enforce_tenant_access(42, [42])

    def test_denies_zero_tenant_id(self):
        with pytest.raises(HTTPException):
            enforce_tenant_access(0, [1, 2, 3])
