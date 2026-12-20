"""Versioned documents. Each commit is atomic, including separate private records."""
import json
import sqlite3
import os
from contextlib import closing

from botocore.exceptions import ClientError


class Conflict(Exception):
    pass


def pack(doc):
    return json.dumps({k: v for k, v in doc.items() if k != "version"},
                      separators=(",", ":"), allow_nan=False)


def unpack(payload, version):
    return {**json.loads(payload), "version": int(version)}


class Local:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        with closing(self.connect()) as db:
            for table in ("main", "restricted"):
                db.execute(f"CREATE TABLE IF NOT EXISTS {table}.records "
                           "(id TEXT PRIMARY KEY, rev INTEGER, payload TEXT)")

    def connect(self):
        db = sqlite3.connect(self.directory / "cases.sqlite", timeout=10)
        db.execute("ATTACH DATABASE ? AS restricted", (str(self.directory / "restricted.sqlite"),))
        return db

    def get(self, key, private=False):
        schema = "restricted" if private else "main"
        with closing(self.connect()) as db:
            row = db.execute(f"SELECT payload,rev FROM {schema}.records WHERE id=?", (key,)).fetchone()
            return unpack(*row) if row else None

    def list(self, prefix):
        with closing(self.connect()) as db:
            return [unpack(*r) for r in db.execute(
                "SELECT payload,rev FROM main.records WHERE id LIKE ?", (prefix + "%",))]

    def commit(self, docs, private=None):
        with closing(self.connect()) as db, db:
            for schema, items in (("main", docs), ("restricted", private or {})):
                for key, doc in items.items():
                    rev = doc.get("version", 0)
                    if rev:
                        changed = db.execute(f"UPDATE {schema}.records SET rev=rev+1,payload=? "
                                             "WHERE id=? AND rev=?", (pack(doc), key, rev))
                    else:
                        changed = db.execute(f"INSERT OR IGNORE INTO {schema}.records VALUES (?,1,?)",
                                             (key, pack(doc)))
                    if changed.rowcount != 1:
                        raise Conflict(key)


class Dynamo:
    def __init__(self, client):
        self.db = client
        self.tables = (os.environ["TRIAGE_TABLE"], os.environ["PRIVATE_TABLE"])

    @staticmethod
    def decode(item):
        return unpack(item["payload"]["S"], item["version"]["N"])

    def get(self, key, private=False):
        item = self.db.get_item(TableName=self.tables[private], Key={"id": {"S": key}},
                                ConsistentRead=True).get("Item")
        return self.decode(item) if item else None

    def list(self, prefix):
        pages = self.db.get_paginator("scan").paginate(
            TableName=self.tables[0], ConsistentRead=True,
            FilterExpression="begins_with(id, :p)", ExpressionAttributeValues={":p": {"S": prefix}})
        return [self.decode(item) for page in pages for item in page["Items"]]

    def commit(self, docs, private=None):
        actions = []
        for table, items in zip(self.tables, (docs, private or {})):
            for key, doc in items.items():
                rev = doc.get("version", 0)
                item = {"id": {"S": key}, "version": {"N": str(rev + 1)}, "payload": {"S": pack(doc)}}
                if doc.get("ttl"):
                    item["ttl"] = {"N": str(doc["ttl"])}
                write = dict(TableName=table, Item=item, ConditionExpression="attribute_not_exists(id)")
                if rev:
                    write.update(ConditionExpression="#v = :v", ExpressionAttributeNames={"#v": "version"},
                                 ExpressionAttributeValues={":v": {"N": str(rev)}})
                actions.append({"Put": write})
        try:
            self.db.transact_write_items(TransactItems=actions)
        except ClientError as exc:
            if any(r.get("Code") in {"ConditionalCheckFailed", "TransactionConflict"}
                   for r in exc.response.get("CancellationReasons", [])):
                raise Conflict from exc
            raise
