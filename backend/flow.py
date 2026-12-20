"""Bounded escalation. Local timers and Step Functions use the same transitions."""
from botocore.exceptions import ClientError

from .rules import is_quiet_hour
from .security import sign, verify
from .service import Service, Problem, audit, late, regrade
from .store import Conflict
from .weather import digest


def resolve(h, now):
    if h["heating"] in ("broken", "unreliable"):
        h["heating"] = "working"
    if h["power"] == "out":
        h["power"] = "on"
    if h["supplies"] == "severe":
        h["supplies"] = "adequate"
    h.update(tier=4, stage="completed", claim=None, wait=None, pending=False, cycle=h["cycle"] + 1,
             urgent=False, emergency=[],
             checkin="answered", evidence={}, dropped=[])
    audit(h, now, "Human confirmed issues resolved")


class Flow(Service):
    def parent_link(self, hid):
        return "parent.html#" + sign("parent:" + hid, self.now + 86400, self.secret)

    def notify(self, audience, h, message, link=None):
        if audience == "backup" and not h["backupContactConsent"]:
            return
        if audience == "ngo" and not h["ngoShareConsent"]:
            return
        if self.cloud:
            self.cloud.notify(audience, h["householdId"], message, link)

    def dispatch(self, h):
        if h["tier"] != 1 and is_quiet_hour(self.now):
            return
        hid = h["householdId"]
        if h["tier"] == 1:
            for role in ("family", "backup", "ngo"):
                self.notify(role, h, "Urgent report. Contact the household and local emergency services now.")
            audit(h, self.now, "Urgent alert to consented contacts")
        elif self.cloud:
            self.cloud.start(hid, h["cycle"], self.timeout)
        else:
            self.transition(hid, h["cycle"], "family")
            return
        h["pending"] = False
        try:
            self.store.commit({"h:" + hid: h})
        except Conflict:
            # The state machine may already have installed its wait.
            if self.get(hid).get("pending"):
                raise

    def transition(self, hid, cycle, step, token=None, expected=None):
        h = self.get(hid)
        if expected is not None and h.get("wait") != expected:
            raise late()
        if cycle != h["cycle"] or h["stage"] in ("completed", "claimed"):
            if token:
                self.cloud.complete(token, "stop")
            return
        if step == "backup" and not h["backupContactConsent"]:
            if token:
                self.cloud.complete(token, "ngo")
                return
            step = "ngo"
        h.update(pending=False, wait=None)
        if step == "ngo":
            h["stage"] = "ngo" if h["ngoShareConsent"] else "consent required"
            audit(h, self.now, "NGO visit requested" if h["ngoShareConsent"] else "NGO sharing blocked")
            self.store.commit({"h:" + hid: h})
            if not is_quiet_hour(self.now):
                self.notify("ngo", h, "Visit requested.")
            return
        if step == "resolved":
            resolve(h, self.now)
            regrade(h, self.store.get("weather"), self.now)
            self.store.commit({"h:" + hid: h})
            return
        if step not in ("family", "closure", "backup", "backupClosure"):
            raise Problem(400, "Unknown workflow step.")
        eid = digest(f"{hid}:{cycle}:{step}")
        exp = self.now + self.timeout
        h.update(stage=step, wait={"id": eid, "expires": exp})
        audit(h, self.now, "Waiting for " + step)
        private = {"hid": hid, "cycle": cycle, "step": step, "token": token, "ttl": exp + 86400}
        try:
            self.store.commit({"h:" + hid: h}, {"wait:" + eid: private})
        except Conflict:
            existing = self.store.get("wait:" + eid, True)
            if not existing or existing["token"] != token:
                raise
        if not is_quiet_hour(self.now):
            self.notify("backup" if step.startswith("backup") else "family", h,
                        "Please review the household update.", "priya.html#" + self.wait_link(h))

    def wait_link(self, h):
        wait = h["wait"]
        return sign("wait:" + wait["id"], wait["expires"] + 3600, self.secret)

    def scope(self, token, role):
        valid, subject = verify(token, self.secret, self.now)
        if not valid or not subject.startswith(role + ":"):
            raise Problem(403, "This link is invalid or expired.")
        return subject.split(":", 1)[1]

    def waiting(self, link):
        eid = self.scope(link, "wait")
        record = self.store.get("wait:" + eid, True)
        if not record:
            raise late()
        h = self.get(record["hid"])
        if (not h.get("wait") or h["wait"]["id"] != eid or h["wait"]["expires"] <= self.now
                or (record["step"].startswith("backup") and not h["backupContactConsent"])):
            raise late()
        return h, record

    def callback(self, link, action):
        h, wait = self.waiting(link)
        step = wait["step"]
        closing = step in ("closure", "backupClosure")
        if action not in ("ngo", "resolved" if closing else "handle"):
            raise Problem(400, "Action unavailable for this step.")
        if action == "ngo" and not h["ngoShareConsent"]:
            raise Problem(403, "NGO sharing consent required.")
        if self.cloud:
            try:
                self.cloud.complete(wait["token"], action)
            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code in ("TaskTimedOut", "TaskDoesNotExist"):
                    raise late() from exc
                if code == "InvalidToken":
                    raise Problem(400, "Invalid callback.") from exc
                raise
        else:
            next_step = "backupClosure" if step == "backup" else "closure"
            self.transition(h["householdId"], h["cycle"], next_step if action == "handle" else action,
                            expected=h["wait"])
        return {"status": "accepted"}

    def tick(self):
        if self.cloud:
            return
        for h in self.store.list("h:"):
            if h.get("pending") and not is_quiet_hour(self.now):
                self.dispatch(h)
            if h.get("wait") and h["wait"]["expires"] <= self.now:
                step = "ngo" if h["stage"].startswith("backup") else "backup"
                self.transition(h["householdId"], h["cycle"], step, expected=h["wait"])
            if h.get("claim") and h["claim"]["expires"] <= self.now:
                self.release(h)

    def release(self, h):
        h.update(claim=None, stage="ngo" if h["ngoShareConsent"] else "consent required")
        audit(h, self.now, "Claim expired")
        self.store.commit({"h:" + h["householdId"]: h})
