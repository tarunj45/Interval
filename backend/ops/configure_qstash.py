"""Register Interval's two-minute worker trigger with Upstash QStash."""

import hashlib
import json
import os
from getpass import getpass
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    origin = (os.getenv("APP_ORIGIN") or input("Production HTTPS URL: ")).strip().rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise SystemExit("Use the production origin, such as https://your-interval.vercel.app.")
    secret = os.getenv("CRON_SECRET") or getpass("Vercel CRON_SECRET: ")
    token = os.getenv("QSTASH_TOKEN") or getpass("Upstash QStash token: ")
    if len(secret) < 32 or not token:
        raise SystemExit("Enter the saved CRON_SECRET and a QStash token.")
    schedule_id = "interval-worker-" + hashlib.sha256(origin.encode()).hexdigest()[:12]
    destination = origin + "/api/internal/worker"
    message = Request(
        "https://qstash.upstash.io/v2/schedules/" + destination,
        data=b"{}",
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Upstash-Forward-Authorization": "Bearer " + secret,
            "Upstash-Cron": "*/2 * * * *",
            "Upstash-Method": "POST",
            "Upstash-Schedule-Id": schedule_id,
            "Upstash-Timeout": "5m",
            "Upstash-Retries": "1",
            "Upstash-Redact-Fields": "headers",
        },
        method="POST",
    )
    try:
        with urlopen(message, timeout=20) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise SystemExit(f"QStash rejected the schedule (HTTP {exc.code}). Check the token and plan limits.") from None
    print(f"QStash schedule {result['scheduleId']} will trigger {destination} every two minutes.")


if __name__ == "__main__":
    main()
