import sqlite3

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

OTTAWA = {"lat": 45.4215, "lon": -75.6972}
DOW_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
             "Saturday", "Sunday"]

st.set_page_config(page_title="OC Transpo Bus Reliability", layout="wide")

def load_data(path="results.parquet"):
    df = pd.read_parquet(path)
    df["suspect"] = df["suspect"].astype(bool)
    return df


def route_sort_key(r):
    s = str(r)
    return (0, int(s)) if s.isdigit() else (1, s)


df = load_data()

# Sidebar filters
st.sidebar.header("Filters")
routes = sorted(df["route_name"].dropna().unique(), key=route_sort_key)
sel_routes = st.sidebar.multiselect("Routes (blank = all)", routes)
sel_days = st.sidebar.multiselect("Days of week (blank = all)", DOW_ORDER)
hr_lo, hr_hi = st.sidebar.slider("Hour of day", 0, 23, (0, 23))
tp_only = st.sidebar.checkbox("Timepoints only (agency commitments)")
excl_suspect = st.sidebar.checkbox("Exclude suspect rows (delay > 60 min)", True)

st.sidebar.markdown("**On-time window**")
early = st.sidebar.slider("Allowed minutes early", 0, 5, 1)
late = st.sidebar.slider("Allowed minutes late", 1, 15, 5)
min_obs = st.sidebar.slider("Min observations per route (leaderboard)", 0, 200, 5)

# Apply filters
f = df
if sel_routes:
    f = f[f["route_name"].isin(sel_routes)]
if sel_days:
    f = f[f["dow"].isin(sel_days)]
f = f[(f["hour"] >= hr_lo) & (f["hour"] <= hr_hi)]
if tp_only:
    f = f[f["timepoint"] == 1]
if excl_suspect:
    f = f[~f["suspect"]]
f = f.copy()
f["on_time"] = f["delay_min"].between(-early, late)

OT_SCALE = alt.Scale(scheme="redyellowgreen", domain=[0, 100])

# Header + KPIs 
st.title("OC Transpo Bus Reliability")
if not df.empty:
    st.caption(f"Service days {df['start_date'].min()}–{df['start_date'].max()} · "
               f"{len(df):,} stop observations collected")

if f.empty:
    st.warning("No data matches the current filters.")
    st.stop()

k1, k2, k3, k4 = st.columns(4)
k1.metric("On-time", f"{100 * f['on_time'].mean():.1f}%")
k2.metric("Median delay", f"{f['delay_min'].abs().median():.1f} min")
k3.metric("Stop observations", f"{len(f):,}")
k4.metric("Trips analyzed", f"{f['trip_id'].nunique():,}")

# Leaderboard 
st.subheader("Route leaderboard")
routes_agg = (f.groupby("route_name")
              .agg(on_time_pct=("on_time", lambda s: round(100 * s.mean(), 1)),
                   median_delay=("delay_min", lambda s: round(s.abs().median(), 1)),
                   observations=("on_time", "size"),
                   trips=("trip_id", "nunique"))
              .reset_index())
routes_agg = routes_agg[routes_agg["observations"] >= min_obs]

if routes_agg.empty:
    st.info("No routes meet the minimum-observations threshold.")
else:
    ranked = routes_agg.sort_values("on_time_pct")
    worst = ranked.head(15)
    best = ranked.tail(15)

    def bars(data, title):
        chart = (alt.Chart(data)
                 .mark_bar()
                 .encode(
                     x=alt.X("on_time_pct:Q", title="On-time %", scale=alt.Scale(domain=[0, 100])),
                     y=alt.Y("route_name:N", sort="-x", title="Route"),
                     color=alt.Color("on_time_pct:Q", scale=OT_SCALE, legend=None),
                     tooltip=["route_name", "on_time_pct", "median_delay", "observations", "trips"])
                 .properties(height=320, title=title))
        return chart

    ca, cb = st.columns(2)
    ca.altair_chart(bars(worst, "Least reliable"), width="stretch")
    cb.altair_chart(bars(best, "Most reliable"), width="stretch")

# Time of week charts
st.subheader("When are buses late?")
ch, cd = st.columns(2)

by_hour = (f.groupby("hour")
           .agg(on_time_pct=("on_time", lambda s: round(100 * s.mean(), 1)))
           .reset_index()
           .dropna(subset=["hour"]))
by_hour["hour"] = by_hour["hour"].astype(int)

hour_chart = (alt.Chart(by_hour)
              .mark_bar()
              .encode(
                  x=alt.X("hour:O", title="Hour of day"),
                  y=alt.Y("on_time_pct:Q", title="On-time %", scale=alt.Scale(domain=[0, 100])),
                  color=alt.Color("on_time_pct:Q", scale=OT_SCALE, legend=None),
                  tooltip=["hour", "on_time_pct"])
              .properties(height=300))
ch.altair_chart(hour_chart, width="stretch")

by_day = (f.groupby("dow")
          .agg(on_time_pct=("on_time", lambda s: round(100 * s.mean(), 1)))
          .reset_index())

day_chart = (alt.Chart(by_day)
             .mark_bar()
             .encode(
                 x=alt.X("dow:N", sort=DOW_ORDER, title="Day of week"),
                 y=alt.Y("on_time_pct:Q", title="On-time %", scale=alt.Scale(domain=[0, 100])),
                 color=alt.Color("on_time_pct:Q", scale=OT_SCALE, legend=None),
                 tooltip=["dow", "on_time_pct"])
             .properties(height=300))
cd.altair_chart(day_chart, width="stretch")

# Map
st.subheader("Where are buses late?")
stops = (f.groupby(["stop_id", "stop_name", "stop_lat", "stop_lon"])
         .agg(on_time_pct=("on_time", lambda s: 100 * s.mean()),
              observations=("on_time", "size"))
         .reset_index().dropna(subset=["stop_lat", "stop_lon"]))

if stops.empty:
    st.info("No stops with coordinates for the current filters.")
else:
    p = (stops["on_time_pct"] / 100).clip(0, 1)
    stops["color"] = [[int((1 - v) * 220), int(v * 180), 60] for v in p]
    stops["ot"] = stops["on_time_pct"].round(1)
    layer = pdk.Layer(
        "ScatterplotLayer", data=stops,
        get_position="[stop_lon, stop_lat]", get_fill_color="color",
        get_radius=40, radius_min_pixels=3, radius_max_pixels=12, pickable=True)
    view = pdk.ViewState(latitude=OTTAWA["lat"], longitude=OTTAWA["lon"], zoom=10.5)
    st.pydeck_chart(pdk.Deck(
        layers=[layer], initial_view_state=view,
        map_style="road",
        tooltip={"text": "{stop_name}\n{ot}% on-time ({observations} obs)"}))
    st.caption("Greener = more on-time, redder = less. One marker per stop.")