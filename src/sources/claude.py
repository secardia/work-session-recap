"""Claude Code adapter: reads ~/.claude/projects/<project>/<session>.jsonl.

Each transcript is reduced to a list of compact records, then to a Session.
"""

import json
import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from model import Commit, FileEdit, Prompt, Session

DEFAULT_ROOT = Path.home() / ".claude" / "projects"

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
NOISE_PREFIXES = (
    "This session is being continued from a previous conversation",
    "[Request interrupted",
    "Base directory for this skill:",
)
# Wrappers that are not a message to Claude (including `!cmd` shell input and its output).
TAG_BLOCK = re.compile(
    r"<(system-reminder|pasted_content|local-command-caveat|local-command-stdout|"
    r"command-message|command-args|bash-input|bash-stdout|bash-stderr)\b[^>]*>.*?</\1\b[^>]*>",
    re.S,
)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)  # e.g. "<!-- reply 9 -->" from artifact comments
SYSTEM_TAG = re.compile(r"<[a-zA-Z][\w-]*[\s>]")  # a message that opens with a system tag
COMMAND_NAME = re.compile(r"<command-name>\s*(\S+)\s*</command-name>")
# Cheap pre-filter: most bytes are API blobs and attachments we never read.
KEEP_LINE = re.compile(r'"type":\s*"(?:user|assistant|custom-title)"')
# `git commit`, also with global options before it (-C dir, -c key=value, --no-pager…)
GIT_COMMIT = re.compile(r"(?:^|&&|;|\|\||\n)\s*git(?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?))*\s+commit(?![\w-])")
SEPARATOR = re.compile(r"&&|\|\||;|\n|\|")  # end of a shell command
SHORT_M = re.compile(r"-[a-zA-Z]*m")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?\n(.*?)\n\s*\1\b", re.S)
# "abc1234 msg", "ok abc1234 msg" (rtk) or "[main (root-commit) abc1234] msg"
SHA_LINE = re.compile(r"(?:^|\n)(?:ok\s+)?(?:\[[^\]\n]*\s)?([0-9a-f]{7,40})\]?\s")


@dataclass
class Record:
    """What we keep of one user/assistant line. `uuid` lets forks be deduplicated."""

    uuid: str | None
    ts: datetime
    cwd: str
    branch: str | None
    automated: bool
    active: bool = False
    prompt: str | None = None
    tools: list[str] = field(default_factory=list)
    edits: list[str] = field(default_factory=list)
    commits: list[Commit] = field(default_factory=list)


@dataclass
class Transcript:
    title: str | None
    records: list[Record]


def existing_ids(root: Path = DEFAULT_ROOT) -> set[str]:
    """Ids of the transcripts still on disk (Claude purges old ones)."""
    return {path.stem for path in root.glob("*/*.jsonl")}


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def iter_sessions(root: Path = DEFAULT_ROOT, since: datetime | None = None) -> Iterator[Session]:
    """Yield one Session per main transcript. Subagent transcripts are skipped.

    `since` skips files last modified before it: they cannot hold later events.
    A forked session starts with a copy of its parent's records (same uuids), so
    files are read oldest first and a record already seen belongs to the parent.
    """
    entries = []
    for path in root.glob("*/*.jsonl"):
        stat = path.stat()
        if since and datetime.fromtimestamp(stat.st_mtime).astimezone() < since:
            continue
        created = getattr(stat, "st_birthtime", stat.st_mtime)
        entries.append((created, path.stem, read_transcript(path)))

    seen: set[str] = set()
    for _, stem, transcript in sorted(entries, key=lambda e: (e[0], e[1])):
        session = _build_session(stem, transcript, seen)
        if session.activity:
            yield session


def _build_session(stem: str, transcript: Transcript, seen: set[str]) -> Session:
    session = Session(source="claude", id=stem, cwd="", title=transcript.title)
    for rec in transcript.records:
        if rec.uuid:
            if rec.uuid in seen:
                continue
            seen.add(rec.uuid)
        session.cwd = session.cwd or rec.cwd
        session.branch = rec.branch or session.branch
        session.automated = session.automated or rec.automated
        if rec.active:
            session.activity.append(rec.ts)
        if rec.prompt:
            session.prompts.append(Prompt(rec.ts, rec.prompt))
        session.tools += [(rec.ts, name) for name in rec.tools]
        session.edits += [FileEdit(rec.ts, p) for p in rec.edits]
        session.commits += rec.commits
    return session


