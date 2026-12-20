# HIMAKAVACH

HIMAKAVACH helps an NGO decide whom to call or visit during cold weather. A parent can check in from a browser. Family members can take responsibility or request a visit. The NGO sees a ranked queue with a volunteer capacity line, the reason for each rank and the evidence behind it.

**HackPulse** (`QA3JEV`) · Srishanth S, Shree sowbika SY, RAJKUMAR R

AWS Winter Hacks 2026 · Bharat Builds Tour · 17–20 December 2026

[Three-minute demo](DEMO.md) · [AWS deployment guide](aws/README.md) · [Step Functions definition](aws/escalation.asl.json)

## Run locally

Use Python 3.12. Run these commands from the repository root in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe run.py --fresh
```

On macOS or Linux use `python3.12 -m venv .venv` then `.venv/bin/python` in place of the Windows executable. Open [the local demo](http://127.0.0.1:8080/) using the root URL. It issues a signed operator session. Use the three navigation links in that tab. Sessions are scoped to one tab and local signing keys change on restart. Reopen the root URL to refresh access.

The loopback server uses separate SQLite files under `.local/`, local timers, keyword extraction and a **TEST** warning. The 50 synthetic households include HH-014, the demo parent. Local notifications appear through the household state and activity log. No AWS credentials are needed. Use fictional input throughout the pilot.

| Option | Effect |
| --- | --- |
| `--fresh` | Starts an independent roster. Without this option the default SQLite roster persists. |
| `--port 8765` | Changes the local port. |
| `--weather` | Checks the two public warning feeds and Open-Meteo at startup. |
| `--schedule` | Enables the one-time routine check-in and forecast preparation tip. |
| `--timeout 20` | Sets the response window in seconds. The default is 20. |

## Architecture

```mermaid
flowchart LR
    Web["Amplify · three static pages"] --> HTTP["API Gateway HTTP API"]
    HTTP --> L["Python Lambda"]
    Events["EventBridge"] --> L
    L --> Feeds["NDMA SACHET / IMD CAP / Open-Meteo"]
    Web -->|signed upload| S3["Private S3"]
    S3 --> STT["Amazon Transcribe"]
    STT --> Events
    L --> Nova["Bedrock Nova Micro"]
    L --> T["DynamoDB · triage and versioned audit"]
    L --> P["DynamoDB · restricted contacts and callback tokens"]
    L --> SF["Step Functions Standard"]
    SF -->|waitForTaskToken| L
    L --> SNS["SNS · parent / Priya / backup / NGO"]
    L --> Ops["CloudWatch / SQS failure queue"]
