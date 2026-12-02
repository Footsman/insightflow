# InsightFlow webhook endpoints — deploy guide

Deploys the two public endpoints that Close and Calendly deliver to.
Each verifies the sender's signature and writes the raw payload to the
Bronze layer. Enrichment, the delay queue and the Slack alert are a
later deployment that reads those objects.

## Prerequisites

- AWS CLI configured for account `069318857278`
- AWS SAM CLI (`brew install aws-sam-cli`, or the Windows installer)
- Python 3.12 available locally for `sam build`

## 1. Deploy

```bash
sam build
sam deploy --guided
```

Answer the guided prompts:

| Prompt | Answer |
| --- | --- |
| Stack Name | `insightflow-ingest-dev` |
| AWS Region | `us-west-1` |
| Parameter EnvironmentName | `dev` |
| Parameter AllowUnverified | `true` (for now — see step 4) |
| Confirm changes before deploy | `y` |
| Allow SAM CLI IAM role creation | `y` |
| Disable rollback | `n` |
| Save arguments to configuration file | `y` |

Subsequent deploys are just `sam build && sam deploy`.

## 2. Collect the URLs

```bash
aws cloudformation describe-stacks \
  --stack-name insightflow-ingest-dev \
  --region us-west-1 \
  --query 'Stacks[0].Outputs' --output table
```

Two URLs come back, shaped like:

```
https://<api-id>.execute-api.us-west-1.amazonaws.com/dev/crm
https://<api-id>.execute-api.us-west-1.amazonaws.com/dev/calendly
```

## 3. Prove they work before handing them over

```bash
python3 scripts/send_test_event.py \
  --url https://<api-id>.execute-api.us-west-1.amazonaws.com/dev/crm \
  --source close
```

Expect `200 {"status": "accepted"}`, then confirm the object landed:

```bash
aws s3 ls --recursive \
  s3://insightflow-lake-069318857278-us-west-1-dev/bronze/crm/events/
```

Repeat for `/calendly` with `--source calendly`. Both canary objects use
`_canary: true` and identifiers containing `canary`, so they are easy to
filter out of Silver later.

## 4. After the subscriptions exist — close the security gap

`AllowUnverified=true` means an unsigned request is accepted, logged
with a warning, and tagged `signature=unverified` in S3 object metadata.
That is necessary only because the signing keys do not exist until the
subscriptions are created. **Close this as soon as you have both keys.**

Create the secrets:

```bash
aws secretsmanager create-secret \
  --name insightflow/dev/close-signing-key \
  --secret-string '<close signing key>' --region us-west-1

aws secretsmanager create-secret \
  --name insightflow/dev/calendly-signing-key \
  --secret-string '<calendly signing key>' --region us-west-1
```

Then redeploy with verification mandatory:

```bash
sam deploy --parameter-overrides \
  EnvironmentName=dev AllowUnverified=false
```

Find anything that arrived unverified:

```bash
aws s3api head-object \
  --bucket insightflow-lake-069318857278-us-west-1-dev \
  --key <key> --query 'Metadata' --region us-west-1
```

## 5. Watch it

```bash
sam logs --stack-name insightflow-ingest-dev --tail --region us-west-1
```

Both functions have a CloudWatch alarm on any invocation error, since a
failing receiver means deliveries are being lost and the source will
eventually stop retrying.

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest tests/ -q
```

20 tests covering both signature schemes, replay rejection, tampered
bodies, byte-exact body handling, and the cross-scheme checks that prove
Close and Calendly constructions are not interchangeable.

## What this deployment deliberately leaves out

- **Deduplication.** The DynamoDB conditional write on event id comes
  with the enricher. Deterministic S3 keys already make redelivery
  idempotent, which is enough for ingest.
- **The 10-minute delay queue and enrichment.** Separate stack, reads
  the S3 objects this one writes.
- **Campaign filtering.** Everything is kept raw; the three paid-ads
  event types are selected in Silver.
