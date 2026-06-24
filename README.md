# OC Transpo Bus Reliability Tracker

How on-time are Ottawa's buses, and which routes, stops, times, and days are the worst? This project measures it directly from OC Transpo's public data and presents the answer as an interactive dashboard.

## What it does

This project collects real-time arrival predictions from OC Transpo's public API, compares them to the published schedule, and displays the results in an interactive Streamlit dashboard.

You can filter by route, time of day, or day of week to see which buses are reliable and which ones aren't.

## The data

**Realtime** - the GTFS-Realtime TripUpdates feed, polled every 2.5 minutes for a full week. Each record is one trip instance reporting its predicted arrival/departure times stop by stop.

**Static** - the published GTFS timetable (a zip of CSVs): scheduled stop times for every trip, route definitions, and service calendars.

## How it works

1. **Collect real-time data** - [collection.py](collection.py) fetches live bus predictions every 2.5 minutes and stores them in a SQLite database
2. **Process static data** - [load_static_gtfs.py](load_static_gtfs.py) loads the timetable into reference tables in the same database, converting each scheduled stop time into seconds from service start once at load time.
2. **Process delays** - [processor.py](processor.py) joins realtime against the schedule and calculates how early or late each bus was at each stop
3. **Show results** - [app.py](app.py) displays on-time percentages, route rankings, and a map of problem areas

## Requirements

- Python 3.10+
- An OC Transpo API key (free from [octranspo.com](https://www.octranspo.com/en/plan-your-trip/travel-tools/developers/))
- The packages in `requirements.txt` (install with `pip install -r requirements.txt`)

## Setup

1. Put your API key in a `.env` file:
   ```
   OC_TRANSPO_KEY=your_key_here
   ```

2. Run the collector in the background to start gathering data:
   ```bash
   python collection.py
   ```

3. Load the GTFS schedule data:
   ```bash
   python load_static_gtfs.py
   ```

4. After a few hours or days of data of data collection, process delays:
   ```bash
   python processor.py
   ```

5. Launch the dashboard:
   ```bash
   streamlit run app.py
   ```

The dashboard will open in your browser at `localhost:8501`.

## Features

- **Route leaderboard** — see the most and least reliable routes
- **Time patterns** — find out which hours and days have the worst delays
- **Stop map** — view delay hotspots across the city
- **Custom filters** — adjust what counts as "on-time" or focus on specific routes


