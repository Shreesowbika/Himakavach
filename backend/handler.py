"""Lambda entry point. Never log request bodies, tokens, transcripts or addresses."""
import base64
import json
from functools import lru_cache
from .cloud import make_app

application = lru_cache(maxsize=1)(make_app)


def http(app, event):
    path = event["rawPath"].removeprefix("/api/")
    try:
        token = event.get("headers", {}).get("authorization", "").removeprefix("Bearer ")
        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body)
        if len(body) > 8192:
            raise ValueError
        data = json.loads(body)
    except ValueError:
        status, result = 400, {"message": "Invalid submission."}
    else:
        try:
            status, result = app.request(path, token, data)
        except Exception as exc:
            print(json.dumps({"event": "api_failure", "error": type(exc).__name__}))
            status, result = 503, {"message": "Service unavailable. Please try again."}
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps(result)}


def handler(event, context):
    app = application()
    if "requestContext" in event:
        return http(app, event)
    op = event.get("op")
    if op == "bootstrap":
        app.bootstrap()
        return {"demoLink": "index.html#" + app.demo_token()}
    if op == "step":
        app.transition(event["hid"], event["cycle"], event["step"], event.get("token"))
    elif op == "weather":
        feed = app.refresh()
        print(json.dumps({"event": "feed", "sources": feed["sources"], "test": feed["warning"]["test"],
                          "forecastStale": feed["forecast"]["stale"]}))
    elif op == "schedule":
        app.schedule()
    elif event.get("source") == "aws.transcribe":
        detail = event["detail"]
        app.cloud.finish_voice(app, detail["TranscriptionJobName"], detail["TranscriptionJobStatus"])
    else:
        raise ValueError("Unknown event")
    return {"ok": True}
