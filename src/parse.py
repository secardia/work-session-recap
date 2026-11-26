"""Turn normalized sessions into one JSON document per local day."""

import json
import os
import shutil
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path

from model import Session
from sources import claude

IDLE_GAP = timedelta(minutes=20)  # work block: pauses up to this are ignored
MOMENT_GAP = timedelta(minutes=2)  # moment: a turn starting at most 2 minutes after the previous ended joins it
PROMPT_MAX_CHARS = 600
SCHEMA_VERSION = 10
KEEP_DAYS = 30  # day files older than this are deleted


def data_dir() -> Path:
    base = (
        os.environ.get("WORK_SESSION_RECAP_HOME")
        or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "work-session-recap"
    )
    return Path(base)


def day_path(day: date, root: Path | None = None) -> Path:
    return (root or data_dir()) / "days" / f"{day.isoformat()}.json"


def today() -> date:
    """Today in the local timezone."""
    return datetime.now().astimezone().date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min).astimezone()
    return start, datetime.combine(day + timedelta(days=1), time.min).astimezone()


Interval = tuple[datetime, datetime]


def merge(intervals: list[Interval], gap: timedelta = timedelta()) -> list[Interval]:
    """Merge intervals separated by at most `gap` (0 = plain union)."""
    out: list[list[datetime]] = []
    for a, b in sorted(intervals):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def moments(intervals: list[Interval]) -> list[Interval]:
    """Merge turns that overlap or follow back to back: compared at the minute,
    a turn starting at most MOMENT_GAP after the previous one ended joins it
    (8:00→8:01 + 8:03→8:05 = 8:00→8:05; a 3-minute gap stays a pause)."""
    out: list[list[datetime]] = []
    for a, b in sorted(intervals):
        if out and _minute(a) - _minute(out[-1][1]) <= MOMENT_GAP:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _minute(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


def minutes(intervals: list[Interval]) -> float:
    return round(sum((b - a for a, b in intervals), timedelta()).total_seconds() / 60, 1)


def session_turns(session: Session, start: datetime, end: datetime) -> list[tuple[datetime, datetime, str]]:
    """One turn per human prompt on the day: from the prompt to Claude's last action
    before the next prompt, stopping at the first silence over IDLE_GAP (so later
    background notifications do not stretch it)."""
    activity = sorted(session.activity)
    prompts = sorted(session.prompts, key=lambda p: p.ts)
    turns = []
    for i, prompt in enumerate(prompts):
        if not start <= prompt.ts < end:
            continue
        stop = prompts[i + 1].ts if i + 1 < len(prompts) else None
        last = prompt.ts
        for j in range(bisect_right(activity, prompt.ts), len(activity)):
            ts = activity[j]
            if (stop and ts >= stop) or ts - last > IDLE_GAP:
                break
            last = ts
        turns.append((prompt.ts, min(last, end), prompt.text))
    return turns


@cache
def project_root(cwd: str) -> str:
    """Repository root for a cwd. Git worktrees (Claude's or any other) fold into their
    main repo; all Claude desktop scratch workspaces form one project."""
    if "/scratch-workspaces/" in cwd:
        return cwd.split("/scratch-workspaces/", 1)[0] + "/scratch-workspaces"
    cwd = cwd.split("/.claude/worktrees/", 1)[0]
    path = Path(cwd)
    for candidate in (path, *path.parents):
        git = candidate / ".git"
        if git.is_file():  # a worktree: "gitdir: <main>/.git/worktrees/<name>"
            gitdir = git.read_text(errors="replace").removeprefix("gitdir:").strip()
            main = (candidate / gitdir).resolve() if gitdir else None
            if main and main.parent.name == "worktrees" and main.parent.parent.name == ".git":
                return str(main.parent.parent.parent)
            return str(candidate)
        if git.exists():
            return str(candidate)
    return cwd


def project_name(root: str) -> str:
    if root.endswith("/scratch-workspaces"):
        return "claude-scratch"
    return Path(root).name or root


def display_path(path: str, root: str) -> str | None:
    """Path relative to the project, or None for scratch/temp files."""
    if path.startswith(root + "/"):
        return path[len(root) + 1 :]
    if path.startswith(("/tmp/", "/private/", "/var/folders/")):  # noqa: S108 - only hides temp paths, writes nothing
        return None
    home = str(Path.home())
    return "~" + path[len(home) :] if path.startswith(home) else path


def session_day(session: Session, start: datetime, end: datetime, root: str) -> dict | None:
    def inside(ts: datetime) -> bool:
        return start <= ts < end

    turns = session_turns(session, start, end)
    if not turns:
        return None
    spans = [(a, b) for a, b, _ in turns]
    files = sorted({p for e in session.edits if inside(e.ts) and (p := display_path(e.path, root))})
    return {
        "source": session.source,
        "id": session.id,
        "title": session.title,
        "branch": session.branch,
        "automated": session.automated,
        "cwd": session.cwd,
        "start": spans[0][0].isoformat(),
        "end": max(b for _, b in spans).isoformat(),
        "active_min": minutes(merge(spans, IDLE_GAP)),
        "turn_min": minutes(moments(spans)),
        "turns": [
            {"start": a.isoformat(), "end": b.isoformat(), "text": text[:PROMPT_MAX_CHARS]} for a, b, text in turns
        ],
        "tools": dict(Counter(name for ts, name in session.tools if inside(ts)).most_common()),
        "files": files,
        "commits": [
            {"ts": c.ts.astimezone().isoformat(), "sha": c.sha, "message": c.message}
            for c in session.commits
            if inside(c.ts)
        ],
        "_spans": spans,
    }


def build_day(day: date, sessions: list[Session]) -> dict:
    """Day document from the sessions with human turns on `day`.

    A work block merges a project's turns separated by at most IDLE_GAP. Its
    duration is the time spent; turn_min is the time covered by moments: turns
    merged when they overlap or follow back to back (see moments), so overlapping
    turns of parallel conversations count once.
    """
    start, end = day_bounds(day)
    projects: dict[str, list[dict]] = defaultdict(list)
    for session in sessions:
        root = project_root(session.cwd)
        if entry := session_day(session, start, end, root):
            projects[root].append(entry)

    all_blocks: list[Interval] = []
    all_turns: list[Interval] = []
    out: list[dict] = []
    for root, entries in projects.items():
        human = [e for e in entries if not e["automated"]]
        turns = [span for e in human for span in e["_spans"]]
        blocks = merge(turns, IDLE_GAP)
        block_docs = [
            {
                "start": a.isoformat(),
                "end": b.isoformat(),
                "turn_min": minutes(moments([(x, y) for x, y in turns if a <= x <= b])),
                "sessions": [e["id"] for e in human if any(a <= x <= b for x, _ in e["_spans"])],
            }
            for a, b in blocks
        ]
        for e in entries:
            del e["_spans"]
        all_blocks += blocks
        all_turns += turns
        entries.sort(key=lambda e: e["start"])
        out.append(
            {
                "name": project_name(root),
                "root": root,
                "active_min": minutes(blocks),
                "turn_min": minutes(moments(turns)),
                "turns": sum(len(e["turns"]) for e in human),
                "commits": sum(len(e["commits"]) for e in entries),
                "automated_sessions": len(entries) - len(human),
                "blocks": block_docs,
                "sessions": entries,
            }
        )
    out.sort(key=lambda p: (-p["active_min"], -len(p["sessions"])))
    return {
        "schema": SCHEMA_VERSION,
        "date": day.isoformat(),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "active_min": minutes(merge(all_blocks)),
        "turn_min": minutes(moments(all_turns)),
        "turns": sum(p["turns"] for p in out),
        "projects": out,
    }


def parse_days(days: list[date], claude_root: Path = claude.DEFAULT_ROOT) -> dict[date, dict]:
    since, _ = day_bounds(min(days))
    by_day: dict[date, list[Session]] = {day: [] for day in days}
    for session in claude.iter_sessions(claude_root, since=since):
        for day in {p.ts.astimezone().date() for p in session.prompts}:
            if day in by_day:
                by_day[day].append(session)
    return {day: build_day(day, sessions) for day, sessions in by_day.items()}


def is_final(day: date, root: Path | None = None) -> bool:
    """A stored day is final once it was computed after the day ended, in the
    current format (transcripts only grow at their end, so it cannot change), or
    once it was frozen because its transcripts were purged."""
    doc = load_day(day, root)
    if doc is None:
        return False
    _, end = day_bounds(day)
    return doc.get("frozen", False) or (
        doc.get("schema") == SCHEMA_VERSION and datetime.fromisoformat(doc["generated_at"]) >= end
    )


def prune(today: date, root: Path | None = None) -> None:
    """Delete day files older than KEEP_DAYS, whatever range was asked for."""
    root = root or data_dir()
    oldest = today - timedelta(days=KEEP_DAYS - 1)
    for path in (root / "days").glob("*.json"):
        try:
            if date.fromisoformat(path.stem) < oldest:
                path.unlink()
        except ValueError:
            continue
    for path in (root / "days").glob("*.tmp"):  # left by an interrupted write
        path.unlink()
    shutil.rmtree(root / "cache", ignore_errors=True)  # left by older versions


def save_day(doc: dict, existing: set[str], root: Path | None = None) -> Path:
    """Write a day, unless the stored one lists sessions whose transcripts Claude has
    purged since: recomputing would lose them, so the stored day is kept and frozen."""
    day = date.fromisoformat(doc["date"])
    stored = load_day(day, root)
    if stored is not None:
        ids = {s["id"] for p in stored["projects"] for s in p["sessions"]}
        if ids - existing and day < today():
            stored["frozen"] = True
            doc = stored
    return _write_json(day_path(day, root), doc)


def _write_json(path: Path, doc: dict) -> Path:
    """Atomic write: an interrupted run never leaves a truncated day file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


def load_day(day: date, root: Path | None = None) -> dict | None:
    """The stored day, or None if there is none or it cannot be read (then it is recomputed)."""
    try:
        return json.loads(day_path(day, root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
