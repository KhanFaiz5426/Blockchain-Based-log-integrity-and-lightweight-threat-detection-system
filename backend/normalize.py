import json


FIELDS_TO_KEEP = [
    "timestamp",
    "event_id",
    "computer",
    "provider",
    "record_id"
]


def normalize_event(event):
    

    normalized = {}

    for field in FIELDS_TO_KEEP:
        normalized[field] = event.get(field)

    canonical_json = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":")
    )

    return canonical_json


def normalize_events(events):
    

    normalized_list = []

    for event in events:
        normalized_list.append(normalize_event(event))

    return normalized_list