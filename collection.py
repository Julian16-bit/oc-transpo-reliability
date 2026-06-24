import os
import sys
import time
import sqlite3
import logging
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

load_dotenv()

KEY = os.environ.get("OC_TRANSPO_KEY")
URL = "https://nextrip-public-api.azure-api.net/octranspo/gtfs-rt-tp/beta/v1/TripUpdates?format=json"
DB_PATH = "octranspo_realtime.db"
POLL_INTERVAL_SECONDS = 150 
REQUEST_TIMEOUT_SECONDS = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[logging.FileHandler("collector.log"), logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("collector")


def init_db(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS observations (
            poll_ts               INTEGER NOT NULL,  -- when we fetched (epoch)
            trip_id               TEXT,
            route_id              TEXT,
            start_date            TEXT,              -- service date, YYYYMMDD
            start_time            TEXT,              -- scheduled start, HH:MM:SS
            vehicle_id            TEXT,
            stop_sequence         INTEGER,
            stop_id               TEXT,
            arrival_time          INTEGER,           -- predicted arrival epoch, or NULL
            departure_time        INTEGER,           -- predicted departure epoch, or NULL
            schedule_relationship INTEGER
        )
        """
    )
    conn.commit()


def valid_time(node):
    """Return the predicted Time only if the feed actually set it
    """
    if node and node.get("HasTime"):
        return node.get("Time")
    return None


def parse(data, poll_ts):
    """Return a list of dicts, one per stop-time-update"""
    rows = []
    entities = data.get("Entity") or data.get("entity") or []
    for ent in entities:
        tu = ent.get("TripUpdate")
        if not tu:
            continue
        trip = tu.get("Trip", {})
        vehicle = tu.get("Vehicle", {}) or {}
        for stu in tu.get("StopTimeUpdate", []) or []:
            rows.append({
                "poll_ts": poll_ts,
                "trip_id": trip.get("TripId"),
                "route_id": trip.get("RouteId"),
                "start_date": trip.get("StartDate"),
                "start_time": trip.get("StartTime"),
                "vehicle_id": vehicle.get("Id"),
                "stop_sequence": stu.get("StopSequence"),
                "stop_id": stu.get("StopId"),
                "arrival_time": valid_time(stu.get("Arrival")),
                "departure_time": valid_time(stu.get("Departure")),
                "schedule_relationship": stu.get("ScheduleRelationship"),
            })
    return rows


COLUMNS = [
    "poll_ts", "trip_id", "route_id", "start_date", "start_time",
    "vehicle_id", "stop_sequence", "stop_id",
    "arrival_time", "departure_time", "schedule_relationship",
]
INSERT_SQL = (
    f"INSERT INTO observations ({','.join(COLUMNS)}) "
    f"VALUES ({','.join('?' for _ in COLUMNS)})"
)


def poll_once(conn):
    poll_ts = int(datetime.now(timezone.utc).timestamp())
    resp = requests.get(
        URL,
        headers={"Ocp-Apim-Subscription-Key": KEY},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    rows = [[r[c] for c in COLUMNS] for r in parse(resp.json(), poll_ts)]
    conn.executemany(INSERT_SQL, rows)
    conn.commit()
    return len(rows)


def main():
    if not KEY:
        log.error("Set OC_TRANSPO_KEY in your environment before running.")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    log.info("Collector started. Writing to %s every %ds. Ctrl-C to stop.",
             DB_PATH, POLL_INTERVAL_SECONDS)

    polls = total = 0
    try:
        while True:
            start = time.monotonic()
            try:
                n = poll_once(conn)
                polls += 1
                total += n
                log.info("poll %d: inserted %d rows (session total %d)", polls, n, total)
            except requests.RequestException as e:
                log.warning("fetch failed, retrying next interval: %s", e)
            except Exception as e:
                log.exception("unexpected error during poll: %s", e)
            time.sleep(max(0, POLL_INTERVAL_SECONDS - (time.monotonic() - start)))
    except KeyboardInterrupt:
        log.info("Stopped. %d polls, %d rows this session. Database: %s",
                 polls, total, DB_PATH)
    finally:
        conn.close()


if __name__ == "__main__":
    main()