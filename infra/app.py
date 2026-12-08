#!/usr/bin/env python3
"""CDK entry point. `cdk deploy -c stage=prod` keeps tables on stack delete."""
import aws_cdk as cdk

from dispatch_stack import DispatchStack

app = cdk.App()
stage = app.node.try_get_context("stage") or "dev"

DispatchStack(
    app,
    f"InstantMechanicDispatch-{stage}",
    stage=stage,
    env=cdk.Environment(
        account=app.node.try_get_context("account"),
        region=app.node.try_get_context("region") or "ap-south-1",
    ),
    description="Phase 3 dispatch: jobs/offers/mechanics tables and offer timers",
)

app.synth()
