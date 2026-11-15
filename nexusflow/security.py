"""Authentication, tenant keys, webhook HMAC and bounded input helpers."""
import hashlib
import hmac
import json
import re
import secrets
import time

ID_RE = re.compile(r"^[a-zA-Z0-9_-]{2,100}$")
IDEM_RE = re.compile(r"^[a-zA-Z0-9_.:-]{6,120}$")


def new_id(prefix: str) -> str:
    return prefix + "_" + secrets.token_hex(12)


def issue_key() -> str:
    return "nxf_" + secrets.token_urlsafe(35)


def digest_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def verify_key(key: str, expected_digest: str) -> bool:
    return hmac.compare_digest(digest_key(key), expected_digest)


def workflow_secret(master: str, workflow_id: str) -> str:
    return hmac.new(master.encode(), b"nexusflow-webhook-v1:" + workflow_id.encode(), hashlib.sha256).hexdigest()


def sign_webhook(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256).hexdigest()


def verify_webhook(secret: str, timestamp: str | None, signature: str | None, body: bytes,
                   window: int = 300, now: float | None = None) -> bool:
    if not timestamp or not signature or not re.fullmatch(r"[0-9a-f]{64}", signature):
        return False
    if not re.fullmatch(r"[0-9]{10,12}", timestamp):
        return False
    ts = int(timestamp)
    now = time.time() if now is None else now
    if abs(ts - now) > window:
        return False
    return hmac.compare_digest(sign_webhook(secret, ts, body), signature)


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def safe_idempotency_key(value: str) -> bool:
    return bool(IDEM_RE.fullmatch(value))
