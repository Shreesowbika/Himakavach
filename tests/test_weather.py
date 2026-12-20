import json
from backend.weather import FIELDS, FORECAST, collect, offline, warnings
from backend.registry import DEMO_ID as ID

RSS = b"""<rss xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2"><channel><item>
<title>Cold Day for SHIMLA</title><cap:status>Actual</cap:status>
<cap:expires>2027-04-20T12:00:00+05:30</cap:expires></item></channel></rss>"""


def fetch(url):
    if url == FORECAST:
        return json.dumps({"hourly": {k: [2.5] * 24 for k in FIELDS}})
    return RSS


def test_filter():
    now = 1800010000
    assert list(warnings(RSS, now))
    for source, dest in [(b"Cold Day", b"Rain"), (b"SHIMLA", b"Delhi"),
                         (b"Actual", b"Test"), (b"2027", b"2020")]:
        assert not list(warnings(RSS.replace(source, dest), now))
    assert offline(now)["warning"]["test"]


def test_only_trusted_cap_links_are_followed():
    now = 1800010000
    url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    listing = f"<rss><item><title>Shimla cold wave</title><link>{url}</link></item></rss>"
    assert list(warnings(listing, now, fetch_detail=lambda _: RSS))
    bad = listing.replace("cap-sources.s3.amazonaws.com", "untrusted.invalid")
    assert not list(warnings(bad, now, fetch_detail=lambda _: 1/0))


def test_demo_warning_cannot_activate_real_profile(app):
    from backend.rules import evaluate
    profile = dict(app.get(ID), synthetic=False, heating="broken")
    assert evaluate(profile, offline(app.now), app.now)["tier"] == 3


def test_stale_and_tips(app):
    first = app.refresh(fetch)
    assert first["forecast"]["cold"]
    assert not first["warning"]["test"]
    assert app.get(ID)["tier"] == 3
    app.schedule()
    tip = app.get(ID)["tipSentAt"]
    app.advance(5)
    app.schedule()
    assert app.get(ID)["tipSentAt"] == tip and tip
    second = app.refresh(fetch)
    assert first["fingerprint"] == second["fingerprint"]
    third = app.refresh(lambda _: 1/0)
    assert third["warning"]["stale"] and third["forecast"]["stale"]
    assert not third["warning"]["test"]
    assert app.get(ID)["tier"] == 3 and "R-HOLD" in app.get(ID)["rules"]
