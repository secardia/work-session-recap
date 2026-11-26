# work-session-recap

## Stored days must be recomputed after a rule change

Only `~/.local/share/work-session-recap/days/*.json` (last 30 days) is kept, and a day computed after it ended is final: it is never recomputed (`parse.is_final`).

So whenever a change alters what a day JSON contains or how it is computed (`IDLE_GAP`, `MOMENT_GAP`, prompt filtering in `sources/claude.py`, turn/block logic, new or renamed fields), bump `SCHEMA_VERSION` in `parse.py` in the same change. Every stored day with another version is then recomputed on the next run.

Tell the user when you do it. A past day that lists a session whose transcript Claude has already purged (`cleanupPeriodDays`) is not recomputed: `parse.save_day` keeps the stored copy and marks it `frozen`, so it stays in its old format (`render.slim` must still read it).

Changes that only touch the page (`render.py`) need no bump.
