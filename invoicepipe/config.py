"""Settings, all from environment variables. See .env.example."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


def _masks(text: str) -> frozenset[str]:
    """A misspelt name must not quietly send what was meant to be hidden."""
    names = frozenset(x.strip().lower() for x in text.split(",") if x.strip() and x.strip().lower() not in ("off", "none"))
    if unknown := names - {"accounts", "emails", "phones"}:
        raise SystemExit(f"MASK_BEFORE_SENDING does not know {', '.join(sorted(unknown))}. Use accounts, emails, phones or off.")
    return names


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT / 'var' / 'invoices.db'}")
    storage: Path = field(default_factory=lambda: Path(os.environ.get("STORAGE_DIR") or ROOT / "var" / "files"))
    max_file_mb: int = field(default_factory=lambda: _int("MAX_FILE_MB", 15))
    max_pages: int = field(default_factory=lambda: _int("MAX_PAGES", 20))
    read_timeout: int = field(default_factory=lambda: _int("READ_TIMEOUT_SECONDS", 120))
    ocr_threads: int = field(default_factory=lambda: _int("OCR_THREADS", 4))
    buyer_name: str = field(default_factory=lambda: os.environ.get("BUYER_NAME") or "Quillfennel Interiors Inc.")
    as_of: str = field(default_factory=lambda: os.environ.get("AS_OF_DATE") or "")
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL") or "")
    llm_effort: str = field(default_factory=lambda: os.environ.get("LLM_EFFORT") or "")
    masks: frozenset[str] = field(default_factory=lambda: _masks(os.environ.get("MASK_BEFORE_SENDING", "accounts,emails,phones")))
    ledger: str = field(default_factory=lambda: (os.environ.get("LEDGER") or "demo").strip().lower())
    ledger_url: str = field(default_factory=lambda: os.environ.get("LEDGER_URL") or "http://127.0.0.1:8231")

    allowed_hosts: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in (os.environ.get("ALLOWED_HOSTS") or "127.0.0.1,localhost").split(",") if x.strip()))

    @property
    def today(self) -> date:
        return date.fromisoformat(self.as_of) if self.as_of else date.today()
