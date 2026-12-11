"""One Cost Explorer query per refresh (each API request costs $0.01), cached on disk."""
import datetime as dt, json, os, time
import boto3
from prometheus_client import Gauge, start_http_server

REFRESH = float(os.getenv("REFRESH_HOURS", "6")) * 3600
CACHE = "/data/cost.json"

TODAY = Gauge("aws_today_cost_usd", "Today's cost so far (UTC)")
YDAY = Gauge("aws_yesterday_cost_usd", "Yesterday's cost (UTC)")
MTD = Gauge("aws_mtd_cost_usd", "Month to date by service", ["service"])
UPDATED = Gauge("aws_cost_last_success_timestamp", "Last successful refresh")

def fetch():
    ce = boto3.client("ce", region_name="us-east-1")
    today = dt.datetime.now(dt.timezone.utc).date()
    yday, month = today - dt.timedelta(days=1), today.replace(day=1)
    args = dict(TimePeriod={"Start": str(min(month, yday)), "End": str(today + dt.timedelta(days=1))},
                Granularity="DAILY", Metrics=["UnblendedCost"],
                GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}])
    daily, services = {}, {}
    while True:
        resp = ce.get_cost_and_usage(**args)
        for day in resp["ResultsByTime"]:
            date = day["TimePeriod"]["Start"]
            for g in day["Groups"]:
                amount = float(g["Metrics"]["UnblendedCost"]["Amount"])
                daily[date] = daily.get(date, 0) + amount
                if date >= str(month):
                    services[g["Keys"][0]] = services.get(g["Keys"][0], 0) + amount
        if not resp.get("NextPageToken"):
            break
        args["NextPageToken"] = resp["NextPageToken"]
    return {"at": time.time(), "today": daily.get(str(today), 0),
            "yesterday": daily.get(str(yday), 0), "services": services}

def publish(d):
    TODAY.set(d["today"]); YDAY.set(d["yesterday"]); UPDATED.set(d["at"])
    MTD.clear()
    for name, value in d["services"].items():
        MTD.labels(name).set(value)

def main():
    try:
        with open(CACHE) as f:
            data = json.load(f)
        publish(data)
    except (OSError, ValueError):
        data = {"at": 0}
    start_http_server(5000)
    while True:
        if time.time() - data["at"] >= REFRESH:
            try:
                data = fetch()
                publish(data)
                with open(CACHE, "w") as f:
                    json.dump(data, f)
                print("cost refreshed")
            except Exception as e:
                print("cost refresh failed:", e)
                time.sleep(840)
        time.sleep(60)

if __name__ == "__main__":
    main()