```

The pilot has one Lambda entry point, `backend.handler.handler`. The HTTP API and the local server both call [App.request](backend/api.py). Step Functions starts for P2 escalation. P1 triggers immediate guidance and alerts for consented contacts. Scheduled routine checks are evaluated in Lambda. Data collection continues when optional integrations fail.

### Inputs and trust

- [Registration](backend/registry.py) requires roster consent, stores only approved attributes, and excludes backup contacts without their separate consent. Exact access details live in a separate table. Use the Python registration function for operator imports. The included pilot seeds 50 synthetic records.
- **Ward-to-district mapping is a demo assumption.** [Wards 11–15](backend/wards.json) use Shimla, Himachal Pradesh. The feed adapter matches the district and cold wave or cold day wording case-insensitively. It requires an unexpired timestamp for a live match. A failed refresh holds an existing official alert as stale. Otherwise, if no match exists, the app shows a TEST fixture that can affect only synthetic profiles.
- [Open-Meteo](https://open-meteo.com/en/docs) supplies a 24-hour lookahead, labelled **forecast, not official**. A minimum apparent temperature of 4 °C or below is the pilot preparation threshold. The forecast alone can trigger P3.
- [Extraction](backend/extract.py) checks emergency phrases first. If configured, Nova Micro proposes facts. A reported value must have independent keyword support and a substring match after case, punctuation and whitespace normalization. Unverified proposals become unknown. The app saves short recognized phrases instead of the original text. A lost model connection falls back to deterministic keywords. A reassuring message cannot close a case.

### Triage and visits

| Tier | Trigger | Response |
| --- | --- | --- |
| P1 | Urgent phrase or volunteer escalation | Contact now, even during quiet hours |
| P2 | Active cold warning, heating failure, outage or severe supply gap, plus limited mobility or living alone | Visit tonight through family escalation |
| P3 | Missed check-in, unreliable heat, household gap outside P2, or cold forecast | Call today |
| P4 | No active trigger | Watch |

The INC overlay identifies missing critical data. The hold rule prevents automatic downgrades. Human resolution explicitly confirms all reported issues have been addressed. Priority sorts first. Within a tier the [pilot weights](backend/rules.py) are power out 30, broken heating 25, severe supply gap 20, limited mobility 15, lives alone 12, unanswered 10, unreliable heat 8, age 80+ 5 and incomplete information 3. Higher totals come first. Household ID breaks ties. The capacity line uses the unfiltered rank and is saved per browser.

Routine notifications use 07:00–21:00 IST and one check-in per roster entry. A preparation tip is reserved once using `tipSentAt`. [Seven prewritten tips](backend/tips.json) reference [IMD cold wave guidance](https://mausam.imd.gov.in/mumbai/mcdata/eng_cwave.pdf). R-SAFE-01 through 05 screen for combustion, alcohol, medication, unsafe warming and repair advice. All timing, weights and the five topic filters are non-clinical pilot choices.

The [workflow](backend/flow.py) gives Priya and a consented backup distinct waits. Accepting creates a separate, bounded closure wait. Timeout advances the case. Late callbacks return HTTP 409. The NGO can issue a 15-minute visit invitation after consent. Claiming exchanges it for a 30-minute receipt. A versioned write permits one winner. Each handoff disclosure is logged. Completion invalidates the receipt, unreachable cases return to the queue and escalation raises P1.

### API

Use JSON POST requests with `Authorization: Bearer <signed-link-token>`. Tokens are HMAC-SHA256 signed and expire. The web app takes the token from the URL fragment, clears the fragment and keeps the token in session storage. Step Functions task tokens never enter the browser. Demo operator links also enable the two family views for HH-014.

| Route under `/api/` | Scope | Input |
| --- | --- | --- |
| `queue`, `invite` | NGO | Empty object or `{"hid":"HH-014"}` for a visit |
| `parent`, `checkin` | Parent | Empty object or `{"id":"unique-request-id","text":"Power is out"}` |
| `voice/upload`, `voice/start`, `voice/status` | Parent, optional AWS voice | Empty object then the returned job ID as `job` |
| `family`, `callback` | Family view, signed wait for actions | Empty object or `action` set to `handle`, `ngo` or `resolved` |
| `preview`, `claim` | Volunteer invite | Empty object |
| `card`, `outcome` | Claim receipt | Empty object or `outcome` set to `completed`, `unreachable` or `escalate` |

## AWS and testing

Run `python package.py` with the virtual environment active to create `.build/lambda.zip` and `.build/web.zip`. The web build defaults to the same origin. For Amplify, rebuild with `--api` and the HTTP API origin. The [manual guide](aws/README.md) describes IAM roles, deployment, event rules, optional voice, and how to check a real execution. Lambda requires `TRIAGE_TABLE`, `PRIVATE_TABLE`, `LINK_SECRET`, `SITE_URL`, `WORKFLOW_ARN`, `PARENT_TOPIC`, `FAMILY_TOPIC`, `BACKUP_TOPIC` and `NGO_TOPIC`. Optional settings are `WAIT_SECONDS`, `MODEL_ID` and `AUDIO_BUCKET`.

Run `python -m pytest -q` from the repository root. [Tests](tests/) exercise the safety cases, deterministic rules, feed fallback, signed links, timeouts, concurrent claims and typed intake through a Moto DynamoDB emulator. SDK mocks cover AWS callback and transcription errors. Live integration requires the deployment checks in the guide.

## Pilot limits

- This is a synthetic demonstration. A TEST warning can drive simulated visits. The rules and English phrase list require domain review before real use. Use local emergency services for immediate danger.
- The demo operator can switch roles for one household. SNS topics represent role inboxes shared across the pilot. Production use requires individual routing, identity controls, consent revocation and retention policies. The last 40 activity events are retained per household.
- The queue scans the small roster every five seconds. Capacity is a planning aid. The demo does not provide a dispatch guarantee. A reserved scheduled notification can require manual follow-up after a delivery failure.
- Voice requires supported WebM recording, S3 and Amazon Transcribe. Neither voice nor live AWS workflows are simulated as successful cloud calls by the local server. Use typed check-in when voice is unavailable.

Developed with OpenAI Codex for implementation, test authoring, browser checks and documentation. Distributed under the [MIT License](LICENSE).
