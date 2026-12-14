"""Explicitly invoked proof on one dedicated, disposable Azure container."""

import os
import re
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from dataforge.reports.continuous import Continuous
from dataforge.reports.contract import Hold
from dataforge.reports.receiver import Release
from tests.reports.reference import expected
from tests.reports.test_continuous import Publisher, move_week


@pytest.mark.parametrize("case", ["weekly", "families"])
def test_versioned_delivery(tmp_path, monkeypatch, case):
    from azure.core.exceptions import ResourceModifiedError
    from azure.identity import AzureCliCredential
    from azure.storage.blob import BlobServiceClient

    account = os.environ["DF_TRIAL_STORAGE"]
    assert re.fullmatch("dfproof[0-9a-f]{12}", account)
    credential = AzureCliCredential()
    client = BlobServiceClient(
        f"https://{account}.blob.core.windows.net", credential=credential, retry_total=0
    )
    name = f"{case}-{uuid4().hex}.csv"
    blob = client.get_blob_client("synthetic", name)
    backend = Continuous._storage
    s = Publisher(tmp_path, monkeypatch, case)
    # Use the federated CI principal in place of the container's managed identity.
    # Restore the real production storage construction and keep every I/O call live.
    monkeypatch.setattr(Continuous, "_storage", backend)
    monkeypatch.setattr("azure.identity.ManagedIdentityCredential", lambda client_id: credential)
    seeded = blob.upload_blob(s.issued, overwrite=False, metadata={"source": "synthetic"})
    version = seeded["version_id"]
    assert version
    s.feed = "live_" + s.feed
    s.contract = s.contract.model_copy(update={"feed": s.feed})
    s.grant = s.grant.model_copy(
        update={
            "account": account,
            "container": "synthetic",
            "name": name,
            "first_version": version,
        }
    )
    (tmp_path / "contract.json").write_text(s.contract.model_dump_json())
    (tmp_path / "recurring.json").write_text(s.grant.model_dump_json())
    store = s.runner()._storage()
    s.original = store.get(version)
    s.writer.promote(Release(s.feed, version, "original", None, s.issued))
    packet = s.send(1, None)
    runner = s.enroll()
    assert runner.run() == "delivered"
    revised = store.current()
    assert revised.version != version and revised.etag != s.original.etag
    assert blob.get_blob_properties().metadata["source"] == "synthetic"
    assert s.reader.read(s.feed).matches(revised.version, expected(s.case, "revised"))
    assert s.runner().run() == "delivered" and store.current() == revised
    assert s.runner().run(recover=True, confirmation=packet) == "recovered"
    restored = store.current()
    assert len({version, revised.version, restored.version}) == 3
    assert blob.download_blob().readall() == restored.body == s.issued
    assert store.get(version) == s.original and store.get(revised.version) == revised
    assert s.reader.read(s.feed).matches(restored.version, expected(s.case, "issued"))
    if case == "weekly":
        # Advance the publisher while the subscriber still serves the restoration.
        # Preserve a disjoint calendar and avoid reinstating withdrawn values.
        fresh = move_week(s.issued)
        result = blob.upload_blob(fresh, overwrite=True)
        s.original = store.get(result["version_id"])
        s.send(2, packet, period=date(2026, 9, 19), facts=move_week(s.source.encode()).decode())
        assert s.runner().run() == "delivered"
        assert s.reader.read(s.feed).rows["mean4", "2026-09-19"] == 204000
    live = store.current()
    # Put an independent write between the adapter's last read and conditional PUT.
    competing = blob.upload_blob
    original_client = store._client

    def interleave(target=None):
        active = original_client(target)
        send = active.upload_blob

        def interrupted(*args, **kwargs):
            competing(live.body, overwrite=True, metadata={"source": "independent"})
            return send(*args, **kwargs)

        active.upload_blob = interrupted
        return active

    with monkeypatch.context() as race:
        race.setattr(store, "_client", interleave)
        with pytest.raises(ResourceModifiedError) as refusal:
            store.replace(live, "stale", s.issued)
        assert refusal.value.status_code == 412
    assert blob.get_blob_properties().metadata == {"source": "independent"}
    assert runner.verify() == "drift"
    blob.set_blob_tags({"hold": "yes"})
    with pytest.raises(Hold, match="tagged"):
        store.replace(store.current(), "blocked", s.issued)
    assert blob.get_blob_tags() == {"hold": "yes"}
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as report:
        report.write(
            f"- {case} verified on Azure Blob and disposable PostgreSQL. "
            "Recovery, immutable readback, tag refusal and HTTP 412 passed.\n"
        )
