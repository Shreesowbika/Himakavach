from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.registry import DEMO_ID as ID, register
from backend.store import Conflict


def report(app):
    return app.checkin(ID, "POWER is out and my heater is broken.", "event-1")


def test_typed_queue_and_hold(app):
    parent, ngo = app.demo_token("parent"), app.demo_token()
    assert app.request("queue", parent, {})[0] == 403
    before = app.request("queue", ngo, {})[1]["rows"]
    assert len(before) == 50 and before[0]["householdId"] != ID
    result = app.request("checkin", parent, {"text": "Power is out. Heater is broken.", "id": "1"})
    assert result[0] == 200 and result[1]["tier"] == 2
    after = app.request("queue", ngo, {})[1]["rows"]
    assert after[0]["householdId"] == ID
    assert after[0]["evidence"]["power"]["trust"] == "reported_unconfirmed"
    assert all("address" not in h and "wait" not in h for h in after)
    assert [(r["tier"], -r["score"], r["householdId"]) for r in after] == sorted(
        (r["tier"], -r["score"], r["householdId"]) for r in after)
    assert app.checkin(ID, "I am fine", "2")["tier"] == 2
    assert app.get(ID)["stage"] == "family"


def test_noop(app):
    first = report(app)
    assert report(app) == first
    assert app.checkin(ID, "I fell", "event-1") == first
    assert app.checkin(ID, "Power is out and my heater is broken", "new") == first
    with pytest.raises(Conflict):
        app.store.commit({"h:" + ID: dict(first, version=1)})


def test_closure_timeout_and_late_click(app):
    first = app.wait_link(report(app))
    app.callback(first, "handle")
    closure = app.wait_link(app.get(ID))
    assert closure != first
    assert app.request("callback", first, {"action": "ngo"})[0] == 409
    app.advance(21)
    assert app.request("callback", closure, {"action": "resolved"})[0] == 409
    assert app.get(ID)["stage"] == "backup"
    app.advance(21)
    app.tick()
    assert app.get(ID)["stage"] == "ngo"


def test_human_closure(app):
    app.callback(app.wait_link(report(app)), "handle")
    app.callback(app.wait_link(app.get(ID)), "resolved")
    assert app.get(ID)["stage"] == "completed"
    assert app.get(ID)["tier"] == 4


def test_consent(app):
    row = app.get("HH-007")
    assert "backup" not in app.store.get("HH-007", True)
    with pytest.raises(ValueError):
        register(app.store, dict(row, rosterConsent=False), {})
    h = app.get(ID)
    app.store.commit({"h:" + ID: dict(h, ngoShareConsent=False, backupContactConsent=False)})
    link = app.wait_link(report(app))
    assert app.request("callback", link, {"action": "ngo"})[0] == 403
    app.advance(21)
    app.tick()
    assert app.get(ID)["stage"] == "consent required"
    assert app.request("invite", app.demo_token(), {"hid": ID})[0] == 403


@pytest.mark.parametrize("outcome,stage", [("completed", "completed"), ("unreachable", "ngo"), ("escalate", "urgent")])
def test_volunteer(app, outcome, stage):
    app.callback(app.wait_link(report(app)), "ngo")
    link = app.invite(ID)["url"].split("#")[1]
    assert "address" not in app.visit(link)
    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(lambda _: app.request("claim", link, {}), range(2)))
    assert sorted(status for status, _ in claims) == [200, 409]
    token = next(r["token"] for status, r in claims if status == 200)
    card = app.handoff(token)
    assert card["ward"] == "ward-14" and "address" in card
    assert "phone" not in card and "backup" not in card
    assert "Restricted" in app.get(ID)["audit"][-1]["event"]
    app.handoff(token, outcome)
    assert app.get(ID)["stage"] == stage
    assert app.request("card", token, {})[0] == 403
    assert app.request("claim", link, {})[0] == 409


def test_expiry(app):
    link = app.invite("HH-008")["url"].split("#")[1]
    receipt = app.visit(link, True)["token"]
    app.advance(1801)
    app.tick()
    assert app.request("card", receipt, {})[0] == 403
    assert app.get("HH-008")["stage"] == "ngo"


def test_quiet_and_unanswered(app):
    app.advance(43200)
    app.schedule()
    assert app.get(ID)["checkin"] == "pending"
    app.advance(43200)
    app.schedule()
    app.advance(21)
    app.schedule()
    assert app.get(ID)["checkin"] == "unanswered"
    assert app.get(ID)["tier"] == 3
    original = app.get(ID)["score"]
    reply = app.checkin(ID, "I am fine", "later")
    assert reply["tier"] == 3 and reply["score"] == original
