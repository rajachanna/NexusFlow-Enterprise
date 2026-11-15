"""Configuration and explicit fail-closed secret policy."""
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    db_path: str
    signing_key: str
    max_payload_bytes: int = 65536
    webhook_window_seconds: int = 300
    max_steps: int = 64

    @classmethod
    def from_env(cls):
        signing_key = os.getenv("NF_SIGNING_KEY", "")
        if len(signing_key) < 32 or signing_key.startswith("REPLACE_WITH"):
            raise RuntimeError("Set NF_SIGNING_KEY to a strong random value of at least 32 characters")
        return cls(db_path=os.getenv("NF_DB_PATH", "./data/nexusflow.sqlite3"), signing_key=signing_key)

    def validate(self):
        if len(self.signing_key) < 32 or self.signing_key.startswith("REPLACE_WITH"):
            raise ValueError("signing_key must be a random value at least 32 characters long")
        if self.max_steps < 1 or self.max_steps > 128:
            raise ValueError("max_steps must be between 1 and 128")
        if self.max_payload_bytes < 256:
            raise ValueError("max_payload_bytes too small")
