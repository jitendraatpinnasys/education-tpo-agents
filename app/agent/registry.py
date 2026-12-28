"""Tool definitions and the run recorder.

Every tool is registered once here with its definition; the panel reads these definitions, so the
panel never repeats them. Every call goes through Run.call, which records what the tool got, what it
returned and where the result went, so activity and logs come from one place.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import AgentRun


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    kind: str  # ai | rule | person | agent
    does: str
    gets: str
    returns: str
    passes_to: tuple[str, ...]
    fn: Callable


TOOLS: dict[str, Tool] = {}


def tool(id: str, name: str, kind: str, does: str, gets: str, returns: str, passes_to: tuple[str, ...] = ()):
    def register(fn):
        TOOLS[id] = Tool(id, name, kind, does, gets, returns, passes_to, fn)
        return fn

    return register


class Run:
    """One agent run. Steps are appended to agent_runs.steps as they happen."""

    def __init__(
        self,
        db: Session,
        trigger: str,
        *,
        job_id: int | None = None,
        application_id: int | None = None,
        now: datetime | None = None,
    ):
        self.db, self.now = db, now or datetime.now()
        self.row = AgentRun(
            job_id=job_id,
            application_id=application_id,
            trigger=trigger,
            status="running",
            steps=[],
            started_at=self.now,
        )
        db.add(self.row)
        db.flush()

    @classmethod
    def resume(cls, db: Session, row: AgentRun, now: datetime) -> "Run":
        run = cls.__new__(cls)
        run.db, run.row, run.now = db, row, now
        return run

    def _add(self, type: str, text: str, tool: str = "agent", output: str = "", level: str = "info"):
        step = {
            "at": self.now.isoformat(timespec="seconds"),
            "type": type,
            "tool": tool,
            "text": text,
            "output": output,
            "level": level,
        }
        self.row.steps = [*self.row.steps, step]  # reassign so the JSON change is saved

    def see(self, text: str):
        self._add("see", text)

    def think(self, text: str):
        self._add("think", text)

    def block(self, text: str):
        self._add("block", text, level="warn")

    def call(self, tool_id: str, label: str, *args, **kwargs):
        """Call a tool. The tool returns (result, one-line output for the log, level)."""
        result, output, level = TOOLS[tool_id].fn(*args, **kwargs)
        self._add("call", label, tool_id, output, level)
        return result

    def wait(self, pending: dict, text: str):
        self.row.pending = pending
        self.row.status = "waiting"
        self._add("wait", text, pending["tool"], level="warn")

    def finish(self, summary: str, status: str = "done"):
        if self.row.status != "waiting":
            self.row.status = status
        self.row.summary = summary
        self.row.finished_at = self.now
        self._add("done", summary, level="ok" if status == "done" else "error")
