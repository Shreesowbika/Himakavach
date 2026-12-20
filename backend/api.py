"""Token-scoped API shared by HTTP API Gateway and the loopback demo."""
import secrets

from . import registry
from .extract import grounded
from .flow import Flow, resolve
from .rules import WEIGHTS, tip_for, is_quiet_hour
from .security import sign, verify
from .service import Problem, audit, regrade
from .store import Conflict

GUIDANCE = "Contact local emergency services now for immediate danger. Do not wait for a reply here."
FAMILY_FIELDS = ("householdId", "ward", "tier", "stage", "reason", "evidence", "emergency",
                 "checkin", "receivedAt", "ngoShareConsent", "audit", "synthetic", "outcome")


def subset(h, fields):
    return {k: h[k] for k in fields if k in h}


class App(Flow):
    def invite(self, hid):
        h = self.get(hid)
        if not h["ngoShareConsent"]:
            raise Problem(403, "NGO sharing consent required.")
        if h["stage"] not in ("ngo", "urgent"):
            raise Problem(409, "This visit is not available.")
        expiry = self.now + 900
        token = sign(f"visit:{hid}:{h['cycle']}", expiry, self.secret)
        return {"url": "index.html#" + token, "expires": expiry}

    def visit(self, token, claim=False):
        hid, cycle = self.scope(token, "visit").split(":")
        h = self.get(hid)
        if not h["ngoShareConsent"] or str(h["cycle"]) != cycle or h["stage"] not in ("ngo", "urgent"):
            raise Problem(409, "This visit has been claimed or is no longer available.")
        summary = subset(h, ("householdId", "ward", "tier", "reason", "synthetic"))
        if not claim:
            return summary
        nonce = secrets.token_hex(16)
        expires = self.now + 1800
        h.update(claim={"id": nonce, "expires": expires}, stage="claimed", cycle=h["cycle"] + 1)
        audit(h, self.now, "Volunteer claimed visit")
        self.store.commit({"h:" + hid: h})
        return {"token": sign(f"claim:{hid}:{nonce}", expires, self.secret)}

    def handoff(self, token, outcome=None):
        hid, nonce = self.scope(token, "claim").split(":")
        h = self.get(hid)
        claim = h.get("claim")
        if (not h["ngoShareConsent"] or not claim or claim["id"] != nonce
                or claim["expires"] <= self.now or h["stage"] != "claimed"):
            raise Problem(403, "Handoff has ended.")
        if outcome is None:
            card = subset(h, ("householdId", "ward", "tier", "reason", "evidence", "emergency", "synthetic", "factors"))
            private = self.store.get(hid, True)
            card.update(subset(private, ("name", "age", "address", "access")), expires=claim["expires"],
                        checks=["Confirm contact, power, heating and essential supplies.", tip_for(h)["text"]],
                        avoid="Do not attempt repairs, recommend medication or use open flames.")
            audit(h, self.now, "Restricted handoff viewed")
            self.store.commit({"h:" + hid: h})
            return card
        if outcome not in ("completed", "unreachable", "escalate"):
            raise Problem(400, "Choose a visit outcome.")
        h.update(outcome=outcome, claim=None)
        if outcome == "completed":
            resolve(h, self.now)
        elif outcome == "unreachable":
            h.update(stage="ngo", checkin="unanswered", missed=True)
        else:
            h.update(stage="urgent", urgent=True, pending=True)
        audit(h, self.now, "Visit " + outcome)
        regrade(h, self.store.get("weather"), self.now)
        h["outcomePending"] = True
        self.store.commit({"h:" + hid: h})
        current = self.get(hid)
        if current.get("pending"):
            self.dispatch(current)
        self.send_outcome(self.get(hid))
        return {"status": outcome}

    def send_outcome(self, h):
        if h.get("outcomePending") and (h["tier"] == 1 or not is_quiet_hour(self.now)):
            self.notify("family", h, "Visit outcome — " + h["outcome"])
            h["outcomePending"] = False
            self.store.commit({"h:" + h["householdId"]: h})

    def demo_token(self, role="ngo"):
        if role not in ("ngo", "family", "parent"):
            raise Problem(400, "Unknown demo role.")
        return sign(role + ":" + registry.DEMO_ID, self.now + 86400, self.secret)

    def handle(self, route, token, data):
        if not isinstance(data, dict):
            raise Problem(400, "Expected a JSON object.")
        valid, subject = verify(token, self.secret, self.now)
        if not valid:
            raise Problem(403, "This link is invalid or expired.")
        role, hid = subject.split(":", 1)
        self.tick()
        if route == "preview":
            return self.visit(token)
        if route == "claim":
            return self.visit(token, True)
        if route == "card":
            return self.handoff(token)
        if route == "outcome":
            return self.handoff(token, data.get("outcome", ""))
        if route == "callback":
            return self.callback(token, data.get("action"))
        if route == "family" and role in ("family", "wait", "ngo"):
            h = self.waiting(token)[0] if role == "wait" else self.get(hid)
            response = subset(h, FAMILY_FIELDS)
            if h.get("wait") and (role in ("ngo", "wait") or not h["stage"].startswith("backup")):
                response.update(action=self.wait_link(h), expires=h["wait"]["expires"])
            return response
        if role in ("parent", "ngo"):
            if route in ("parent", "checkin"):
                h = self.get(hid) if route == "parent" else self.checkin(hid, data.get("text"), data.get("id"))
                return dict(subset(h, FAMILY_FIELDS[:-2]), synthetic=h["synthetic"], tip=h.get("tip"),
                            guidance=GUIDANCE if h["tier"] == 1 else None)
            if route.startswith("voice/") and self.cloud and self.cloud.voice_enabled:
                return self.cloud.voice(self, route, hid, data)
        if role == "ngo":
            if route == "queue":
                feed = self.store.get("weather")
                example = {"field": "power", "quote": "power is out", "text": "My heater is broken."}
                return {"rows": [subset(h, FAMILY_FIELDS + ("rank", "factors", "score", "rules", "unknown",
                        "dropped", "extractor", "ageBand", "heating", "power", "supplies", "mobility",
                        "livesAlone", "version")) for h in self.queue()],
                        "weather": dict(feed, forecast={k: v for k, v in feed["forecast"].items() if k != "hourly"}),
                        "weights": WEIGHTS, "example": dict(example, dropped=not grounded(example["quote"], example["text"]))}
            if route == "invite":
                return self.invite(str(data.get("hid")))
        raise Problem(403, "This link does not allow that action.")

    def request(self, route, token, data):
        try:
            body = self.handle(route, token, data)
            return 200, dict(body, now=self.now, mode="AWS" if self.cloud else "Local demo",
                             voice=bool(self.cloud and self.cloud.voice_enabled))
        except Problem as exc:
            return exc.status, exc.body
        except Conflict:
            return 409, {"status": "conflict", "message": "Another responder updated this case. Refresh to continue."}
