"""Common internal schema every source adapter produces."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Prompt:
    ts: datetime
    text: str


@dataclass
class Commit:
    ts: datetime
    sha: str | None
    message: str


@dataclass
class FileEdit:
    ts: datetime
    path: str


@dataclass
class Session:
    """One agent conversation, normalized. All timestamps are timezone-aware."""

    source: str
    id: str
    cwd: str
    title: str | None = None
    branch: str | None = None
    automated: bool = False
    activity: list[datetime] = field(default_factory=list)
    prompts: list[Prompt] = field(default_factory=list)
    tools: list[tuple[datetime, str]] = field(default_factory=list)
    edits: list[FileEdit] = field(default_factory=list)
    commits: list[Commit] = field(default_factory=list)
