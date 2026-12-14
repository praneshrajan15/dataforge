"""An outbound-only, single-enrollment worker with a closed command vocabulary."""

from collections.abc import Callable
from typing import Literal
from uuid import UUID

import httpx

from .continuous import Continuous
from .contract import Hold, Record
from .receiver import ConflictError
from .runner import Runner


class Job(Record):
    action: Literal["verify", "reconcile", "follow"]
    request: UUID
    lease: UUID


class Worker:
    token: Callable[[], str]

    def __init__(
        self,
        runner: Runner | Continuous,
        *,
        token: Callable[[], str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.local = runner
        c = runner.binding.coordinator
        if not c or not runner.connected():
            raise Hold("Connect to the approved local enrollment")
        if token is None:
            from azure.identity import ManagedIdentityCredential

            identity = ManagedIdentityCredential(client_id=str(c.client))
            self.token = lambda: identity.get_token(f"api://{c.audience}/.default").token
        else:
            self.token = token
        self.base = f"{c.origin}/api/{c.scope}/"
        self.transport = transport

    def _post(self, route: str, payload: object | None = None) -> bytes:
        if not self.local.connected():
            raise Hold("Disconnected")
        with (
            httpx.Client(
                transport=self.transport, follow_redirects=False, trust_env=False, timeout=10
            ) as client,
            client.stream(
                "POST",
                self.base + route,
                json=payload,
                headers={"Authorization": "Bearer " + self.token(), "Accept-Encoding": "identity"},
            ) as reply,
        ):
            reply.raise_for_status()
            data = bytearray()
            for chunk in reply.iter_bytes():
                if len(data) + len(chunk) > 2048:
                    raise Hold("Unexpected coordination response")
                data.extend(chunk)
            return bytes(data)

    def authorized(self) -> bool:
        return self._post("active") == b'{"active":true}'

    def once(self) -> str:
        """A retry reconciles local state first. The server never supplies write arguments."""
        raw = self._post("claim")
        if raw == b"null":
            return "idle"
        job = Job.model_validate_json(raw)
        context = {"request": str(job.request), "lease": str(job.lease)}

        def permitted() -> bool:
            return self._post("renew", context) == b'{"active":true}'

        if not permitted():
            raise Hold("No valid lease")
        try:
            if job.action == "verify":
                result = self.local.verify()
            elif job.action == "follow" and not isinstance(self.local, Continuous):
                result = "held"
            elif job.action == "follow" and not self.local.enabled():
                result = self.local.verify()
            else:
                result = self.local.run(authorized=permitted)
        except (ValueError, FileNotFoundError, ConflictError):
            result = "held"
        receipt: dict[str, object] = {**context, "result": result}
        if isinstance(self.local, Continuous) and self.local.binding.share_progress:
            receipt["progress"] = self.local.progress()
        if self._post("finish", receipt) != b'{"accepted":true}':
            raise Hold("Unacknowledged result")
        return result
