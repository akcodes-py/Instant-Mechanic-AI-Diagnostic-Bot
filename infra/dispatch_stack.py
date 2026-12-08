"""Phase 3 AWS infrastructure: three DynamoDB tables, the offer-timer queue
and its dead-letter queue.

Deploy with:

    cd infra
    python -m pip install -r requirements.txt
    cdk bootstrap          # once per account/region
    cdk deploy

Nothing here provisions compute yet - Phase 0/1 decide App Runner vs Lambda.
"""
from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    RemovalPolicy,
    aws_dynamodb as dynamodb,
    aws_sqs as sqs,
)
from constructs import Construct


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
        # Cleanup only. Expiry is enforced by the cascade, never by TTL.
        self.offers_table.add_time_to_live("expires_at")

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

        cdk.CfnOutput(self, "JobsTableName", value=self.jobs_table.table_name)
        cdk.CfnOutput(self, "OffersTableName", value=self.offers_table.table_name)
        cdk.CfnOutput(self, "MechanicsTableName", value=self.mechanics_table.table_name)
        cdk.CfnOutput(self, "OfferTimerQueueUrl", value=self.offer_timers.queue_url)
