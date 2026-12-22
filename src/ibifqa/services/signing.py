"""Roles and signatures (REC-03, REC-11, REC-12).

A signature is a record of its own. It names one revision of another record by
its hash, so any later change leaves that record unsigned.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from ibifqa.services.schedule import RuleError
from ibifqa.store.records import Reader, Record, Writer

ROLES = ("Operator", "Reviewer", "Approver")
MIN_LENGTH = 8


def role(person: Record | None) -> str:
    """Return a person's role; everyone on the list is at least an operator."""
    if person is None or not person.data.get("active", True):
        return "None"
    return str(person.data.get("role") or ROLES[0])


def approvers(reader: Reader) -> list[Record]:
    """Return the people who may sign."""
    return [p for p in reader.all("person") if role(p) == "Approver"]


def _me(writer: Reader, account: str) -> Record | None:
    return writer.get("person", account.lower())


def set_role(writer: Writer, person: Record, new: str) -> Record:
    """Change a role. Once there is an approver, only approvers can do this."""
    if new not in ROLES:
        raise RuleError(f"{new!r} is not a role.")
    listed = approvers(writer)
    if listed and role(_me(writer, writer.actor.account)) != "Approver":
        raise RuleError("Only an approver can change roles.")
    if new != "Approver" and [p.id for p in listed] == [person.id]:
        raise RuleError("Name another approver first.")
    data = {**person.data, "role": new}
    return writer.put("person", person.id, data, base=person.revision, reason=f"role: {new}")


def _digest(passphrase: str, salt: bytes) -> str:
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def has_passphrase(reader: Reader, account: str) -> bool:
    """Whether a person has set the passphrase they sign with."""
    person = _me(reader, account)
    return person is not None and bool(person.data.get("passphrase"))


def set_passphrase(writer: Writer, new: str, old: str = "") -> Record:
    """Set one's own signing passphrase, from one's own Windows account."""
    person = _me(writer, writer.actor.account)
    if person is None:
        raise RuleError("You are not on the people list.")
    if len(new) < MIN_LENGTH:
        raise RuleError(f"Use at least {MIN_LENGTH} characters.")
    if person.data.get("passphrase") and not _matches(person, old):
        raise RuleError("The present passphrase is not right.")
    salt = os.urandom(16)
    data = {**person.data, "passphrase": {"salt": salt.hex(), "hash": _digest(new, salt)}}
    return writer.put(
        "person", person.id, data, base=person.revision, reason="signing passphrase set"
    )


def reset_passphrase(writer: Writer, person: Record) -> Record:
    """Remove a forgotten passphrase; its owner then sets a new one."""
    if role(_me(writer, writer.actor.account)) != "Approver" or person.id == (
        writer.actor.account.lower()
    ):
        raise RuleError("Another approver has to do this.")
    data = {**person.data, "passphrase": None}
    return writer.put("person", person.id, data, base=person.revision, reason="passphrase reset")


def _matches(person: Record, passphrase: str) -> bool:
    known = person.data["passphrase"]
    return hmac.compare_digest(known["hash"], _digest(passphrase, bytes.fromhex(known["salt"])))


def made_by_me(reader: Reader, record: Record, account: str) -> bool:
    """Whether this account wrote any revision of a record."""
    return any(r.account == account for r in reader.history(record.kind, record.id))


def sign(
    writer: Writer,
    record: Record,
    changes: dict[str, Any],
    meaning: str,
    passphrase: str,
    *,
    own: bool = False,
    decision_only: bool = False,
) -> Record:
    """Change a record and sign the result, both or neither.

    ``own`` says that the approver knows they are signing their own work; such a
    signature is marked (REC-12). ``decision_only`` is for records that hold nothing
    but the decision itself, where there is no work of one's own to judge.
    """
    account = writer.actor.account
    person = _me(writer, account)
    if person is None or role(person) != "Approver":
        raise RuleError("Only a listed approver can sign.")
    if not person.data.get("passphrase"):
        raise RuleError("Set your signing passphrase on the Settings page first.")
    if not _matches(person, passphrase):
        raise RuleError("The passphrase is not right.")
    mine = not decision_only and made_by_me(writer, record, account)
    if mine and not own:
        raise RuleError(
            "You made this yourself. Ask the other approver, "
            "or confirm that you sign your own work."
        )
    signed = writer.put(
        record.kind, record.id, {**record.data, **changes}, base=record.revision, reason=meaning
    )
    data = {
        "kind": signed.kind,
        "id": signed.id,
        "revision": signed.revision,
        "hash": signed.hash,
        "meaning": meaning,
        "own": mine,
    }
    writer.put("signature", _key(signed), data, base=0)
    return signed


def _key(record: Record) -> str:
    return f"{record.kind}/{record.id}/{record.revision}"


def signature(reader: Reader, record: Record) -> Record | None:
    """Return the signature under exactly this revision, or None."""
    found = reader.get("signature", _key(record))
    return found if found is not None and found.data["hash"] == record.hash else None


def describe(reader: Reader, record: Record) -> str:
    """Say in words whether a record is signed."""
    found = signature(reader, record)
    if found is not None:
        own = ", their own work" if found.data["own"] else ""
        return f"Signed by {found.person} on {found.at[:10]}{own}: {found.data['meaning']}"
    for revision in range(record.revision - 1, 0, -1):
        if reader.get("signature", f"{record.kind}/{record.id}/{revision}"):
            return "Signature no longer valid: changed since it was signed"
    return "Not signed"


def own_work(reader: Reader, since: str) -> list[Record]:
    """Return signatures under the signer's own work, for the review."""
    return [s for s in reader.all("signature") if s.data["own"] and s.at >= since]
