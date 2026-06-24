import csv
import io
import sqlite3
import sys
import zipfile

# Files we want to load
FILES = ["stops", "routes", "trips", "stop_times",
         "calendar", "calendar_dates"]

# Columns stored as INTEGER so they sort/compare numerically
INT_COLS = {"stop_sequence"}


def to_secs(t):
    """'HH:MM:SS' -> seconds since service-day start. Handles hours >= 24
    (e.g. 25:14:00 = 1:14 AM next day), which a plain clock parse breaks on."""
    if not t:
        return None
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def coltype(col):
    return "INTEGER" if col in INT_COLS else "TEXT"


def cast(col, val):
    if col in INT_COLS:
        return int(val) if val not in (None, "") else None
    return val


if len(sys.argv) != 3:
    sys.exit("usage: python load_static_gtfs.py <gtfs.zip> <target.db>")

zip_path, db_path = sys.argv[1], sys.argv[2]
conn = sqlite3.connect(db_path)
conn.create_function("to_secs", 1, to_secs)

with zipfile.ZipFile(zip_path) as zf:
    present = set(zf.namelist())
    for name in FILES:
        member = name + ".txt"
        if member not in present:
            print(f"{name}: not in feed, skipped")
            continue
        rows = list(csv.DictReader(
            io.TextIOWrapper(zf.open(member), encoding="utf-8-sig")))
        cols = list(rows[0].keys())
        conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.execute(f"CREATE TABLE {name} "
                     f"({', '.join(c + ' ' + coltype(c) for c in cols)})")
        conn.executemany(
            f"INSERT INTO {name} VALUES ({', '.join(['?'] * len(cols))})",
            [[cast(c, r[c]) for c in cols] for r in rows])
        print(f"{name}: {len(rows):,} rows")

# Scheduled times in seconds, so the past-midnight case is handled once here.
conn.execute("ALTER TABLE stop_times ADD COLUMN arrival_secs INTEGER")
conn.execute("ALTER TABLE stop_times ADD COLUMN departure_secs INTEGER")
conn.execute("UPDATE stop_times SET arrival_secs = to_secs(arrival_time), "
             "departure_secs = to_secs(departure_time)")

# Index for the realtime<->schedule join.
conn.execute("CREATE INDEX IF NOT EXISTS idx_st_join "
             "ON stop_times(trip_id, stop_sequence)")

conn.commit()
conn.close()
print("done.")