#!/usr/bin/env python3
import sqlite3
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd


TZ = "America/Toronto"
OUT_FILE = "results.parquet"
ET = ZoneInfo(TZ)

ARRIVAL_GATE_MIN = 5

def service_start_epoch(yyyymmdd):
    """Returns the epoch timestamp for the start of a GTFS service day."""
    y, m, d = int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:8])
    return datetime(y, m, d, 12, 0, 0, tzinfo=ET).timestamp() - 12 * 3600


def load_atoms(conn):
    """Collapse each (trip, start_date, stop_sequence) to its LAST observation,
    join to the schedule, and pull the dashboard's grouping dimensions."""
    sql = """
    WITH last_obs AS (
        SELECT *, ROW_NUMBER() OVER (
            PARTITION BY trip_id, start_date, stop_sequence
            ORDER BY poll_ts DESC) AS rn
        FROM observations
    )
    SELECT
        o.trip_id,
        o.start_date,
        o.poll_ts AS last_poll_ts,
        CAST(o.stop_sequence AS INTEGER) AS stop_sequence,
        o.arrival_time AS obs_arr_epoch,
        o.departure_time AS obs_dep_epoch,
        o.schedule_relationship AS sr_stop,
        st.arrival_secs AS sched_arr_secs,
        st.departure_secs AS sched_dep_secs,
        st.timepoint,
        st.stop_id,
        s.stop_name, s.stop_lat, s.stop_lon,
        t.route_id, t.direction_id,
        COALESCE(r.route_short_name, t.route_id) AS route_name
    FROM last_obs o
    JOIN stop_times st
        ON st.trip_id = o.trip_id
       AND st.stop_sequence = CAST(o.stop_sequence AS INTEGER)
    LEFT JOIN trips  t ON t.trip_id = o.trip_id
    LEFT JOIN routes r ON r.route_id = t.route_id
    LEFT JOIN stops  s ON s.stop_id = st.stop_id
    WHERE o.rn = 1
    """
    return pd.read_sql_query(sql, conn)


def compute_delays(df):
    n0 = len(df)
    # Drop skipped stops
    if df["sr_stop"].notna().any():
        df = df[df["sr_stop"] != 1].copy()
    skipped = n0 - len(df)

    # Merge arrival/departure times into single observed time column
    df["obs_epoch"] = df["obs_arr_epoch"].fillna(df["obs_dep_epoch"])
    df["sched_secs"] = df["sched_arr_secs"].fillna(df["sched_dep_secs"])
    before = len(df)
    df = df.dropna(subset=["obs_epoch", "sched_secs"]).copy()
    dropped = before - len(df)

    df["gap_min"] = (df["obs_epoch"] - df["last_poll_ts"]) / 60.0
    before_gate = len(df)
    df = df[df["gap_min"] <= ARRIVAL_GATE_MIN].copy()
    gated = before_gate - len(df)

    # Convert scheduled seconds to epoch time (handles past-midnight trips like 25:14:00)
    starts = {d: service_start_epoch(d) for d in df["start_date"].unique()}
    df["delay_min"] = (df["obs_epoch"]
                       - (df["start_date"].map(starts) + df["sched_secs"])) / 60.0

    obs_local = pd.to_datetime(df["obs_epoch"], unit="s", utc=True).dt.tz_convert(ET)
    df["hour"] = obs_local.dt.hour
    df["dow"] = obs_local.dt.day_name()
    df["suspect"] = df["delay_min"].abs() > 60   # data-quality flag, not policy
    return df, skipped, dropped, gated


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "octranspo_realtime_backup.db"
    out = sys.argv[2] if len(sys.argv) > 2 else OUT_FILE

    conn = sqlite3.connect(src)
    atoms = load_atoms(conn)
    conn.close()

    atoms, skipped, dropped, gated = compute_delays(atoms)

    # Excldude dates before 2026/06/19 due to static schedule change
    ANALYSIS_START = "20260619"
    n_before = len(atoms)
    atoms = atoms[atoms["start_date"] >= ANALYSIS_START].copy()
    excluded_days = n_before - len(atoms)

    cols = ["trip_id", "start_date", "stop_sequence", "route_id", "route_name",
            "direction_id", "stop_id", "stop_name", "stop_lat", "stop_lon",
            "hour", "dow", "timepoint", "delay_min", "suspect"]
    out_df = atoms[cols].copy()

    # Ensure numeric types for map coordinates
    out_df["stop_lat"] = pd.to_numeric(out_df["stop_lat"], errors="coerce")
    out_df["stop_lon"] = pd.to_numeric(out_df["stop_lon"], errors="coerce")
    out_df["timepoint"] = pd.to_numeric(out_df["timepoint"], errors="coerce").fillna(0).astype(int)

    out_df.to_parquet(out, compression="zstd", index=False)

    # # Summary stats. Default on-time = 1 min early and 5 late
    on_time = atoms["delay_min"].between(-1, 5).mean() * 100
    print(f"wrote {len(out_df):,} stop observations -> {out}")
    print(f"  skipped: {skipped}")
    print(f"  blank/unmatched dropped: {dropped}")
    print(f"  suspect (delay>60m): {int(atoms['suspect'].sum())}")
    print(f"  gated (gap>{ARRIVAL_GATE_MIN}m): {gated}")
    print(f"  excluded (before {ANALYSIS_START}): {excluded_days}")
    print(f"  date range: {atoms['start_date'].min()} to {atoms['start_date'].max()}")
    print(f"  trips: {atoms['trip_id'].nunique():,}")
    print(f"  routes: {atoms['route_id'].nunique()}")
    print(f"  median delay: {atoms['delay_min'].median():+.1f} min")
    print(f"  on-time (-1 to +5 min): {on_time:.1f}%")


if __name__ == "__main__":
    main()