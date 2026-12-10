#!/usr/bin/env python3
"""Provision the Bedrock Agent for Instant Mechanic (idempotent-ish).

Creates (or reuses by name):
- IAM role ``InstantMechanicBedrockAgentRole`` (bedrock.amazonaws.com trust,
  InvokeModel on the chosen foundation model + InvokeFunction on the actions Lambda)
- Bedrock Agent ``instant-mechanic-agent`` with the dispatch action group
  pointing at ``BEDROCK_AGENT_LAMBDA_ARN``
- Agent alias ``prod``

Prerequisites (Console, one-time):
- Account signed up for AWS services + ap-south-1 enabled
- Anthropic use-case form submitted if BEDROCK_AGENT_MODEL_ID is a Claude model
  (default below is Amazon Nova Lite APAC profile, which needs no form)

Usage:
    set BEDROCK_AGENT_LAMBDA_ARN=arn:aws:lambda:...
    python backend/scripts/create_bedrock_agent.py [--dry-run]

Then set on the API: AI_PROVIDER=bedrock-agent, BEDROCK_AGENT_ID=<id>,
BEDROCK_AGENT_ALIAS_ID=<alias id>.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

AGENT_NAME = "instant-mechanic-agent"
ROLE_NAME = "InstantMechanicBedrockAgentRole"
ACTION_GROUP_NAME = "dispatch-actions"
ALIAS_NAME = "prod"

INSTRUCTION = (
    "You are IM Buddy, a senior automobile technician for Instant Mechanic "
    "(Delhi NCR roadside assistance). Be concise, practical, and safety-first. "
    "Only answer car/mechanical topics. Never invent prices, ETAs, mechanic "
    "names, or guaranteed outcomes. Always recommend in-person inspection for "
    "uncertain or safety-critical issues. If symptoms suggest an unsafe vehicle "
    "(smoke, fire, fuel leak, brake failure, overheating, steering loss), tell "
    "the user to stop safely and call +91 6392077642. "
    "When the driver asks for a mechanic, ask for their location (latitude and "
    "longitude, or a landmark to convert) and the service needed, then call "
    "request_mechanic. Use get_job_status to report progress. Never claim a "
    "mechanic is coming unless request_mechanic returned an offer."
)

FUNCTION_SCHEMA = {
    "functions": [
        {
            "name": "request_mechanic",
            "description": "Create a roadside-assistance job and offer it to the nearest online mechanic with the needed skill. Returns job status and the current offer (no accept token).",
            "parameters": {
                "skill": {"type": "string", "description": "One of battery_jumpstart, flat_tyre, towing, fuel_delivery, key_lockout, general_repair, inspection"},
                "lat": {"type": "number", "description": "Driver latitude, e.g. 28.4595"},
                "lng": {"type": "number", "description": "Driver longitude, e.g. 77.0266"},
                "session_id": {"type": "string", "description": "Optional chat session id"},
            },
            "required": ["skill", "lat", "lng"],
        },
        {
            "name": "get_job_status",
            "description": "Get the current status of a mechanic job by job_id.",
            "parameters": {
                "job_id": {"type": "string", "description": "Job id returned by request_mechanic"},
            },
            "required": ["job_id"],
        },
    ]
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and exit")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-south-1"))
    parser.add_argument("--model-id", default=os.environ.get("BEDROCK_AGENT_MODEL_ID", "apac.amazon.nova-lite-v1:0"))
    args = parser.parse_args()

    lambda_arn = os.environ.get("BEDROCK_AGENT_LAMBDA_ARN", "")
    if args.dry_run:
        print(json.dumps({
            "agent_name": AGENT_NAME, "model_id": args.model_id, "region": args.region,
            "role_name": ROLE_NAME, "action_group": ACTION_GROUP_NAME,
            "lambda_arn": lambda_arn or "<set BEDROCK_AGENT_LAMBDA_ARN>",
            "functions": [f["name"] for f in FUNCTION_SCHEMA["functions"]],
        }, indent=2))
        return 0
    if not lambda_arn:
        print("BEDROCK_AGENT_LAMBDA_ARN is required (deploy infra/ first).", file=sys.stderr)
        return 2

    import boto3
    from botocore.exceptions import ClientError

    iam = boto3.client("iam")
    bedrock = boto3.client("bedrock-agent", region_name=args.region)

    # --- IAM role -----------------------------------------------------------
    try:
        role = iam.get_role(RoleName=ROLE_NAME)["Role"]
        role_arn = role["Arn"]
        print(f"reusing role {ROLE_NAME}")
    except ClientError:
        trust = {
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Principal": {"Service": "bedrock.amazonaws.com"},
                "Action": "sts:AssumeRole",
            }],
        }
        role_arn = iam.create_role(
            RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust),
            Description="Instant Mechanic Bedrock Agent",
        )["Role"]["Arn"]
        print(f"created role {ROLE_NAME}")
    iam.put_role_policy(
        RoleName=ROLE_NAME,
        PolicyName="InstantMechanicAgentPolicy",
        PolicyDocument=json.dumps({
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": "bedrock:InvokeModel",
                 "Resource": f"arn:aws:bedrock:{args.region}:*:foundation-model/*"},
                {"Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": lambda_arn},
            ],
        }),
    )

    # --- Agent --------------------------------------------------------------
    agent_id = None
    for page in bedrock.get_paginator("list_agents").paginate():
        for a in page.get("agentSummaries", []):
            if a.get("agentName") == AGENT_NAME:
                agent_id = a["agentId"]
    if agent_id:
        print(f"reusing agent {agent_id}")
    else:
        agent_id = bedrock.create_agent(
            agentName=AGENT_NAME,
            foundationModel=args.model_id,
            instruction=INSTRUCTION,
            agentResourceRoleArn=role_arn,
            idleSessionTTLInSeconds=1800,
        )["agent"]["agentId"]
        print(f"created agent {agent_id}")

    bedrock.create_action_group(
        agentId=agent_id,
        actionGroupName=ACTION_GROUP_NAME,
        functionSchema={"inlineSchema": json.dumps(FUNCTION_SCHEMA)},
        actionGroupExecutor={"lambda": lambda_arn},
    )
    bedrock.prepare_agent(agentId=agent_id)
    alias_id = bedrock.create_agent_alias(
        agentId=agent_id, agentAliasName=ALIAS_NAME,
    )["agentAlias"]["agentAliasId"]

    print("\nSet on the API:")
    print(f"AI_PROVIDER=bedrock-agent")
    print(f"BEDROCK_AGENT_ID={agent_id}")
    print(f"BEDROCK_AGENT_ALIAS_ID={alias_id}")
    print(f"AWS_REGION={args.region}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
