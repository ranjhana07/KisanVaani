"""Who is using the app, and what each role may see in the UI (brief, Product 3).

- farmer: their own profile and the questions of theirs that were sent to an expert;
- field_officer: the farmers of their own district (no phone numbers) and the escalated
  questions of those farmers, or assigned to them;
- expert: only the escalated questions assigned to them.

Login is a stand-in, as /ask's farmer_id / staff_id already are: the data pack has no passwords,
so a person picks their role and enters their ID from farmers.csv / staff.csv (README assumption).
The ID is checked against the database and must match the role. Nothing here calls an LLM, and
no name or ID is logged.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from kisanvaani.config import get_settings
from kisanvaani.db import connect

log = logging.getLogger(__name__)

ROLES = ("farmer", "field_officer", "expert")
TICKET_FIELDS = ("ticket_id", "created_at", "status", "farmer_id", "language", "question", "agent", "reason",
                 "domain", "assigned_role", "assigned_to", "evidence")


class NotFound(Exception):
    """No such person with that role."""


def profile(role: str, user_id: str) -> dict[str, Any]:
    """The logged-in person: {role, id, name, district, ...}. Raises NotFound."""
    user_id = user_id.strip().upper()
    with connect() as conn, conn.cursor() as cur:
        if role == "farmer":
            cur.execute("SELECT farmer_id, name, state, district, village, preferred_language, crops, phone "
                        "FROM kv.farmers WHERE farmer_id = %s", (user_id,))
            row = cur.fetchone()
            if not row:
                raise NotFound
            fid, name, state, district, village, lang, crops, phone = row
            return {"role": role, "id": fid, "name": name, "state": state, "district": district,  # own profile only
                    "village": village, "language": lang, "crops": (crops or "").split("|"), "phone": phone}
        cur.execute("SELECT staff_id, name, role, state, district, domains, languages "
                    "FROM kv.staff WHERE staff_id = %s", (user_id,))
        row = cur.fetchone()
    if not row or row[2] != role:
        raise NotFound
    sid, name, srole, state, district, domains, langs = row
    langs = [x for x in (langs or "").split("|") if x]
    return {"role": srole, "id": sid, "name": name, "state": state, "district": district,
            "domains": [x for x in (domains or "").split("|") if x], "languages": langs,
            "language": langs[0] if langs else "en"}


def district_farmers(staff_id: str) -> list[dict[str, Any]]:
    """A field officer's own district's farmers (no phone numbers). Raises NotFound for anyone else."""
    me = profile("field_officer", staff_id)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT farmer_id, name, village, preferred_language, land_acres, crops FROM kv.farmers "
                    "WHERE district = %s ORDER BY farmer_id", (me["district"],))
        return [{"farmer_id": f, "name": n, "village": v, "language": lg, "land_acres": float(a) if a is not None else None,
                 "crops": (c or "").replace("|", ", ")} for f, n, v, lg, a, c in cur.fetchall()]


def _all_tickets() -> list[dict[str, Any]]:
    path = get_settings().escalations_path
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        out.append({k: rec.get(k) for k in TICKET_FIELDS})
    return out


def tickets(role: str, user_id: str) -> list[dict[str, Any]]:
    """The escalated questions this person may see, newest first. Raises NotFound."""
    me = profile(role, user_id)
    every = _all_tickets()
    if role == "farmer":
        mine = [t for t in every if t["farmer_id"] == me["id"]]
    elif role == "expert":
        mine = [t for t in every if t["assigned_to"] == me["id"]]
    else:  # field officer: assigned to them, or asked by a farmer of their district
        district = {f["farmer_id"] for f in district_farmers(me["id"])}
        mine = [t for t in every if t["assigned_to"] == me["id"] or t["farmer_id"] in district]
    return sorted(mine, key=lambda t: t["created_at"] or "", reverse=True)
