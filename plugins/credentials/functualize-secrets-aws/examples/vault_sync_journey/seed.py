"""Put the example's two secrets into a LOCAL AWS emulator.

Refuses to run unless AWS_ENDPOINT_URL points somewhere: this script writes,
and it must never write to a real AWS account by accident.

    python seed.py
"""

import os
import sys

import boto3

DB_PASSWORD = "example-db-password-7d1f"  # gitleaks:allow
API_TOKEN = "example-api-token-c42e"  # gitleaks:allow


def _main() -> int:
    endpoint = os.environ.get("AWS_ENDPOINT_URL")
    if not endpoint:
        print(
            "Refusing: set AWS_ENDPOINT_URL to a local emulator first.", file=sys.stderr
        )
        return 2
    sm = boto3.client("secretsmanager", endpoint_url=endpoint)
    ssm = boto3.client("ssm", endpoint_url=endpoint)
    name = "functualize-example/db-password"
    try:
        sm.create_secret(Name=name, SecretString=DB_PASSWORD)
    except sm.exceptions.ResourceExistsException:
        sm.put_secret_value(SecretId=name, SecretString=DB_PASSWORD)
    ssm.put_parameter(
        Name="/functualize-example/api-token",
        Value=API_TOKEN,
        Type="SecureString",
        Overwrite=True,
    )
    print(f"seeded {name} and /functualize-example/api-token at {endpoint}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
