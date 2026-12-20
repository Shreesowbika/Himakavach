"""Shared typed intake and deterministic queue, independent of the delivery transport."""
import time
from . import weather
from .extract import extract
from .registry import seed
from .rules import evaluate, is_quiet_hour, ranked, tip_for
from .store import Conflict


class Problem(Exception):
    def __init__(self, status, message, code="invalid"):
        self.status = status
        self.body = {"status": code, "message": message}
        super().__init__(message)


def late():
    return Problem(409, "Already escalated to the next contact.", "too_late")


def audit(h, now, event):
    h["audit"] = (h["audit"] + [{"at": now, "event": event}])[-40:]


def regrade(h, feed, now, dispatch=True):
    old = h["tier"]
    h.update(evaluate(h, feed, now))
    if dispatch and h["tier"] < old and h["tier"] <= 2:
        h.update(cycle=h["cycle"] + 1, stage="urgent" if h["tier"] == 1 else "starting",
                 wait=None, claim=None, pending=True)
        audit(h, now, "Escalation opened")
    elif h["tier"] == 3 and h["stage"] in ("watch", "completed"):
        h["stage"] = "call"


class Service:
    def __init__(self, store, secret, *, clock=time.time, model=None, cloud=None, timeout=20):
        self.store, self.secret, self.clock = store, secret, clock
        self.model, self.cloud, self.timeout = model, cloud, timeout

    @property
    def now(self):
        return int(self.clock())

    def get(self, hid):
        h = self.store.get("h:" + hid)
        if not h or not h["rosterConsent"]:
            raise Problem(404, "Household unavailable.")
        return h

    def bootstrap(self):
        seed(self.store)
        previous = self.store.get("weather")
        if not previous:
            self.store.commit({"weather": weather.offline(self.now)})
        elif previous["warning"]["test"] and previous["warning"]["validUntil"] <= self.now:
            self.store.commit({"weather": dict(weather.offline(self.now), version=previous["version"])})
        feed = self.store.get("weather")
        for h in self.store.list("h:"):
            if "score" not in h:
                # Historical demo cases are already in the queue. Don't send seed notifications.
                regrade(h, feed, self.now, dispatch=False)
                if h["tier"] == 2:
                    h["stage"] = "ngo" if h["ngoShareConsent"] else "consent required"
                self.store.commit({"h:" + h["householdId"]: h})

    def refresh(self, fetch=weather.download):
        old = self.store.get("weather")
        feed = weather.collect(self.now, old, fetch)
        self.store.commit({"weather": feed})
        if old["fingerprint"] != feed["fingerprint"]:
            for profile in self.store.list("h:"):
                self.update(profile["householdId"], lambda h: None)
        return feed

    def update(self, hid, change, extra=None):
        for _ in range(5):
            h = self.get(hid)
            before = dict(h)
            change(h)
            regrade(h, self.store.get("weather"), self.now)
            if before == h:
                if h.get("pending"):
                    self.dispatch(h)
                return self.get(hid)
            try:
                self.store.commit({"h:" + hid: h, **(extra or {})})
            except Conflict:
                continue
            if h.get("pending"):
                current = self.get(hid)
                if current.get("pending"):
                    self.dispatch(current)
            return self.get(hid)
        raise Problem(409, "Another update arrived. Refresh and retry.")

    def checkin(self, hid, text, request_id):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
            raise Problem(400, "Enter a message of up to 1,000 characters.")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 96:
            raise Problem(400, "A request ID is required.")
        key = "req:" + weather.digest(hid + ":" + request_id)
        if self.store.get(key):
            return self.get(hid)
        report = extract(text, self.model)

        def apply(h):
            if self.store.get(key):
                return
            changed = h["checkin"] != "answered"
            evidence = dict(h["evidence"])
            for field, fact in report["evidence"].items():
                if h[field] == "broken" and fact["value"] == "unreliable":
                    continue
                changed |= evidence.get(field) != fact
                h[field], evidence[field] = fact["value"], fact
            risks = sorted(set(h["emergency"] + report["emergency"]))
            if changed or risks != h["emergency"] or report["dropped"] != h["dropped"]:
                h.update(evidence=evidence, emergency=risks, dropped=report["dropped"],
                         extractor=report["extractor"], checkin="answered", receivedAt=self.now)
                audit(h, self.now, "Check-in received")

        result = self.update(hid, apply, {key: {"ttl": self.now + 86400}})
        if not self.store.get(key):
            try:
                self.store.commit({key: {"ttl": self.now + 86400}})
            except Conflict:
                pass
        return result

    def queue(self):
        return ranked([h for h in self.store.list("h:") if h["rosterConsent"] and "score" in h])

    def schedule(self):
        forecast = self.store.get("weather")["forecast"]
        for row in self.store.list("h:"):
            if not row.get("rosterConsent"):
                continue
            hid = row["householdId"]
            if row.get("outcomePending"):
                self.send_outcome(row)
                row = self.get(hid)
            if row.get("pending"):
                self.dispatch(row)
            if row.get("stage") == "claimed" and row["claim"]["expires"] <= self.now:
                self.release(row)
            if row.get("checkin") == "sent" and self.now >= row["sentAt"] + self.timeout:
                def missed(h):
                    if h["checkin"] == "sent":
                        h.update(checkin="unanswered", missed=True)
                        audit(h, self.now, "Check-in unanswered")
                self.update(hid, missed)
            if is_quiet_hour(self.now) or row["tier"] < 3:
                continue
            h = self.get(hid)
            if h["tier"] < 3:
                continue
            send_check = h["checkin"] == "pending"
            send_tip = forecast["cold"] and not forecast["stale"] and not h["tipSentAt"]
            if not (send_check or send_tip):
                continue
            if send_check:
                h.update(checkin="sent", sentAt=self.now)
                audit(h, self.now, "Scheduled check-in")
            if send_tip:
                tip = tip_for(h)
                h.update(tipSentAt=self.now, tip=tip)
                audit(h, self.now, "Preparation tip sent")
            # Reserve the one-shot slots before publishing. Only the winning writer can send.
            try:
                self.store.commit({"h:" + hid: h})
            except Conflict:
                continue
            if send_check:
                self.notify("parent", h, "Please check in.", self.parent_link(hid))
            if send_tip:
                self.notify("parent", h, tip["text"])
