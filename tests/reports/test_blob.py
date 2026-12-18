"""Exercise the actual Blob SDK's serialized requests. No Azure account or network."""

from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from dataforge.reports.blob import AzureFeed
from dataforge.reports.contract import Hold


def test_wire(monkeypatch):
    identity = pytest.importorskip("azure.identity")
    import requests
    from azure.core.credentials import AccessToken
    from azure.core.exceptions import HttpResponseError
    from urllib3.response import HTTPResponse

    monkeypatch.setattr(
        identity,
        "ManagedIdentityCredential",
        lambda **kwargs: SimpleNamespace(
            get_token=lambda *args, **kwargs: AccessToken("test", 4102444800)
        ),
    )
    content = b"series,period,value\na,2026-01-01,1\n"
    version = "2026-01-01T00:00:00.0000000Z"
    etag = '"0xABC"'
    headers = {
        "Content-Length": str(len(content)),
        "Content-Type": "text/csv",
        "x-ms-blob-type": "BlockBlob",
        "x-ms-version-id": version,
        "ETag": etag,
        "x-ms-meta-owner": "fixture",
        "Last-Modified": "Thu, 01 Jan 2026 00:00:00 GMT",
    }
    sent = []

    def send(session, request, **kwargs):
        url = urlsplit(request.url)
        assert url.hostname == "example.blob.core.windows.net" and url.path == "/feed/weekly.csv"
        q = parse_qs(url.query)
        sent.append((request.method, q))
        response = requests.Response()
        response.status_code = 200
        response.request = request
        response.url = request.url
        response.headers.update(headers)
        body = b""
        if request.method == "GET" and q.get("comp") == ["tags"]:
            body = b'<?xml version="1.0" encoding="utf-8"?><Tags><TagSet/></Tags>'
            response.headers.update(
                {"Content-Type": "application/xml", "Content-Length": str(len(body))}
            )
        elif request.method == "GET":
            assert request.headers.get("If-Match") == etag
            body = content
            response.status_code = 206
            response.headers["Content-Range"] = f"bytes 0-{len(body) - 1}/{len(body)}"
        elif request.method == "PUT":
            assert request.headers["If-Match"] == etag
            assert request.headers["x-ms-meta-df_operation"] == "published"
            assert request.headers["x-ms-meta-owner"] == "fixture"
            assert request.headers["x-ms-blob-type"] == "BlockBlob"
            assert request.body == content
            response.status_code = 412
            response.headers.update({"x-ms-error-code": "ConditionNotMet", "Content-Length": "0"})
        else:
            assert request.method == "HEAD"
        response.raw = HTTPResponse(
            body=BytesIO(body),
            status=response.status_code,
            headers=response.headers,
            preload_content=False,
            request_method=request.method,
        )
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    store = AzureFeed("example", "feed", "weekly.csv", "identifier")
    original = store.get(version)
    assert original.body == content and original.version == version
    assert sent == [("HEAD", {"versionid": [version]}), ("GET", {"versionid": [version]})]
    assert store.current() == original
    with pytest.raises(HttpResponseError) as failure:
        store.replace(original, "published", content)
    assert failure.value.status_code == 412
    assert sum(method == "PUT" for method, _ in sent) == 1
    headers.pop("x-ms-version-id")
    with pytest.raises(Hold):
        store.current()
