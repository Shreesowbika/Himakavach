"""Published non-clinical pilot rules. Lower tier numbers mean higher priority."""
from datetime import datetime, timedelta, timezone
import json
import re

from .registry import DATA

IST = timezone(timedelta(hours=5, minutes=30))
TIPS = json.loads((DATA / "tips.json").read_text())
WEIGHTS = {"Power out": 30, "Broken heating": 25, "Severe supply gap": 20,
           "Limited mobility": 15, "Lives alone": 12, "Unanswered": 10, "Unreliable heating": 8,
           "Age 80+": 5, "Incomplete information": 3}
BLOCKS = {
    "R-SAFE-01": r"\b(?:charcoal|brazier|stove|gas oven|open flame|bonfire)\b",
    "R-SAFE-02": r"\b(?:alcohol|whisk(?:e)?y|rum|brandy)\b",
    "R-SAFE-03": r"\b(?:dose|medicines?|medication|pills?|prescriptions?)\b",
    "R-SAFE-04": r"\b(?:massage|rub|boiling|hot bath|direct heat)\b",
    "R-SAFE-05": r"\b(?:rewire|repair|bypass|seal (?:all )?vents|generator)\b",
}


def is_quiet_hour(now):
    return datetime.fromtimestamp(now, IST).hour not in range(7, 21)


def safety_blocks(text):
    return [rule for rule, pattern in BLOCKS.items() if re.search(pattern, text, re.I)]


def tip_for(h):
    available = [t for t in TIPS if not safety_blocks(t["text"])
                 and (t["requires"] != "power" or h["power"] == "on")
                 and (t["requires"] != "supplies" or h["supplies"] == "adequate")]
    return available[int(h["householdId"][3:]) % len(available)]


def evaluate(h, weather, now):
    warning = weather["warning"]
    active = warning["validUntil"] > now and (
        h["synthetic"] if warning["test"] else not warning["stale"])
    unknown = [k for k in ("power", "heating", "mobility", "supplies") if h[k] == "unknown"]
    gap = h["power"] == "out" or h["heating"] == "broken" or h["supplies"] == "severe"
    vulnerable = h["livesAlone"] or h["mobility"] == "limited"
    forecast = weather["forecast"]
    if h["emergency"] or h.get("urgent"):
        tier, reason = 1, "Urgent distress reported"
    elif gap and active and vulnerable:
        tier, reason = 2, "Cold warning and household risk"
    elif h["checkin"] == "unanswered":
        tier, reason = 3, "Check-in unanswered"
    elif gap or h["heating"] == "unreliable":
        tier, reason = 3, "Household needs a call"
    elif forecast["cold"] and not forecast["stale"]:
        tier, reason = 3, "Cold forecast in the next 24 hours"
    else:
        tier, reason = 4, "Routine monitoring"
    rules = [f"R-P{tier}"]
    if tier > h["tier"]:
        tier = h["tier"]
        reason = h["reason"]
        rules.append("R-HOLD")
    if unknown:
        rules.append("INC")
    flags = [h["power"] == "out", h["heating"] == "broken", h["supplies"] == "severe",
             h["mobility"] == "limited", h["livesAlone"], h["checkin"] == "unanswered" or h.get("missed"),
             h["heating"] == "unreliable", h["ageBand"] == "80+", bool(unknown)]
    factors = {k: w for (k, w), applies in zip(WEIGHTS.items(), flags, strict=True) if applies}
    return dict(tier=tier, reason=reason, rules=rules, unknown=unknown,
                factors=factors, score=sum(factors.values()))


def ranked(households):
    ordered = sorted(households, key=lambda h: (h["tier"], -h["score"], h["householdId"]))
    return [dict(h, rank=i) for i, h in enumerate(ordered, 1)]
