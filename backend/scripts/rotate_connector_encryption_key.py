"""Rotate connector credential encryption without exposing decrypted values."""

from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.db import ConnectorInstance


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def main() -> None:
    database_url = _required_env("DATABASE_URL")
    old_fernet = Fernet(_required_env("OLD_CONNECTOR_ENCRYPTION_KEY").encode())
    new_fernet = Fernet(_required_env("NEW_CONNECTOR_ENCRYPTION_KEY").encode())
    rotated = 0

    with Session(create_engine(database_url, future=True)) as session:
        instances = session.scalars(select(ConnectorInstance)).all()
        for instance in instances:
            encrypted = instance.auth_data_encrypted.encode()
            try:
                new_fernet.decrypt(encrypted)
                continue
            except InvalidToken:
                pass

            try:
                plaintext = old_fernet.decrypt(encrypted)
            except InvalidToken as exc:
                raise RuntimeError(
                    f"Connector instance {instance.id} cannot be decrypted with the old or new key"
                ) from exc

            instance.auth_data_encrypted = new_fernet.encrypt(plaintext).decode()
            rotated += 1

        session.commit()

    print(f"Rotated {rotated} connector credential record(s).")


if __name__ == "__main__":
    main()
