# InsightFlow

Unifies Close CRM, Calendly and Wistia into a serverless AWS lakehouse.
See the architecture doc for the full design; this repo currently holds
the webhook ingestion layer.

| Path | What it is |
| --- | --- |
| `template.yaml` | SAM stack: HTTP API, two receiver Lambdas, Bronze bucket, alarms |
| `src/common/signatures.py` | HMAC verification for Close and Calendly |
| `src/common/ingest.py` | Raw body handling, secret lookup, Bronze writes |
| `src/crm_receiver/` | Close webhook handler |
| `src/calendly_receiver/` | Calendly webhook handler |
| `scripts/send_test_event.py` | Signed test delivery; also the basis of the canary |
| `tests/` | 20 tests, no AWS calls |

Deploy instructions are in `DEPLOY.md`.

## Design rules this code follows

1. **Verify on the exact bytes received.** Parsing and re-serialising
   JSON changes key order and whitespace, which breaks the signature.
2. **Write to S3 before returning 200.** Close and Calendly retry only
   for a bounded window; work done before acknowledging turns a slow
   downstream into permanently lost events.
3. **Never reject a payload for being awkward.** An event that will not
   parse is still stored, under a generated name.
4. **Deterministic object keys.** A redelivered event overwrites its own
   object instead of creating a second one.
