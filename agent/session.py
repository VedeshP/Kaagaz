"""Server-side conversation state, keyed by session id (in memory, mirrored to data/sessions/)."""

from __future__ import annotations

import json
import secrets
import threading
from dataclasses import asdict, dataclass, field
from typing import Any

from common.masking import mask

from . import config

STAGES = ("start", "collecting_answers", "collecting_documents", "prechecking", "ready", "submitted")


@dataclass
class Session:
    id: str
    lang: str = "hi"
    service_id: str | None = None
    goal_service: str | None = None  # e.g. widow_pension while its prerequisite is being done
    stage: str = "start"
    answers: dict[str, Any] = field(default_factory=dict)
    # doc_id -> {"image_id", "fields", "confidence", "low_confidence", "doc_type_matches", ...}
    documents: dict[str, dict] = field(default_factory=dict)
    prerequisite_refs: dict[str, dict] = field(default_factory=dict)
    last_precheck: dict | None = None
    application: dict | None = None
    pdf_url: str | None = None
    history: list[dict] = field(default_factory=list)

    def document_fields(self) -> dict[str, dict]:
        return {k: v.get("fields", {}) for k, v in self.documents.items()}

    def state_block(self, extra: dict | None = None) -> str:
        """Compact state the model sees at the top of each user message."""
        docs = {k: {"fields": v.get("fields", {}), "low_confidence": v.get("low_confidence", [])}
                for k, v in self.documents.items()}
        pre = None
        if self.last_precheck:
            pre = {"ok": self.last_precheck.get("ok"), "errors": self.last_precheck.get("errors"),
                   "warnings": self.last_precheck.get("warnings"),
                   "open_issues": [i["reason"] for i in self.last_precheck.get("issues", [])][:8]}
        state = {"service_id": self.service_id, "goal_service": self.goal_service, "stage": self.stage,
                 "answers": self.answers,
                 "documents": docs, "last_precheck": pre,
                 "application_id": (self.application or {}).get("id")} | (extra or {})
        return "[STATE] " + json.dumps(mask(state), ensure_ascii=False, separators=(",", ":"))

    def public(self) -> dict:
        """What the web app gets (no model history)."""
        d = asdict(self)
        d.pop("history")
        return mask(d)


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(self, lang: str = "hi") -> Session:
        s = Session(id=secrets.token_urlsafe(9), lang=lang)
        with self._lock:
            self._sessions[s.id] = s
        return s

    def get(self, session_id: str) -> Session | None:
        if session_id in self._sessions:
            return self._sessions[session_id]
        path = config.SESSIONS_DIR / f"{session_id}.json"
        if session_id.replace("-", "").replace("_", "").isalnum() and path.exists():
            s = Session(**json.loads(path.read_text(encoding="utf-8")))
            self._sessions[s.id] = s
            return s
        return None

    def save(self, s: Session) -> None:
        config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        (config.SESSIONS_DIR / f"{s.id}.json").write_text(
            json.dumps(asdict(s), ensure_ascii=False, default=str), encoding="utf-8")


store = SessionStore()
