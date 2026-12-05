import subprocess
import json
import re
from datetime import datetime, timedelta, timezone


class EventLogAccessDenied(RuntimeError):
    """Raised when the process lacks rights to read the Windows Security log."""


class EventCollectorError(RuntimeError):
    """Raised when collecting events fails for a reason other than access."""


_ACCESS_DENIED_MARKERS = (
    "attempted to perform an unauthorized operation",
    "unauthorized",
    "access is denied",
    "access denied",
)

_EMPTY_RESULT_MARKERS = (
    "nomatchingeventsfound",
    "no events were found",
)


def _looks_like_access_denied(text):
    lowered = (text or "").lower()
    return any(marker in lowered for marker in _ACCESS_DENIED_MARKERS)


def ensure_security_log_readable():
    """Return the Security log record count, or raise if it cannot be read.

    Windows returns the misleading message "No events were found" when a
    non-elevated process filters the Security log, so an empty query result is
    NOT proof that the log is empty. This probe is authoritative: reading
    ``Get-WinEvent -ListLog Security`` requires the same rights as reading the
    log, and fails loudly when they are missing.
    """

    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "(Get-WinEvent -ListLog Security -ErrorAction Stop).RecordCount",
        ],
        capture_output=True,
        text=True,
    )

    stdout = (result.stdout or "").strip()

    if result.returncode == 0 and stdout.isdigit():
        return int(stdout)

    details = ((result.stderr or "") + " " + stdout).strip()

    if _looks_like_access_denied(details):
        raise EventLogAccessDenied(
            "Cannot read the Windows Security event log. "
            "Run this process as Administrator."
        )

    raise EventCollectorError(
        "Unable to query the Windows Security event log: "
        + (details or "unknown error")
    )


def get_event_by_record_id(record_id):

    powershell_command = f"""
    Get-WinEvent -LogName Security -FilterXPath "*[System[(EventRecordID={record_id})]]" |
    Select-Object -First 1 TimeCreated, Id, MachineName, ProviderName, RecordId, Message |
    ConvertTo-Json
    """

    result = subprocess.run(
        ["powershell", "-Command", powershell_command],
        capture_output=True,
        text=True
    )

    if result.stderr:
        if "NoMatchingEventsFound" in result.stderr:
            return None
        print(result.stderr)
        return None

    if not result.stdout.strip():
        return None

    event = json.loads(result.stdout)

    ts = event.get("TimeCreated")
    ts = parse_windows_timestamp(ts) if ts else None

    return {
        "timestamp": ts,
        "event_id": event.get("Id"),
        "computer": event.get("MachineName"),
        "provider": event.get("ProviderName"),
        "record_id": event.get("RecordId"),
        "message": event.get("Message"),
    }

    return None

TARGET_EVENT_IDS = [4624, 4625, 4688, 1102]


def parse_windows_timestamp(ts):

    if not isinstance(ts, str):
        return None

    match = re.search(r"/Date\((\d+)\)/", ts)

    if match:
        ms = int(match.group(1))

        return (
            datetime
            .fromtimestamp(ms / 1000, timezone.utc)
            .replace(tzinfo=None)
            .isoformat()
        )

    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))

        if parsed.tzinfo is None:
            return parsed.isoformat()

        return parsed.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
    except ValueError:
        return None


def collect_events(start_time=None, end_time=None, max_events=None):

    if end_time is None:
        end_time = datetime.now()
    if start_time is None:
        start_time = end_time - timedelta(hours=1)

    max_events_clause = ""

    if max_events is not None:
        try:
            max_events_value = int(max_events)
            if max_events_value > 0:
                max_events_clause = f"-MaxEvents {max_events_value}"
        except (TypeError, ValueError):
            max_events_clause = ""

    event_ids = ",".join(str(event_id) for event_id in TARGET_EVENT_IDS)

    powershell_command = f"""
    $start = [datetime]::Parse("{start_time.isoformat()}");
    $end = [datetime]::Parse("{end_time.isoformat()}");

    Get-WinEvent -FilterHashtable @{{
         LogName='Security';
         StartTime=$start;
         EndTime=$end;
         Id=@({event_ids})
    }} {max_events_clause} |
    Select-Object TimeCreated, Id, MachineName, ProviderName, RecordId, Message |
    ConvertTo-Json -Compress
    """

    
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", powershell_command],
        capture_output=True,
        text=True
    )

    stderr = (result.stderr or "").strip()
    stdout = (result.stdout or "").strip()

    if stdout:
        try:
            events = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise EventCollectorError(
                "PowerShell returned malformed event data: " + str(exc)
            ) from exc

        if isinstance(events, dict):
            events = [events]

        parsed_events = []

        for e in events:

            ts = e.get("TimeCreated")
            ts = parse_windows_timestamp(ts) if ts else None

            parsed_events.append({
                "timestamp": ts,
                "event_id": e.get("Id"),
                "computer": e.get("MachineName"),
                "provider": e.get("ProviderName"),
                "record_id": e.get("RecordId"),
                "message": e.get("Message")
            })

        return parsed_events

    # Nothing came back. An access problem can masquerade as "no events", so
    # never treat an ambiguous empty result as a legitimate empty window.
    if stderr and _looks_like_access_denied(stderr):
        raise EventLogAccessDenied(
            "Cannot read the Windows Security event log. "
            "Run this process as Administrator."
        )

    if stderr and not any(marker in stderr.lower() for marker in _EMPTY_RESULT_MARKERS):
        raise EventCollectorError("Event query failed: " + stderr)

    # Genuinely "no matching events"? Only trust that if the log is readable.
    ensure_security_log_readable()

    return []
