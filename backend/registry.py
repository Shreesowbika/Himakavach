"""Synthetic pilot registry. Contact information belongs only in the private store."""
import json
import re
from pathlib import Path

DATA = Path(__file__).parent
WARDS = json.loads((DATA / "wards.json").read_text())
PILOT = WARDS["ward-14"]
DEMO_ID = "HH-014"


def register(store, profile, contact):
    if profile.get("rosterConsent") is not True:
        raise ValueError("Roster consent required")
    hid = profile["householdId"]
    if not re.fullmatch(r"HH-[0-9]{3,8}", hid) or profile["ward"] not in WARDS:
        raise ValueError("Unknown ward or household")
    allowed = {"ageBand": {"60–69", "70–79", "80+"}, "mobility": {"limited", "independent", "unknown"},
               "heating": {"working", "unreliable", "broken", "unknown"},
               "power": {"on", "out", "unknown"}, "supplies": {"adequate", "severe", "unknown"}}
    if any(profile.get(k) not in values for k, values in allowed.items()):
        raise ValueError("Invalid roster attributes")
    flags = ("livesAlone", "rosterConsent", "ngoShareConsent", "backupContactConsent", "synthetic")
    if any(type(profile.get(k)) is not bool for k in flags):
        raise ValueError("Explicit flags required")
    public = {k: profile[k] for k in ("householdId", "ward", *flags, *allowed)}
    public.update(stage="watch", tier=4, checkin="pending", tipSentAt=None,
                  evidence={}, dropped=[], emergency=[], audit=[], cycle=0)
    restricted = {k: contact[k] for k in ("name", "phone", "address", "access", "age")}
    if public["backupContactConsent"] and contact.get("backup"):
        restricted["backup"] = contact["backup"]
    store.commit({"h:" + hid: public}, {hid: restricted})


def seed(store):
    for i in range(1, 51):
        hid = f"HH-{i:03}"
        if store.get("h:" + hid):
            continue
        register(store, dict(
            householdId=hid, ward=f"ward-{10 + (i - 1) % 5 + 1}", ageBand=["60–69", "70–79", "80+"][i % 3],
            livesAlone=i % 2 == 0, mobility="limited" if i % 4 == 0 or i == 14 else "independent",
            heating="broken" if i % 8 == 0 else "unreliable" if i % 5 == 0 else "working",
            power="out" if i in (6, 22) else "unknown" if i % 9 == 0 else "on",
            supplies="severe" if i == 26 else "adequate", synthetic=True,
            rosterConsent=True, ngoShareConsent=i % 13 != 0, backupContactConsent=i % 7 != 0 or i == 14),
            dict(name="Amma" if i == 14 else f"Resident {i:02}", phone="DEMO", backup="Demo backup",
                 age=60 + (i % 3) * 10 + i % 10, address=f"{i} Example Lane, Shimla (fictional)",
                 access="Knock at the front door. Wait for permission to enter."))
