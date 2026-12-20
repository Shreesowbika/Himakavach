"""One pilot district, bounded XML downloads, explicit test and stale signals."""
from datetime import datetime
from email.utils import parsedate_to_datetime
import hashlib
import json
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from defusedxml import ElementTree

from .registry import DATA, PILOT

FEEDS = {"NDMA SACHET": "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml",
         "IMD CAP": "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml"}
FIELDS = ("temperature_2m", "apparent_temperature", "wind_speed_10m", "wind_gusts_10m",
          "precipitation_probability", "rain")
FORECAST = ("https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
            "&forecast_hours=24&hourly=".format(**PILOT) + ",".join(FIELDS))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url):
    with build_opener(NoRedirect()).open(url, timeout=4) as response:
        data = response.read(4_000_001)
        if len(data) > 4_000_000:
            raise ValueError("Feed too large")
        return data


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()[:40]


def timestamp(s):
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = parsedate_to_datetime(s)
    if not dt.tzinfo:
        raise ValueError("Missing offset")
    return int(dt.timestamp())


def warnings(xml, now, fixture=False, fetch_detail=None):
    remaining = 3
    root = ElementTree.fromstring(xml)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1].lower()
    if root.tag not in ("rss", "feed", "alert", "rdf"):
        raise ValueError("Unexpected XML")
    for entry in root.iter():
        if entry.tag not in ("alert", "item", "entry"):
            continue
        status = entry.findtext(".//status", "Actual").strip().lower()
        if status != ("test" if fixture else "actual"):
            continue
        if entry.findtext(".//msgtype", "Alert").lower() not in ("alert", "update"):
            continue
        text = re.sub("<[^>]+>", " ", " ".join(entry.itertext())).lower()
        if not re.search(r"\b" + re.escape(PILOT["district"].lower()) + r"\b", text):
            continue
        match = re.search(r"\bcold[\s-]*(wave|day)s?\b", text)
        if not match or re.search(r"\b(test|exercise|cancelled|canceled)\b", text) and not fixture:
            continue
        start = next((entry.findtext(".//" + key) for key in
                      ("onset", "effective", "sent", "pubdate", "updated", "published")
                      if entry.findtext(".//" + key)), None)
        expires = entry.findtext(".//expires")
        if not expires and fetch_detail and remaining and entry.tag in ("item", "entry"):
            for link in entry.iter("link"):
                url = (link.get("href") or link.text or "").strip()
                target = urlsplit(url)
                if (target.scheme != "https" or target.netloc not in
                        ("sachet.ndma.gov.in", "cap-sources.s3.amazonaws.com")):
                    continue
                remaining -= 1
                yield from warnings(fetch_detail(url), now)
                break
            continue
        if fixture:
            until = now + 86400
        else:
            if not expires or (start and timestamp(start) > now):
                # Never infer validity from an RSS publication date alone.
                continue
            until = timestamp(expires)
            if until <= now:
                continue
        yield {"event": "Cold " + match.group(1), "validUntil": until}


def collect(now, previous=None, fetch=download):
    previous = previous or {}
    sources, active = {}, []
    for name, url in FEEDS.items():
        try:
            hits = list(warnings(fetch(url), now, fetch_detail=fetch))
            active.extend(dict(hit, source=name) for hit in hits)
            sources[name] = "active" if hits else "no verified match"
        except Exception:
            sources[name] = "unavailable"
    failed = "unavailable" in sources.values()
    old = previous.get("warning")
    if active:
        warning = dict(max(active, key=lambda x: x["validUntil"]), test=False, retrievedAt=now, stale=False)
    elif failed and old and not old["test"]:
        warning = dict(old, stale=True)
    else:
        fixture = next(warnings((DATA / "test-cap.xml").read_bytes(), now, True))
        warning = dict(fixture, source="TEST CAP", test=True, retrievedAt=now, stale=failed)
    try:
        hourly = json.loads(fetch(FORECAST))["hourly"]
        series = {field: hourly[field][:24] for field in FIELDS}
        if any(len(v) != 24 or any(type(t) not in (int, float) for t in v) for v in series.values()):
            raise ValueError("Incomplete forecast")
        minimum = min(series["apparent_temperature"])
        forecast = dict(minimum=minimum, cold=minimum <= 4, stale=False, retrievedAt=now, hourly=series)
    except Exception:
        forecast = dict(previous.get("forecast", {"cold": False, "minimum": None}), stale=True)
    fingerprint = digest(json.dumps([warning["source"], warning["event"], warning["stale"],
                                     forecast["cold"], forecast["stale"]]))
    return dict(warning=warning, forecast=forecast, sources=sources, fingerprint=fingerprint,
                checkedAt=now, district=PILOT["district"], version=previous.get("version", 0))


def offline(now):
    def unavailable(_):
        raise OSError
    return collect(now, fetch=unavailable)
