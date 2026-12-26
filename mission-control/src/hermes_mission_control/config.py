from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MissionControlSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HERMES_",
        env_file=None,
        case_sensitive=False,
        extra="ignore",
    )

    hosted: bool = False
    vm2_projection: bool = False
    api_url: str
    orchestrator_token_file: Path
    data_root: Path = Path.home() / "Library/Application Support/Hermes Mission Control"
    knowledge_roots: str = ""
    host: str = "127.0.0.1"
    port: int = Field(default=8790, ge=1024, le=65535)
    request_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    projection_rebuild_timeout_seconds: float = Field(default=600.0, ge=30, le=3600)
    ingestion_timeout_seconds: float = Field(default=3600.0, ge=60, le=7200)
    upload_max_bytes: int = Field(default=104_857_600, ge=1024, le=104_857_600)
    research_inbox_directory: Optional[Path] = None  # noqa: UP045
    research_codex_binary: str = "codex"
    research_codex_home: Path = Path.home() / ".codex"
    research_codex_model: str = "gpt-6.3-astra"
    research_codex_timeout_seconds: float = Field(default=120, ge=30, le=600)
    overview_event_poll_seconds: float = Field(default=1, ge=1, le=60)
    overview_event_heartbeat_seconds: float = Field(default=15, ge=5, le=60)
    overview_event_replay_capacity: int = Field(default=128, ge=8, le=1024)
    overview_event_max_subscribers: int = Field(default=12, ge=1, le=64)
    overview_event_payload_max_bytes: int = Field(default=4096, ge=512, le=16384)

    @property
    def normalized_api_url(self) -> str:
        return self.api_url.rstrip("/")

    @property
    def allowed_knowledge_roots(self) -> tuple[Path, ...]:
        roots = []
        for value in self.knowledge_roots.split(os.pathsep):
            if value.strip():
                roots.append(Path(value).expanduser().resolve())
        return tuple(roots) or ((self.data_root / "sources").resolve(),)

    @property
    def database_path(self) -> Path:
        return self.data_root / "knowledge.sqlite3"

    @property
    def research_inbox_index_path(self) -> Path:
        return self.data_root / "research-inbox-sync-v1.json"

    @property
    def research_inbox_lock_path(self) -> Path:
        return self.data_root / "research-inbox-sync.lock"

    @property
    def research_inbox(self) -> Path:
        return (
            (self.research_inbox_directory or self.data_root / "research-inbox")
            .expanduser()
            .resolve()
        )

    def prepare(self) -> None:
        if self.hosted and self.vm2_projection:
            raise ValueError("A projection host cannot be its own client.")
        if self.host not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Mission Control must bind to a loopback address.")
        token_path = self.orchestrator_token_file.expanduser()
        if not token_path.is_file():
            raise ValueError("The orchestrator token file is unavailable.")
        if token_path.stat().st_mode & 0o077:
            raise ValueError("The orchestrator token file must have mode 0600.")
        if len(token_path.read_text(encoding="utf-8").strip()) < 20:
            raise ValueError("The orchestrator token file is empty or invalid.")
        self.data_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.data_root.chmod(0o700)
        self.research_inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.research_inbox.chmod(0o700)
        for category in (
            "books",
            "papers",
            "imported-prior-results",
            "governing",
        ):
            (self.research_inbox / category).mkdir(exist_ok=True, mode=0o700)
        if not self.knowledge_roots:
            self.allowed_knowledge_roots[0].mkdir(
                parents=True, exist_ok=True, mode=0o700
            )
        for root in self.allowed_knowledge_roots:
            if not root.is_dir():
                raise ValueError(f"Knowledge root is unavailable: {root}")

    def read_token(self) -> str:
        return (
            self.orchestrator_token_file.expanduser()
            .read_text(encoding="utf-8")
            .strip()
        )
