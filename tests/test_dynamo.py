import boto3
import pytest
from moto import mock_aws
from backend.api import App
from backend.registry import DEMO_ID as ID
from backend.store import Conflict, Dynamo


@mock_aws
def test_dynamo_atomic_queue(monkeypatch):
    client = boto3.client("dynamodb", region_name="us-east-1")
    for name in ("TRIAGE_TABLE", "PRIVATE_TABLE"):
        monkeypatch.setenv(name, name)
        client.create_table(TableName=name, BillingMode="PAY_PER_REQUEST",
                            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}])
    store = Dynamo(client)
    app = App(store, b"test", clock=lambda: 1800010000)
    app.bootstrap()
    original = app.get(ID)
    assert "name" not in original and store.get(ID, True)["name"] == "Amma"
    app.checkin(ID, "No power, heater is broken", "demo")
    assert app.queue()[0]["householdId"] == ID
    with pytest.raises(Conflict):
        store.commit({"h:" + ID: original, "audit:stale": {"recorded": True}})
    assert not store.get("audit:stale")
    assert app.get(ID)["stage"] == "family"