def read_transcript(path: Path) -> Transcript:
    title = None
    records: list[Record] = []
    pending_commits: dict[str, tuple[datetime, str | None]] = {}
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not KEEP_LINE.search(line):
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(raw, dict):
                continue
            kind = raw.get("type")
            if kind == "custom-title":
                title = raw.get("customTitle") or title
                continue
            if kind not in ("user", "assistant") or raw.get("isSidechain"):
                continue
            try:
                ts = parse_ts(raw["timestamp"])
            except (KeyError, TypeError, ValueError):
                continue  # a malformed line must not stop the whole scan
            rec = Record(
                uuid=raw.get("uuid"),
                ts=ts,
                cwd=raw.get("cwd", ""),
                branch=raw.get("gitBranch"),
                automated=raw.get("entrypoint", "").startswith("sdk"),
            )
            content = raw.get("message", {}).get("content")
            if kind == "assistant":
                rec.active = True
                _read_assistant(rec, content, pending_commits)
            else:
                _read_user(rec, raw, content, pending_commits)
            records.append(rec)
    return Transcript(title, records)


def _read_assistant(rec: Record, content, pending_commits) -> None:
    for block in content if isinstance(content, list) else []:
        if block.get("type") != "tool_use":
            continue
        name, args = block.get("name", ""), block.get("input") or {}
        rec.tools.append(name)
        if name in EDIT_TOOLS and (path := args.get("file_path") or args.get("notebook_path")):
            rec.edits.append(path)
        if name == "Bash" and GIT_COMMIT.search(cmd := args.get("command", "")):
            pending_commits[block.get("id")] = (rec.ts, _commit_message(cmd))


def _read_user(rec: Record, raw, content, pending_commits) -> None:
    if isinstance(content, list):
        for block in content:
            if block.get("type") == "tool_result" and block.get("tool_use_id") in pending_commits:
                cts, msg = pending_commits.pop(block["tool_use_id"])
                result = raw.get("toolUseResult")
                stdout = result.get("stdout", "") if isinstance(result, dict) else ""
                sha = _commit_sha(stdout, msg)
                # No hash and no message of its own: a script that merely mentions git commit.
                if not block.get("is_error") and (sha or msg):
                    rec.commits.append(Commit(cts, sha, msg or "(commit)"))
        if any(b.get("type") == "tool_result" for b in content):
            rec.active = True  # Claude's tool finished: it was working until now
            return
    if text := _human_text(raw, content):
        rec.active = True
        rec.prompt = text


def _human_text(raw, content) -> str | None:
    """The prompt the user typed, or None if the record is not a human prompt."""
    origin = (raw.get("origin") or {}).get("kind")
    if raw.get("isMeta") or origin not in (None, "human"):
        return None
    if isinstance(content, list):
        text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
        if not text.strip() and any(b.get("type") == "image" for b in content):
            return "[image]"
    else:
        text = content or ""
    if cmd := COMMAND_NAME.search(text):
        return cmd.group(1)
    text = HTML_COMMENT.sub("", TAG_BLOCK.sub("", text)).strip()
    # Without origin (older transcripts), a message opening with a tag is system noise;
    # with origin == human, the user typed it (e.g. pasted HTML) and it counts.
    if not text or (origin is None and SYSTEM_TAG.match(text)) or text.startswith(NOISE_PREFIXES):
        return None
    return text


def _commit_message(command: str) -> str | None:
    """First line of the message given to `git commit`, or None if it has none.

    Only the commit's own segment is read (up to the next &&, ;, | or newline), so a
    later `python -m x` is not taken for `-m`. `-m "$(cat <<'EOF' ...)"` is unwrapped.
    """
    match = GIT_COMMIT.search(command)
    if match is None:
        return None
    rest = command[match.end() :]
    heredoc = HEREDOC.search(rest)
    if heredoc and SEPARATOR.search(rest[: heredoc.start()]):
        heredoc = None  # the heredoc belongs to a later command
    segment = rest[: heredoc.start()] if heredoc else SEPARATOR.split(rest, maxsplit=1)[0]
    try:
        parts = shlex.split(segment)
    except ValueError:
        parts = segment.split()
    for i, part in enumerate(parts):
        value = None
        if (part == "--message" or SHORT_M.fullmatch(part)) and i + 1 < len(parts):
            value = parts[i + 1]  # -m, or a cluster ending in m (-qm, -am)
        elif part.startswith("--message="):
            value = part.split("=", 1)[1]
        elif part.startswith("-m") and len(part) > 2:
            value = part[2:]
        if value is not None and not value.strip("\"'").startswith("$("):
            return _first_line(value.strip("\"'"))
    if heredoc:
        return _first_line(heredoc.group(2))
    return None


def _first_line(text: str) -> str | None:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return lines[0] if lines else None


def _commit_sha(stdout: str, message: str | None) -> str | None:
    """Hash printed by git commit: the one followed by the message, else the only one."""
    found = [(m.group(1), m.end()) for m in SHA_LINE.finditer(stdout)]
    head = (message or "")[:20].lower()
    for sha, end in found:
        if head and head in stdout[end : end + len(head) + 5].lower():
            return sha
    shas = {sha for sha, _ in found}
    return shas.pop() if len(shas) == 1 else None
