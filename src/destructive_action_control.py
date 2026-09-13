from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional


class ToolTier(str, Enum):
    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"


class Decision(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"


DEFAULT_CONFIG_PATH = Path(__file__).parent / "tool_classification.json"


class ToolClassifier:
    def __init__(self, config_path: Path = DEFAULT_CONFIG_PATH):
        self._mapping: dict[str, ToolTier] = {}
        self._load(config_path)

    def _load(self, config_path: Path) -> None:
        with open(config_path, "r") as f:
            raw = json.load(f)
        for tool_name, tier in raw.items():
            self._mapping[tool_name] = ToolTier(tier)

    def classify(self, tool_name: str) -> ToolTier:
        if tool_name not in self._mapping:
            raise ValueError(
                f"Tool '{tool_name}' has no classification. "
                "Every tool must be explicitly classified before it can be called."
            )
        return self._mapping[tool_name]


@dataclass
class LogEntry:
    timestamp: float
    request_id: str
    agent_id: str
    user_id: str
    team_id: str
    tool_name: str
    tier: ToolTier
    decision: Decision
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "request_id": self.request_id,
            "agent_id": self.agent_id,
            "user_id": self.user_id,
            "team_id": self.team_id,
            "tool_name": self.tool_name,
            "tier": self.tier.value,
            "decision": self.decision.value,
            "detail": self.detail,
        }


class ForensicLog:
    def __init__(self):
        self._entries: list[LogEntry] = []

    def record(self, entry: LogEntry) -> None:
        self._entries.append(entry)

    def entries_for(self, agent_id: str, user_id: str) -> list[LogEntry]:
        return [e for e in self._entries if e.agent_id == agent_id and e.user_id == user_id]

    def all_entries(self) -> list[LogEntry]:
        return list(self._entries)


class BudgetStore:
    def __init__(self):
        self._calls: dict[tuple[str, str], list[float]] = {}
        self._blocked: dict[tuple[str, str], bool] = {}

    def record_destructive_call(self, agent_id: str, user_id: str, timestamp: float) -> None:
        key = (agent_id, user_id)
        self._calls.setdefault(key, []).append(timestamp)

    def count_in_window(self, agent_id: str, user_id: str, now: float, window_seconds: int) -> int:
        key = (agent_id, user_id)
        calls = self._calls.get(key, [])
        cutoff = now - window_seconds
        recent = [t for t in calls if t >= cutoff]
        self._calls[key] = recent
        return len(recent)

    def is_blocked(self, agent_id: str, user_id: str) -> bool:
        return self._blocked.get((agent_id, user_id), False)

    def set_blocked(self, agent_id: str, user_id: str, blocked: bool) -> None:
        self._blocked[(agent_id, user_id)] = blocked

    def reset(self, agent_id: str, user_id: str) -> None:
        key = (agent_id, user_id)
        self._calls[key] = []
        self._blocked[key] = False


class DestructiveActionGate:
    def __init__(
        self,
        classifier: Optional[ToolClassifier] = None,
        budget_store: Optional[BudgetStore] = None,
        forensic_log: Optional[ForensicLog] = None,
        destructive_limit: int = 10,
        window_seconds: int = 3600,
    ):
        self.classifier = classifier or ToolClassifier()
        self.budget_store = budget_store or BudgetStore()
        self.forensic_log = forensic_log or ForensicLog()
        self.destructive_limit = destructive_limit
        self.window_seconds = window_seconds

    def check_call(
        self,
        agent_id: str,
        user_id: str,
        team_id: str,
        tool_name: str,
        request_id: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Decision:
        now = now if now is not None else time.time()
        request_id = request_id or str(uuid.uuid4())
        tier = self.classifier.classify(tool_name)

        if tier != ToolTier.DESTRUCTIVE:
            self.forensic_log.record(
                LogEntry(now, request_id, agent_id, user_id, team_id, tool_name, tier, Decision.ALLOW)
            )
            return Decision.ALLOW

        if self.budget_store.is_blocked(agent_id, user_id):
            self.forensic_log.record(
                LogEntry(
                    now, request_id, agent_id, user_id, team_id, tool_name, tier, Decision.BLOCK,
                    detail="destructive budget already exceeded; awaiting explicit reset",
                )
            )
            return Decision.BLOCK

        count = self.budget_store.count_in_window(agent_id, user_id, now, self.window_seconds)

        if count >= self.destructive_limit:
            self.budget_store.set_blocked(agent_id, user_id, True)
            self.forensic_log.record(
                LogEntry(
                    now, request_id, agent_id, user_id, team_id, tool_name, tier, Decision.BLOCK,
                    detail=f"destructive limit of {self.destructive_limit} per {self.window_seconds}s exceeded",
                )
            )
            return Decision.BLOCK

        self.budget_store.record_destructive_call(agent_id, user_id, now)
        self.forensic_log.record(
            LogEntry(now, request_id, agent_id, user_id, team_id, tool_name, tier, Decision.ALLOW)
        )
        return Decision.ALLOW

    def reset(self, agent_id: str, user_id: str, resetter_id: str, now: Optional[float] = None) -> None:
        now = now if now is not None else time.time()
        self.budget_store.reset(agent_id, user_id)
        self.forensic_log.record(
            LogEntry(
                now, str(uuid.uuid4()), agent_id, user_id, "n/a", "n/a", ToolTier.DESTRUCTIVE, Decision.ALLOW,
                detail=f"budget reset by {resetter_id}",
            )
        )