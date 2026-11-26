"""work-session-recap: scan agent transcripts, write day JSON, render HTML, open it."""

import argparse
import contextlib
import json
import locale
import time
import webbrowser
from datetime import date, timedelta
from pathlib import Path

import parse
import render
from sources import claude


def load_colors(path: Path) -> dict[str, int]:
    """Project → color slot; a hand-edited file with bad entries is ignored, not fatal."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {name: slot for name, slot in data.items() if isinstance(slot, int)}


def main() -> None:
    with contextlib.suppress(locale.Error):
        locale.setlocale(locale.LC_TIME, "")
    ap = argparse.ArgumentParser(prog="work-session-recap", description=__doc__)
    ap.add_argument("--days", type=int, default=30, help="how many days back, today included (default 30)")
    ap.add_argument("--from", dest="from_", type=date.fromisoformat, help="YYYY-MM-DD, overrides --days")
    ap.add_argument("--to", type=date.fromisoformat, help="YYYY-MM-DD (default: today)")
    ap.add_argument(
        "--data-dir", type=Path, help="default: $WORK_SESSION_RECAP_HOME or ~/.local/share/work-session-recap"
    )
    ap.add_argument("-o", "--output", type=Path, help="HTML path (default: <data-dir>/report.html)")
    ap.add_argument("--no-open", action="store_true", help="do not open the report in the browser")
    args = ap.parse_args()

    started = time.perf_counter()
    end = args.to or parse.today()
    start = args.from_ or end - timedelta(days=args.days - 1)
    if start > end:
        ap.error(f"plage vide : {start} est après {end}")
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    root = args.data_dir or parse.data_dir()

    # Finished days are stored once and never recomputed; only open ones (today,
    # or a day last computed before it ended) are re-read from the transcripts.
    stale = [d for d in days if not parse.is_final(d, root)]
    if stale:
        existing = claude.existing_ids()
        for doc in parse.parse_days(stale).values():
            parse.save_day(doc, existing, root)
    parse.prune(parse.today(), root)
    docs = [doc for d in days if (doc := parse.load_day(d, root)) and doc["projects"]]
    render.disambiguate(docs)
    print(f"{len(stale)} jour(s) recalculé(s) sur {len(days)}")
    colors_path = root / "colors.json"
    stored = load_colors(colors_path)
    colors = render.assign_colors(docs, stored)
    if colors != stored:
        colors_path.write_text(json.dumps(colors, ensure_ascii=False, indent=1), encoding="utf-8")
    out = (args.output or root / "report.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render.render_page(docs, colors), encoding="utf-8")
    print(f"{out}  ({time.perf_counter() - started:.2f}s)")
    if not args.no_open:
        webbrowser.open(out.as_uri())
