"""The people list, which gives Windows accounts names (REC-02), and shared settings."""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from ibifqa.services.schedule import RuleError
from ibifqa.shared.identity import Actor, account_name, computer_name
from ibifqa.store.records import Reader, Record, Writer


def me(reader: Reader) -> Actor | None:
    """Return the person signed in to this computer, or None if not on the list."""
    account = account_name()
    person = reader.get("person", account.lower())
    if person is None or not person.data.get("active", True):
        return None
    return Actor(str(person.data["name"]), account, computer_name())


def add_me(writer: Writer, name: str) -> Record:
    """Put the signed-in account on the list under a name."""
    return add_person(writer, account_name(), name)


def add_person(writer: Writer, account: str, name: str) -> Record:
    """Put an account on the list, or give it another name."""
    account, name = account.strip(), name.strip()
    if not account or not name:
        raise RuleError("Give the account and the person's name.")
    existing = writer.get("person", account.lower())
    data = {
        **(existing.data if existing else {}),
        "account": account,
        "name": name,
        "active": True,
    }
    return writer.put(
        "person",
        account.lower(),
        data,
        base=existing.revision if existing else 0,
        reason="name changed" if existing else "",
    )


def setting(reader: Reader, name: str, default: Any = None) -> Any:
    """Return a setting that everyone shares."""
    record = reader.get("setting", name)
    return default if record is None else record.data["value"]


def set_setting(writer: Writer, name: str, value: Any, reason: str) -> Record:
    """Change a shared setting; the history keeps the old value."""
    record = writer.get("setting", name)
    base = record.revision if record else 0
    return writer.put("setting", name, {"value": value}, base=base, reason=reason)


PASSWORD = "settings_password"


def _digest(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def has_password(reader: Reader) -> bool:
    """Whether the Settings page asks for a password (SHR-10)."""
    return bool(setting(reader, PASSWORD))


def check_password(reader: Reader, password: str) -> bool:
    """Whether this is the password of the Settings page."""
    known = setting(reader, PASSWORD)
    if not known:
        return True
    return hmac.compare_digest(known["hash"], _digest(password, bytes.fromhex(known["salt"])))


def set_password(writer: Writer, password: str) -> Record:
    """Set the password of the Settings page, or remove it with an empty one.

    It guards against changes by mistake. Whoever can write to the data folder
    can get around it (RK-14).
    """
    if password and len(password) < 8:
        raise RuleError("Use at least 8 characters.")
    salt = os.urandom(16)
    value = {"salt": salt.hex(), "hash": _digest(password, salt)} if password else None
    return set_setting(writer, PASSWORD, value, "set" if password else "removed")
