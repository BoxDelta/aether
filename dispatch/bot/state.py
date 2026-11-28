"""What the bot remembers between restarts (ADR-042 decisions 8 and 11): the Discord
interactions it has served (one issue per interaction) and when it made issues (5 an
hour). A small atomic mode-600 file in the bot's own state folder."""

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from dispatch.bot.config import STATE_DIR

STATE_FILE = STATE_DIR / "state.json"
MAX_PER_HOUR = 5
WINDOW_S = 3600.0
KEEP_SERVED_S = 24 * 3600.0
MAX_SERVED = 500


class BotStateError(Exception):
    """The state file is unreadable. The bot refuses tasks rather than risk repeating one."""


@dataclass
class BotState:
    served: dict[str, float] = field(default_factory=dict)  # interaction id -> time
    issued: list[float] = field(default_factory=list)  # times of recent issues

    def prune(self, now: float) -> None:
        self.issued = [t for t in self.issued if now - t < WINDOW_S]
        recent = {k: t for k, t in self.served.items() if now - t < KEEP_SERVED_S}
        newest = sorted(recent.items(), key=lambda item: item[1], reverse=True)[:MAX_SERVED]
        self.served = dict(newest)

    def already_served(self, interaction_id: int) -> bool:
        return str(interaction_id) in self.served

    def over_limit(self, now: float) -> bool:
        self.prune(now)
        return len(self.issued) >= MAX_PER_HOUR

    def record(self, interaction_id: int, now: float) -> None:
        """Count this task (issue made or attempted) and remember its interaction."""
        self.served[str(interaction_id)] = now
        self.issued.append(now)
        self.prune(now)


def load(path: Path = STATE_FILE) -> BotState:
    """A missing file is an empty state (first run); anything unreadable is an error."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return BotState()
    except (OSError, UnicodeDecodeError):
        raise BotStateError("the bot's state file cannot be read") from None
    try:
        data = json.loads(raw)
        served = {str(k): float(v) for k, v in data["served"].items()}
        issued = [float(t) for t in data["issued"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise BotStateError("the bot's state file is not valid") from None
    return BotState(served, issued)


def save(state: BotState, path: Path = STATE_FILE) -> None:
    """Atomic and mode 600: write a temp file in the same folder, then replace."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = json.dumps({"served": state.served, "issued": state.issued})
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def now() -> float:
    return time.time()
