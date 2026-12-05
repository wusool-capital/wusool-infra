"""Refresh tokens in AWS Secrets Manager, one secret per person."""

import asyncio
from uuid import UUID

import boto3
from botocore.exceptions import ClientError


class SecretsManagerVault:
    def __init__(self, prefix: str, region: str) -> None:
        self._prefix = prefix.rstrip("/")
        self._client = boto3.client("secretsmanager", region_name=region)

    async def put(self, core_user_id: UUID, refresh_token: str) -> str:
        return await asyncio.to_thread(self._put, f"{self._prefix}/{core_user_id}", refresh_token)

    def _put(self, name: str, refresh_token: str) -> str:
        try:
            return str(self._client.create_secret(Name=name, SecretString=refresh_token)["ARN"])
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceExistsException":
                raise
        # A reconnect: the secret is already there, so replace its value.
        return str(self._client.put_secret_value(SecretId=name, SecretString=refresh_token)["ARN"])

    async def get(self, secret_arn: str) -> str | None:
        return await asyncio.to_thread(self._get, secret_arn)

    def _get(self, secret_arn: str) -> str | None:
        try:
            value = self._client.get_secret_value(SecretId=secret_arn).get("SecretString")
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ResourceNotFoundException":
                return None
            raise
        return str(value) if value else None

    async def delete(self, secret_arn: str) -> None:
        await asyncio.to_thread(self._delete, secret_arn)

    def _delete(self, secret_arn: str) -> None:
        try:
            # No recovery window: a reconnect reuses the name, and the token must really go.
            self._client.delete_secret(SecretId=secret_arn, ForceDeleteWithoutRecovery=True)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
