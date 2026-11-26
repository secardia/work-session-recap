# work-session-recap

Daily recap of your Claude Code sessions: time spent per project, as a static HTML report.

> **Status:** early development.

## Features

- **Day view:** one column per project, 00h–24h, ← → to change day.
- **Total and real time:** work blocks (pauses ≤ 20 min ignored) next to the real moments, from your message to Claude's last action.
- **Week table:** time per project and per day.
- **Local only:** no LLM, no network, no account.

## Requirements

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Claude Code (transcripts in `~/.claude/projects`)

## Install

```bash
git clone https://github.com/secardia/work-session-recap
cd work-session-recap
uv tool install .
```

## Usage

```bash
work-session-recap                    # last 30 days, opens the report
work-session-recap --days 7 --no-open
```

Data lives in `~/.local/share/work-session-recap/`. Finished days are stored and kept even when Claude purges its transcripts.

## License

work-session-recap is licensed under the MIT License. See the [LICENSE](LICENSE) file for more information.
