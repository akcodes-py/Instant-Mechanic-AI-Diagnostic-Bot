# Phase 3 infrastructure (CDK, Python)

Provisions only the stateful part of the offer cascade. No compute yet — the
API host (App Runner vs Lambda + Mangum) is a Phase 0/1 decision.

| Resource | Name | Why |
|:--|:--|:--|
| DynamoDB table | `instant-mechanic-jobs` | PK `job_id`; job status, ranked candidate list, pointer |
| DynamoDB table | `instant-mechanic-offers` | PK `offer_id`; GSI `mechanic_id-created_at`; TTL on `expires_at` |
| DynamoDB table | `instant-mechanic-mechanics` | PK `mechanic_id`; presence + skill + rating |
| SQS standard queue | `instant-mechanic-offer-timers` | delayed expiry timers (0–900 s) |
| SQS DLQ | `instant-mechanic-offer-timers-dlq` | 5 receives, 14-day retention |

## Deploy

```bash
cd infra
python -m pip install -r requirements.txt
cdk bootstrap aws://<account>/ap-south-1     # once per account/region
cdk deploy -c stage=dev
```

`-c stage=prod` switches the tables to `RemovalPolicy.RETAIN`. Anything else
lets `cdk destroy` delete them.

## Wire the API to it

Copy the `CfnOutput` values into the API environment:

```
DISPATCH_BACKEND=dynamodb
AWS_REGION=ap-south-1
JOBS_TABLE=instant-mechanic-jobs
OFFERS_TABLE=instant-mechanic-offers
MECHANICS_TABLE=instant-mechanic-mechanics
OFFER_TIMER_QUEUE_URL=https://sqs.ap-south-1.amazonaws.com/<acct>/instant-mechanic-offer-timers
DISPATCH_SIGNING_SECRET=<32+ random bytes>
```

The IAM role of the API needs `dynamodb:GetItem`, `PutItem`, `UpdateItem`,
`Query`, `Scan` on the three tables and `sqs:SendMessage` on the timer queue.
The worker role needs `sqs:ReceiveMessage`, `DeleteMessage`,
`ChangeMessageVisibility` plus the same DynamoDB permissions.

## What is deliberately not here

- **No API/worker Lambdas yet.** `backend/lambdas/api_handler.py` and
  `backend/lambdas/offer_worker.py` are written and tested; the compute stack
  belongs with the API hosting decision. The Bedrock Agent actions Lambda
  (`AgentActionsFunction`, from `backend/lambdas/agent_actions.py`) **is**
  included — provision the agent itself with
  `python ../backend/scripts/create_bedrock_agent.py` after setting
  `BEDROCK_AGENT_LAMBDA_ARN` from the stack outputs.
- **No geo index.** `find_mechanics` scans the (small) mechanics table and
  sorts by haversine in Python. PostGIS or DynamoDB geohashing replaces it when
  the fleet outgrows a scan.
- **No SNS topic.** `DISPATCH_SNS_TOPIC_ARN` stays empty until the SMS/push
  subscription decision (Phase 3.5).
- **No masked calling.** Phase 4.
