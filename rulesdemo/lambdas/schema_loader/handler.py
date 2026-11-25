"""CloudFormation custom resource: load the schema and the demo data into Aurora, DynamoDB and S3 Vectors.

Runs through the RDS Data API, so the database needs no network path from here. Idempotent: the schema is applied
only when the table `refunds` does not exist. Role passwords are always (re)set from the role secrets.
The Aurora files (databases/aurora, with apply.py) are copied next to this file by the CDK construct.
"""
import hashlib
import json
import os
import sys
import time

import boto3

CLUSTER = os.environ["CLUSTER_ARN"]
ADMIN = os.environ["ADMIN_SECRET_ARN"]
DATABASE = os.environ["DATABASE"]
ROLE_SECRETS = json.loads(os.environ["ROLE_SECRETS"])  # {"agent_writer": arn, "approver": arn}
TABLE = os.environ["PREFS_TABLE"]
VECTOR_BUCKET = os.environ["VECTOR_BUCKET"]
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "aurora"))
import apply  # noqa: E402  databases/aurora/apply.py: every statement, in order, idempotent

rds = boto3.client("rds-data")
sm = boto3.client("secretsmanager")
ddb = boto3.client("dynamodb")


def run(sql):
    """One statement through the Data API. Aurora scales to zero: wait for it to resume instead of failing."""
    for attempt in range(40):
        try:
            return rds.execute_statement(resourceArn=CLUSTER, secretArn=ADMIN, database=DATABASE, sql=sql)
        except rds.exceptions.DatabaseResumingException:
            time.sleep(5)
    raise RuntimeError("database did not resume in time")


def embed(text, dim=8):
    """Deterministic fake embedding: enough for the demo, where the point is who may read which index."""
    h = hashlib.sha256(text.encode()).digest()
    return [round((b - 127.5) / 127.5, 4) for b in h[:dim]]


DOCS = {
    "standard": ["Refunds are possible within 30 days of purchase.", "Standard support answers within 2 business days."],
    "premium": ["Refunds are possible within 90 days of purchase.", "Premium support answers within 4 hours."],
}


def seed_vectors():
    s3v = boto3.client("s3vectors")  # needs a recent boto3; raises UnknownServiceError otherwise
    for index in ("policy-standard", "policy-premium", "policy-all"):
        tiers = ["standard", "premium"] if index == "policy-all" else [index.split("-")[1]]
        vectors = []
        for tier in tiers:
            for n, text in enumerate(DOCS[tier]):
                vectors.append({"key": "%s-%d" % (tier, n), "data": {"float32": embed(text)}, "metadata": {"tier": tier, "text": text}})
        s3v.put_vectors(vectorBucketName=VECTOR_BUCKET, indexName=index, vectors=vectors)


def on_event(event, context):
    if event["RequestType"] == "Delete":
        return {"PhysicalResourceId": event.get("PhysicalResourceId", "demo-data-loader")}
    # Everything is idempotent (roles, structure, access, rules, seed): apply it on every deployment.
    for stmt in apply.statements():
        run(stmt)
    for role, arn in ROLE_SECRETS.items():
        pw = json.loads(sm.get_secret_value(SecretId=arn)["SecretString"])["password"]
        run("ALTER ROLE %s LOGIN PASSWORD '%s'" % (role, pw.replace("'", "''")))
    for cid, text in (("C-100", "Prefers email, language it"), ("C-200", "Prefers phone, language en")):
        ddb.put_item(TableName=TABLE, Item={"customer_id": {"S": cid}, "preferences": {"S": text}})
    seed_vectors()
    return {"PhysicalResourceId": "demo-data-loader"}
