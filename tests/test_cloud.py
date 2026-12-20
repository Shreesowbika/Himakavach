import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from backend.cloud import Cloud
from backend.handler import http
from backend.registry import DEMO_ID as ID


def error(code):
    return ClientError({"Error": {"Code": code, "Message": "fixture"}}, "Callback")


def test_duplicate_start(monkeypatch):
    monkeypatch.setenv("WORKFLOW_ARN", "fixture")
    cloud = Cloud.__new__(Cloud)
    cloud.states = Mock()
    cloud.states.start_execution.side_effect = error("ExecutionAlreadyExists")
    cloud.start(ID, 1, 20)
    assert len(cloud.states.start_execution.call_args.kwargs["name"]) == 40
    cloud.states.start_execution.side_effect = error("AccessDenied")
    with pytest.raises(ClientError):
        cloud.start(ID, 2, 20)


@pytest.mark.parametrize("code,status", [("TaskTimedOut", 409), ("InvalidToken", 400), (None, 200)])
def test_cloud_callback(app, code, status):
    app.cloud = Mock(voice_enabled=False)
    h = app.checkin(ID, "power is out", "1")
    app.cloud.start.assert_called_once_with(ID, h["cycle"], 20)
    app.transition(ID, h["cycle"], "family", "raw-task-token")
    assert not app.get(ID)["pending"]
    link = app.wait_link(app.get(ID))
    assert "raw-task-token" not in link and "raw-task-token" not in repr(app.queue())
    if code:
        app.cloud.complete.side_effect = error(code)
    event = {"headers": {"authorization": "Bearer " + link}, "rawPath": "/api/callback",
             "body": json.dumps({"action": "handle"})}
    assert http(app, event)["statusCode"] == status
    app.cloud.complete.assert_called_once_with("raw-task-token", "handle")


def test_workflow():
    states = json.loads(Path("aws/escalation.asl.json").read_text())["States"]
    for name, timeout in [("Priya", "Backup"), ("Closure", "Backup"),
                          ("Backup", "NGO"), ("BackupClosure", "NGO")]:
        state = states[name]
        assert state["Resource"].endswith(".waitForTaskToken")
        assert state["Parameters"]["Payload"]["token.$"] == "$$.Task.Token"
        assert state["Catch"][0]["Next"] == timeout
        assert "States.Timeout" in state["Catch"][0]["ErrorEquals"]
        assert state["TimeoutSecondsPath"] == "$.seconds"
    for state in states.values():
        for edge in [state, *state.get("Choices", []), *state.get("Catch", [])]:
            if "Next" in edge:
                assert edge["Next"] in states


@pytest.mark.parametrize("status", ["COMPLETED", "FAILED"])
def test_transcribe_cleanup(app, status):
    cloud = Cloud.__new__(Cloud)
    cloud.bucket, cloud.s3, cloud.transcribe = "test", Mock(), Mock()
    cloud.s3.get_object.return_value = {"Body": io.BytesIO(
        b'{"results":{"transcripts":[{"transcript":"My heater is broken"}]}}')}
    job = cloud.voice(app, "voice/upload", ID, {})["job"]
    cloud.voice(app, "voice/start", ID, {"job": job})
    cloud.finish_voice(app, job, status)
    assert cloud.s3.delete_object.call_args_list[0].kwargs["Key"] == "input/" + job + ".webm"
    assert app.get(ID)["tier"] == (2 if status == "COMPLETED" else 4)
    assert cloud.s3.delete_object.call_args_list[-1].kwargs["Key"] == "output/" + job + ".json"


def test_quiet_urgent_only(app):
    app.cloud = Mock(voice_enabled=False)
    app.advance(43200)
    app.checkin(ID, "No power and no heating", "1")
    assert not app.cloud.start.called
    h = app.checkin(ID, "I fell", "2")
    assert h["tier"] == 1 and app.cloud.notify.call_count == 3


def test_no_bearer(app):
    assert http(app, {"rawPath": "/api/queue"})["statusCode"] == 403
    assert http(app, {"rawPath": "/api/queue", "body": "{"})["statusCode"] == 400


def test_async_registration_can_finish_before_start_returns(app):
    app.cloud = Mock(voice_enabled=False)
    app.cloud.start.side_effect = lambda hid, cycle, delay: app.transition(hid, cycle, "family", "first")
    h = app.checkin(ID, "No power", "racing-start")
    assert not h["pending"] and h["stage"] == "family"
    first = app.wait_link(h)
    app.transition(ID, h["cycle"], "closure", "second")
    assert app.wait_link(app.get(ID)) != first
    assert app.request("callback", first, {"action": "ngo"})[0] == 409
