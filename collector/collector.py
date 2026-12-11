"""Poll CloudWatch Logs and push new events to Loki."""
import json, os, time
import boto3, requests
from botocore.config import Config

LOKI = os.getenv("LOKI_URL", "http://loki:3100/loki/api/v1/push")
PREFIXES = [p.strip() for p in os.getenv("LOG_GROUP_PREFIXES", "/ecs/").split(",") if p.strip()]
POLL = int(os.getenv("POLL_SECONDS", "10"))
OVERLAP_MS = 60_000          # re-read window for late-arriving events
STATE = "/data/state.json"

logs = boto3.client("logs", config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))

def log_groups():
    for prefix in PREFIXES:
        for page in logs.get_paginator("describe_log_groups").paginate(logGroupNamePrefix=prefix):
            for g in page["logGroups"]:
                yield g["logGroupName"]

def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def save(state):
    with open(STATE + ".tmp", "w") as f:
        json.dump(state, f)
    os.replace(STATE + ".tmp", STATE)

def push(group, events):
    values = [[str(e["timestamp"] * 1_000_000), e["message"].rstrip(),
               {"stream_name": e["logStreamName"]}] for e in events]
    body = {"streams": [{"stream": {"account": "sygnal", "log_group": group}, "values": values}]}
    r = requests.post(LOKI, json=body, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Loki {r.status_code}: {r.text[:200]}")

def main():
    state, seen = load(), {}
    groups, refreshed = [], 0
    while True:
        try:
            if time.time() - refreshed > 300:
                groups, refreshed = list(log_groups()), time.time()
                print(f"watching {len(groups)} log groups")
        except Exception as e:
            print("describe_log_groups failed:", e)
        for group in groups:
            try:
                now = int(time.time() * 1000)
                last = state.get(group, now - 5 * 60_000)
                # never reach back more than 1 hour after downtime
                start = max(last, now - 3_600_000) - OVERLAP_MS
                ids = seen.setdefault(group, {})
                batch, newest = [], last
                for page in logs.get_paginator("filter_log_events").paginate(logGroupName=group, startTime=start):
                    for e in page["events"]:
                        if e["eventId"] not in ids:
                            batch.append(e)
                    if len(batch) >= 1000:
                        batch.sort(key=lambda e: e["timestamp"])
                        push(group, batch)
                        ids.update({e["eventId"]: e["timestamp"] for e in batch})
                        newest = max(newest, batch[-1]["timestamp"])
                        batch = []
                if batch:
                    batch.sort(key=lambda e: e["timestamp"])
                    push(group, batch)
                    ids.update({e["eventId"]: e["timestamp"] for e in batch})
                    newest = max(newest, batch[-1]["timestamp"])
                state[group] = newest
                seen[group] = {k: t for k, t in ids.items() if t >= newest - 2 * OVERLAP_MS}
            except Exception as e:
                print(f"{group}: {e}")
        save(state)
        time.sleep(POLL)

if __name__ == "__main__":
    main()
