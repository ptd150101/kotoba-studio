"""Local Hugging Face credentials; never persist tokens in SQLite or return them to clients."""
from __future__ import annotations

import os
import keyring

SERVICE = 'kotoba-studio'
ACCOUNT = 'huggingface-token'


def get_token() -> str | None:
    try:
        saved = keyring.get_password(SERVICE, ACCOUNT)
    except keyring.errors.KeyringError:
        saved = None
    return saved or os.environ.get('HF_TOKEN') or None


def save_token(token: str) -> None:
    keyring.set_password(SERVICE, ACCOUNT, token)


def clear_token() -> None:
    keyring.delete_password(SERVICE, ACCOUNT)
