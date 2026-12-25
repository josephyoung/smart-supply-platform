"""Argon2id work is bounded per process and runs in synchronous FastAPI endpoints."""

from threading import BoundedSemaphore

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

# 64 MiB per verification. Do not multiply each worker's threads by the CPU count.
_hashes = PasswordHash((Argon2Hasher(parallelism=1),))
_slots = BoundedSemaphore(2)


def hash_password(value: str) -> str:
    with _slots:
        return _hashes.hash(value)


def verify(value: str, stored: str | None) -> tuple[bool, str | None]:
    with _slots:
        if stored is None:
            _hashes.hash(value)
            return False, None
        return _hashes.verify_and_update(value, stored)
