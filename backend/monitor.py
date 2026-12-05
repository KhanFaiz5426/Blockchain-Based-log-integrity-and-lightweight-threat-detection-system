import time
import re
import json
from pathlib import Path
from datetime import datetime
from collections import defaultdict, deque
from event_collector import collect_events

STATE_FILE = Path(__file__).resolve().parents[1] / "frontend/json/state.json"

FAILED_LOGIN_EVENT = 4625
PROCESS_CREATION_EVENT = 4688
LOG_CLEARED_EVENT = 1102

FAILED_LOGIN_THRESHOLD = 5
WINDOW_SECONDS = 60

IGNORED_USERS = {"SYSTEM", "LOCAL SERVICE", "NETWORK SERVICE"}

failed_attempts = defaultdict(deque)
last_alert_time = {}


# -------- USERNAME PARSER --------
def extract_username(message):

    # find all account names in the log
    matches = re.findall(r"Account Name:\s+([^\r\n]+)", message)

    for name in reversed(matches):
        name = name.strip()
        if name and name != "-":
            return name

    return "unknown"


# -------- BRUTE FORCE DETECTION --------
def handle_failed_login(event):

    message = event.get("message", "")
    username = extract_username(message)

    if username in IGNORED_USERS:
        return

    key = username
    now = datetime.now()

    failed_attempts[key].append(now)

    # keep only recent attempts
    while failed_attempts[key] and (now - failed_attempts[key][0]).seconds > WINDOW_SECONDS:
        failed_attempts[key].popleft()

    # trigger alert
    if len(failed_attempts[key]) >= FAILED_LOGIN_THRESHOLD:

        # prevent duplicate alerts in same window
        if key in last_alert_time and (now - last_alert_time[key]).seconds < WINDOW_SECONDS:
            return

        last_alert_time[key] = now

        alert_id = f"Bruteforce-{username}"

        print("\n[ALERT] Possible brute-force attack detected")
        print("User:", username)
        print("Attempts:", len(failed_attempts[key]))

        write_alert(alert_id)

        failed_attempts[key].clear()


# -------- EVENT PROCESSOR --------
def process_events(events):

    for event in events:

        event_id = event["event_id"]

        if event_id == FAILED_LOGIN_EVENT:
            handle_failed_login(event)

        elif event_id == PROCESS_CREATION_EVENT:

            message = event.get("message", "")

            if "powershell" in message.lower():
                print("\n[WARNING] PowerShell execution detected")

        elif event_id == LOG_CLEARED_EVENT:

            print("\n[CRITICAL] Security log cleared!")


# -------- STATE WRITER --------
def write_alert(alert_value):

    try:

        if STATE_FILE.exists():
            with open(STATE_FILE, "r") as f:
                state = json.load(f)
        else:
            state = {}

        alerts = state.get("alerts", [])

        # prevent duplicate alerts
        if alert_value not in alerts:
            alerts.append(alert_value)

        # keep only last 10 alerts
        alerts = alerts[-10:]

        state["alerts"] = alerts

        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)

    except Exception as e:
        print("State update error:", e)


# -------- MONITOR LOOP --------
def start_monitor():

    print("Real-time monitor started...\n")

    last_check = datetime.now()

    try:

        while True:

            events = collect_events(last_check, datetime.now())

            if events:
                process_events(events)

            last_check = datetime.now()

            time.sleep(5)

    except KeyboardInterrupt:

        print("\nMonitor stopped.")