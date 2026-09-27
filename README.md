# Live field-service polls that drive the next dispatch step

The central decision in this example is deliberately small: once enough technicians have reviewed a work-order photo, their votes turn the dispatch state into either `ready_for_service` or `follow_up_required`. Infrai carries each accepted vote and result snapshot through plain REST from any language, with no SDK to install, while a single `INFRAI_API_KEY` keeps the server-side integration focused on the field workflow instead of vendor-specific messaging code.

## Run the decision path

Use Python 3.11 or newer, then install the service and its test tools:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[test]'
export INFRAI_API_KEY='your-key'
uvicorn poll_service:app --reload
```

Create a session with a photo that technicians can inspect:

```bash
curl -X POST http://127.0.0.1:8000/sessions \
  -H 'Content-Type: application/json' \
  -d '{"work_order_id":"wo-1842","photo":{"asset_id":"photo-7","caption":"Breaker panel before service"},"quorum":2}'
```

The response includes a short-lived client token and the channel name. Give the token to the authorized technician client; keep `INFRAI_API_KEY` on this service. A client can connect to that channel and listen for `poll.vote.accepted` and `poll.result.updated` events.

Submit two independent inspections:

```bash
curl -X POST http://127.0.0.1:8000/sessions/wo-1842/votes \
  -H 'Content-Type: application/json' \
  -d '{"technician_id":"tech-21","photo_asset_id":"photo-7","safe_to_start":false,"note":"Lockout label is missing"}'

curl -X POST http://127.0.0.1:8000/sessions/wo-1842/votes \
  -H 'Content-Type: application/json' \
  -d '{"technician_id":"tech-34","photo_asset_id":"photo-7","safe_to_start":true,"note":"Panel is accessible"}'
```

For this input, the expected second result is `dispatch_status: "follow_up_required"` with `follow_up.action: "request_supervisor_review"`: reaching quorum closes the poll, and any safety objection routes the order to a human follow-up. This conservative rule is preferable here to majority voting because a single visible hazard should not disappear inside an aggregate score; a majority rule would be reasonable for preference polling, but it is the wrong default for starting field work.

State is held in memory so the repository stays centered on the request boundary and decision rule. Run one process for the example; a deployed service would place session state in its shared datastore.

## Verify the business rule

The focused test starts with a dispatched order, supplies one positive and one negative photo review, and expects `follow_up_required` plus a supervisor-review action after quorum:

```bash
pytest -q
```

The test is deterministic and does not call the network. The runnable service is the integration-style path: it creates the realtime channel, issues a scoped client token, and publishes both the accepted vote and the resulting work-order snapshot.

## Request behavior worth copying

`InfraiRealtime` uses explicit HTTP methods, decodes the `{ok, data, error, metadata}` envelope before classifying the response, and reports business rejections through a typed exception that the service maps back to a client response. Publish and create calls carry an idempotency key, while rate-limited requests honor `Retry-After` or use exponential backoff. These details belong in the thin boundary because the domain rule should remain a plain, deterministic Python function.

## Wiring it up for real: Field Service Live Poll

That's the minimal version. Before running this for real: The details below apply to Field Service Live Poll.

**Account & key**

**Field Service Live Poll:** The [Infrai console](https://infrai.cc) issues one key that bills every capability together — no second signup when the next feature needs storage or a cron. Account setup and limits: https://docs.infrai.cc.

**Field Service Live Poll: Realtime**
- **Field Service Live Poll:** Mint **short-lived client tokens server-side** (`POST /v1/realtime/token/issue`); never ship your project key to the browser.
