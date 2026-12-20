"""AWS transport adapters. All clients use the Lambda region."""
import json
import os
import re
import secrets

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .extract import bedrock_model
from .api import App
from .service import Problem
from .store import Dynamo
from .weather import digest


class Cloud:
    voice_enabled = bool(os.getenv("AUDIO_BUCKET"))

    def __init__(self):
        self.states = boto3.client("stepfunctions")
        self.sns = boto3.client("sns")
        if self.voice_enabled:
            self.bucket = os.environ["AUDIO_BUCKET"]
            self.s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
            self.transcribe = boto3.client("transcribe")

    def start(self, hid, cycle, seconds):
        try:
            self.states.start_execution(
                stateMachineArn=os.environ["WORKFLOW_ARN"],
                name=digest(f"{hid}:escalation:{cycle}"),
                input=json.dumps(dict(hid=hid, cycle=cycle, seconds=seconds)))
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ExecutionAlreadyExists":
                raise

    def complete(self, token, action):
        self.states.send_task_success(taskToken=token, output=json.dumps({"action": action}))

    def notify(self, audience, hid, message, link):
        url = "\n" + os.environ["SITE_URL"].rstrip("/") + "/" + link if link else ""
        self.sns.publish(TopicArn=os.environ[audience.upper() + "_TOPIC"],
                         Subject="HIMAKAVACH | Synthetic pilot", Message=f"DEMO {hid} — {message}{url}")

    def voice(self, app, route, hid, data):
        if route == "voice/upload":
            job = "himakavach-" + secrets.token_hex(16)
            obj = "input/" + job + ".webm"
            post = self.s3.generate_presigned_post(
                self.bucket, obj, Fields={"Content-Type": "audio/webm"},
                Conditions=[{"Content-Type": "audio/webm"}, ["content-length-range", 1, 5_000_000]],
                ExpiresIn=90)
            app.store.commit({}, {"audio:" + job: {"hid": hid, "status": "upload", "ttl": app.now + 86400}})
            return dict(post=post, job=job)
        job = data.get("job")
        if not isinstance(job, str) or not re.fullmatch(r"himakavach-[a-f0-9]{32}", job):
            raise Problem(400, "Invalid recording.")
        record = app.store.get("audio:" + job, True)
        if not record or record["hid"] != hid or record["ttl"] <= app.now:
            raise Problem(403, "Recording expired.")
        if route == "voice/start" and record["status"] == "upload":
            obj = "input/" + job + ".webm"
            self.transcribe.start_transcription_job(
                TranscriptionJobName=job, LanguageCode="en-IN", MediaFormat="webm",
                Media={"MediaFileUri": f"s3://{self.bucket}/{obj}"},
                OutputBucketName=self.bucket, OutputKey=f"output/{job}.json")
            record["status"] = "processing"
            app.store.commit({}, {"audio:" + job: record})
        elif route == "voice/status" and record["status"] == "processing":
            status = self.transcribe.get_transcription_job(
                TranscriptionJobName=job)["TranscriptionJob"]["TranscriptionJobStatus"]
            if status in ("COMPLETED", "FAILED"):
                self.finish_voice(app, job, status)
                record = app.store.get("audio:" + job, True)
        return {"status": record["status"]}

    def finish_voice(self, app, job, status):
        if not re.fullmatch(r"himakavach-[a-f0-9]{32}", job) or status not in ("COMPLETED", "FAILED"):
            return
        key = "audio:" + job
        record = app.store.get(key, True)
        if not record or record["status"] in ("done", "failed"):
            return
        self.s3.delete_object(Bucket=self.bucket, Key=f"input/{job}.webm")
        obj = f"output/{job}.json"
        record["status"] = "failed"
        if status == "COMPLETED":
            data = self.s3.get_object(Bucket=self.bucket, Key=obj)["Body"].read()
            transcripts = json.loads(data)["results"]["transcripts"]
            text = transcripts[0]["transcript"].strip() if transcripts else ""
            if 0 < len(text) <= 1000:
                app.checkin(record["hid"], text, job)
                record["status"] = "done"
        app.store.commit({}, {key: record})
        self.s3.delete_object(Bucket=self.bucket, Key=obj)


def make_app():
    secret = os.environ["LINK_SECRET"].encode()
    if len(secret) < 32:
        raise ValueError("Supply a random signing secret")
    model = None
    if os.getenv("MODEL_ID"):
        client = boto3.client("bedrock-runtime", config=Config(
            connect_timeout=2, read_timeout=5, retries={"max_attempts": 0}))
        model = bedrock_model(client, os.environ["MODEL_ID"])
    return App(Dynamo(boto3.client("dynamodb")), secret, model=model, cloud=Cloud(),
               timeout=int(os.getenv("WAIT_SECONDS", "20")))
