"""Single-tenant Entra v2 API. Distinguish human delegation and workload identities."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials


@dataclass(frozen=True)
class Actor:
    tenant: UUID
    subject: UUID
    client: UUID
    roles: frozenset[str]

    def require(self, *allowed: str) -> None:
        if not self.roles.intersection(allowed):
            raise HTTPException(403, "Insufficient role")


class Identity:
    def __init__(self, tenant: UUID, audience: UUID, browser: UUID):
        self.tenant = tenant
        self.audience = audience
        self.browser = browser
        self.issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
        self.keys = jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys", timeout=5
        )

    def authenticate(self, credential: HTTPAuthorizationCredentials) -> Actor:
        token = credential.credentials
        if len(token) > 16384:
            raise HTTPException(401, "Invalid token")
        try:
            key = self.keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=str(self.audience),
                options={
                    "require": ["exp", "iat", "nbf", "tid", "oid", "azp", "ver", "roles"],
                    "strict_aud": True,
                },
            )
            return self._actor(claims)
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError, KeyError) as exc:
            raise HTTPException(401, "Invalid token") from exc

    def _actor(self, c: dict[str, Any]) -> Actor:
        if c["tid"] != str(self.tenant) or c["ver"] != "2.0" or not isinstance(c["roles"], list):
            raise ValueError("Invalid tenant or roles")
        client = UUID(c["azp"])
        roles = frozenset(c["roles"])
        if c.get("idtyp") == "app":
            if "scp" in c or roles != {"Report.Runner"}:
                raise ValueError("Invalid workload")
        elif (
            client != self.browser
            or "Reports.Access" not in c.get("scp", "").split()
            or not roles
            or not roles <= {"Report.Admin", "Report.Steward", "Report.Editor", "Report.Observer"}
        ):
            raise ValueError("Invalid operator")
        return Actor(self.tenant, UUID(c["oid"]), client, roles)
