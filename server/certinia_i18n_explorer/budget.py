"""Hard limits on one run, enforced by the server.

Three limits: tool calls, screenshots and wall-clock time. From 90% of any limit
every tool result tells the agent to wrap up. Once a limit reaches 100% only
report_finding and finish are accepted, so no confirmed finding is lost. finish stops
the budget: what comes after it (the language restore) uses none of it.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Callable

WRAP_UP_AT = 0.9


@dataclass(frozen=True)
class Limits:
    max_tool_calls: int = 200
    max_screenshots: int = 35
    max_minutes: float = 25.0

    def as_dict(self) -> dict[str, float]:
        return {
            "max_tool_calls": self.max_tool_calls,
            "max_screenshots": self.max_screenshots,
            "max_minutes": self.max_minutes,
        }


@dataclass
class Budget:
    limits: Limits
    clock: Callable[[], float] = time.monotonic
    tool_calls: int = 0
    screenshots: int = 0
    started: float = field(default=0.0)
    exhausted: str | None = None  # the key of the first limit that reached 100%
    wrap_up: dict[str, Any] | None = None  # the first wrap-up message the agent got
    stopped: float | None = None  # the clock at finish

    def __post_init__(self) -> None:
        self.started = self.clock()

    def minutes(self) -> float:
        return ((self.clock() if self.stopped is None else self.stopped) - self.started) / 60.0

    def stop(self) -> None:
        """finish was called: the minutes stand still, and no limit is reached or wrapped up any more."""
        if self.stopped is None:
            self.stopped = self.clock()

    def usage(self) -> dict[str, tuple[float, float]]:
        lim = self.limits
        return {
            "tool_calls": (self.tool_calls, lim.max_tool_calls),
            "screenshots": (self.screenshots, lim.max_screenshots),
            "time": (self.minutes(), lim.max_minutes),
        }

    def wrap_up_limit(self) -> str | None:
        """The first limit at or above 90%, or None."""
        if self.stopped is not None:
            return None
        for key, (used, cap) in self.usage().items():
            if cap and used >= WRAP_UP_AT * cap:
                return key
        return None

    def record_wrap_up(self, limit: str) -> None:
        """The agent is told to wrap up. The first message stays: another limit can reach 90% later."""
        if self.wrap_up is None:
            self.wrap_up = {"limit": limit, "tool_call": self.tool_calls, "minutes": round(self.minutes(), 2)}

    def check_exhausted(self) -> str | None:
        """Mark and return the first limit at 100% (sticky once set)."""
        if self.exhausted is None and self.stopped is None:
            for key, (used, cap) in self.usage().items():
                if cap and used >= cap:
                    self.exhausted = key
                    break
        return self.exhausted

    def snapshot(self) -> dict[str, float | str | None]:
        return {
            "tool_calls": self.tool_calls,
            "screenshots": self.screenshots,
            "minutes": round(self.minutes(), 2),
            "exhausted": self.exhausted,
        }
