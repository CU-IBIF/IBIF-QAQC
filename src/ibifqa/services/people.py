"""The people list, which gives Windows accounts names (REC-02), and shared settings."""

from __future__ import annotations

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
