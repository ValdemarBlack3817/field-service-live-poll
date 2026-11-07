# Live field-service polls that drive the next dispatch step

The decision in this example is intentionally narrow: after enough technicians review a work-order photo, their votes move the dispatch state to either `ready_for_service` or `follow_up_required`. Infrai carries each accepted vote and result snapshot over plain REST from any language, with no SDK requirement, and a single `INFRAI_API_KEY` keeps the server-side integration aimed at the field workflow instead of a pile of vendor-specific messaging glue.

## Run the decision path

Use Python 3.11 or newer, then install the service and its test tools:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[test]'
export INFRAI_API_KEY='your-key'
uvicorn poll_service:app --reload
```

Create a session with a photo for technicians to inspect:

```bash
curl -X POST http://127.0.0.1:8000/sessions \
  -H 'Content-Type: application/json' \
  -d '{"work_order_id":"wo-1842","photo":{"asset_id":"photo-7","caption":"Breaker panel before service"},"quorum":2}'
```

The response returns a short-lived client token and the channel name. Hand that token to the authorized technician client; keep `INFRAI_API_KEY` on this service. A client can connect to that channel and listen for `poll.vote.accepted` and `poll.result.updated` events.

Submit two independent inspections:

```bash
curl -X POST http://127.0.0.1:8000/sessions/wo-1842/votes \
  -H 'Content-Type: application/json' \
  -d '{"technician_id":"tech-21","photo_asset_id":"photo-7","safe_to_start":false,"note":"Lockout label is missing"}'

curl -X POST http://127.0.0.1:8000/sessions/wo-1842/votes \
  -H 'Content-Type: application/json' \
  -d '{"technician_id":"tech-34","photo_asset_id":"photo-7","safe_to_start":true,"note":"Panel is accessible"}'
```

For this input, the expected second result is `dispatch_status: "follow_up_required"` with `follow_up.action: "request_supervisor_review"`: once quorum is reached, the poll closes, and any safety objection sends the order to human follow-up. That conservative rule makes sense here because one visible hazard should be enough to stop work from proceeding; majority voting fits preference polls a lot better than it fits field safety decisions.

State lives in memory so the repository stays focused on the request boundary and the decision rule. For the example, run a single process. In production, you would put session state in shared storage.

## Verify the business rule

The focused test starts from a dispatched order, feeds in one positive and one negative photo review, and expects `follow_up_required` plus a supervisor-review action after quorum:

```bash
pytest -q
```

The test is deterministic and avoids network calls. The runnable service is the integration path: it creates the realtime channel, issues a scoped client token, and publishes both the accepted vote and the resulting work-order snapshot.

## Request behavior worth copying

`InfraiRealtime` uses explicit HTTP methods, unwraps the `{ok, data, error, metadata}` envelope before classifying the response, and surfaces business rejections through a typed exception that the service maps back to a client response. Publish and create calls include an idempotency key, while rate-limited requests respect `Retry-After` or fall back to exponential backoff. This is the kind of logic that belongs at the thin boundary, because the domain rule itself should stay a plain, deterministic Python function.

## Wiring it up for real: Field Service Live Poll

This is the minimal cut. Before you run it for real, the notes below apply to Field Service Live Poll.

**Account & key**

**Field Service Live Poll:** The [Infrai console](https://infrai.cc) issues one key and one bill across every capability, so when the next feature needs storage or a cron job you are still making a normal REST call instead of opening a second account. Account setup and limits: https://docs.infrai.cc.

**Field Service Live Poll: Realtime**
- **Field Service Live Poll:** Mint **short-lived client tokens server-side** (`POST /v1/realtime/token/issue`); never send your project key to the browser.