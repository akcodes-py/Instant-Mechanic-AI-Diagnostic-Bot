"""Phase 3 AWS infrastructure: three DynamoDB tables, the offer-timer queue
and its dead-letter queue, plus the Bedrock Agent action-group Lambda.

Deploy with:

    cd infra
    python -m pip install -r requirements.txt
    cdk bootstrap          # once per account/region
    cdk deploy

Then provision the Bedrock Agent itself (needs the Lambda ARN output):

    set BEDROCK_AGENT_LAMBDA_ARN=<AgentActionsFunctionArn output>
    python ../backend/scripts/create_bedrock_agent.py

API hosting (App Runner vs Lambda+Mangum) is still a Phase 0/1 decision.
"""
from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    RemovalPolicy,
    aws_dynamodb as dynamodb,
    aws_lambda as lambda_,
    aws_logs as logs,
    aws_sqs as sqs,
)
from constructs import Construct

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"


class DispatchStack(cdk.Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, stage: str = "dev", **kwargs
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Offers are short-lived; keep tables cheap to delete outside prod.
        removal = (
            RemovalPolicy.RETAIN if stage == "prod" else RemovalPolicy.DESTROY
        )

        self.jobs_table = dynamodb.Table(
            self,
            "JobsTable",
            table_name="instant-mechanic-jobs",
            partition_key=dynamodb.Attribute(
                name="job_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery=True,
            removal_policy=removal,
        )

        self.offers_table = dynamodb.Table(
            self,
            "OffersTable",
            table_name="instant-mechanic-offers",
            partition_key=dynamodb.Attribute(
                name="offer_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery=True,
            # Cleanup only. Expiry is enforced by the cascade, never by TTL.
            time_to_live_attribute="expires_at",
            removal_policy=removal,
        )
        # The mechanic's "my pending offers" screen queries this index.
        self.offers_table.add_global_secondary_index(
            index_name="mechanic_id-created_at",
            partition_key=dynamodb.Attribute(
                name="mechanic_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="created_at", type=dynamodb.AttributeType.NUMBER
            ),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        self.mechanics_table = dynamodb.Table(
            self,
            "MechanicsTable",
            table_name="instant-mechanic-mechanics",
            partition_key=dynamodb.Attribute(
                name="mechanic_id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=removal,
        )

        self.offer_dlq = sqs.Queue(
            self,
            "OfferTimerDLQ",
            queue_name="instant-mechanic-offer-timers-dlq",
            retention_period=Duration.days(14),
        )

        # Visibility timeout must exceed the worker's own timeout, otherwise a
        # slow tick is redelivered while it is still running.
        self.offer_timers = sqs.Queue(
            self,
            "OfferTimers",
            queue_name="instant-mechanic-offer-timers",
            visibility_timeout=Duration.seconds(60),
            retention_period=Duration.days(1),
            dead_letter_queue=sqs.DeadLetterQueue(
                max_receive_count=5, queue=self.offer_dlq
            ),
        )

        # Bedrock Agent tool actions (request_mechanic / get_job_status).
        # Asset root is backend/ so `app.dispatch` and `lambdas` import as-is.
        self.agent_actions = lambda_.Function(
            self,
            "AgentActionsFunction",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="lambdas.agent_actions.handler",
            code=lambda_.Code.from_asset(
                str(BACKEND_DIR),
                exclude=["app/tests", "app/tests/**", "scripts", "scripts/**", "**/__pycache__/**"],
            ),
            timeout=Duration.seconds(30),
            memory_size=512,
            log_retention=logs.RetentionDays.ONE_MONTH,
            environment={
                "DISPATCH_BACKEND": "dynamodb",
                # AWS_REGION is reserved by the Lambda runtime (auto-set).
                "JOBS_TABLE": self.jobs_table.table_name,
                "OFFERS_TABLE": self.offers_table.table_name,
                "MECHANICS_TABLE": self.mechanics_table.table_name,
                "OFFER_TIMER_QUEUE_URL": self.offer_timers.queue_url,
                # Signing secret is injected at deploy time via context/env;
                # empty keeps local synth working (agent never mints tokens).
                "DISPATCH_SIGNING_SECRET": self.node.try_get_context("signing_secret") or "",
            },
        )
        for table in (self.jobs_table, self.offers_table, self.mechanics_table):
            table.grant_read_write_data(self.agent_actions)
        self.offer_timers.grant_send_messages(self.agent_actions)

        cdk.CfnOutput(self, "JobsTableName", value=self.jobs_table.table_name)
        cdk.CfnOutput(self, "OffersTableName", value=self.offers_table.table_name)
        cdk.CfnOutput(self, "MechanicsTableName", value=self.mechanics_table.table_name)
        cdk.CfnOutput(self, "OfferTimerQueueUrl", value=self.offer_timers.queue_url)
        cdk.CfnOutput(self, "AgentActionsFunctionArn", value=self.agent_actions.function_arn)
