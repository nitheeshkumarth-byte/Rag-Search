"""Resolve API credentials to one server-configured role."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re


TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}")
DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ApiIdentity:
    binding: str
    role: str


class ApiIdentities:
    def __init__(self, path, roles):
        self.path = path
        self.roles = roles
        self.load()

    def load(self):
        with self.path.open(encoding="utf-8") as source:
            credentials = json.load(source)
        if not isinstance(credentials, list):
            raise ValueError("The API identity registry must contain a list.")
        identities = {}
        for entry in credentials:
            if not isinstance(entry, dict) or entry.keys() != {"subject", "tokenSha256", "role"}:
                raise ValueError("Each API identity needs a subject, tokenSha256, and role.")
            subject, digest, role = (entry[key] for key in ("subject", "tokenSha256", "role"))
            if (not isinstance(subject, str) or not subject.strip() or len(subject) > 128
                    or not isinstance(digest, str) or not DIGEST.fullmatch(digest) or digest in identities
                    or not isinstance(role, str) or role not in self.roles):
                raise ValueError("Invalid or duplicate API identity.")
            binding = sha256(json.dumps([subject, role, digest]).encode()).hexdigest()
            identities[digest] = ApiIdentity(binding, role)
        return identities

    def resolve(self, authorization):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not TOKEN.fullmatch(token):
            return None
        return self.load().get(sha256(token.encode("ascii")).hexdigest())
