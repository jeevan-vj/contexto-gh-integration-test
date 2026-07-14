"""TDD: structured ContextoError (P2)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import ContextoError, contexto_error_handler, error_response


class TestContextoError:
    def test_error_response_shape(self):
        body = error_response("TENANT_FORBIDDEN", "Access denied", 403)
        assert body["error"]["code"] == "TENANT_FORBIDDEN"
        assert body["error"]["message"] == "Access denied"

    def test_exception_carries_status(self):
        err = ContextoError("RATE_LIMITED", "Too many requests", status_code=429)
        assert err.status_code == 429
        assert err.code == "RATE_LIMITED"


class TestContextoErrorHandler:
    def test_handler_returns_json(self):
        app = FastAPI()
        app.add_exception_handler(ContextoError, contexto_error_handler)

        @app.get("/boom")
        def boom():
            raise ContextoError("TEST_CODE", "boom", status_code=418)

        client = TestClient(app)
        response = client.get("/boom")
        assert response.status_code == 418
        assert response.json()["error"]["code"] == "TEST_CODE"
