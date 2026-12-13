"""Version-bound block blobs for the publisher's dedicated private feed."""

from __future__ import annotations

from typing import Any

from .contract import Hold
from .publication import Edition


class AzureFeed:
    """Use an explicitly configured workload identity, never a supplied URL or key."""

    def __init__(self, account: str, container: str, name: str, client_id: str) -> None:
        import re

        from azure.identity import ManagedIdentityCredential
        from azure.storage.blob import BlobServiceClient

        if (
            not re.fullmatch("[a-z0-9]{3,24}", account)
            or not re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", container)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}\.csv", name)
        ):
            raise Hold("Unsupported Azure location")
        self._service = BlobServiceClient(
            f"https://{account}.blob.core.windows.net",
            credential=ManagedIdentityCredential(client_id=client_id),
            retry_total=0,
        )
        self._container = container
        self._name = name

    def _client(self, version: str | None = None) -> Any:
        return self._service.get_blob_client(self._container, self._name, version_id=version)

    def _read(self, version: str | None) -> Edition:
        from azure.core import MatchConditions

        client = self._client(version)
        p = client.get_blob_properties()
        if (
            not p.version_id
            or (version is not None and version != p.version_id)
            or p.blob_type != "BlockBlob"
            or p.size > 8388608
            or p.content_settings.content_encoding
        ):
            raise Hold("Need an unencoded versioned block blob")
        body = client.download_blob(
            etag=p.etag, match_condition=MatchConditions.IfNotModified
        ).readall()
        if len(body) != p.size:
            raise Hold("Incomplete Azure download")
        return Edition(p.version_id, p.etag, (p.metadata or {}).get("df_operation"), body)

    def current(self) -> Edition:
        return self._read(None)

    def get(self, version: str) -> Edition:
        return self._read(version)

    def replace(self, prior: Edition, operation: str, body: bytes) -> None:
        from azure.core import MatchConditions

        client = self._client()
        p = client.get_blob_properties()
        # Only dedicated, untagged feeds. Preserve non-DataForge metadata.
        if p.etag != prior.etag or p.version_id != prior.version or client.get_blob_tags():
            raise Hold("Changed or tagged blob")
        settings = p.content_settings
        settings.content_md5 = None
        client.upload_blob(
            body,
            overwrite=True,
            etag=prior.etag,
            match_condition=MatchConditions.IfNotModified,
            metadata={**(p.metadata or {}), "df_operation": operation},
            content_settings=settings,
        )
