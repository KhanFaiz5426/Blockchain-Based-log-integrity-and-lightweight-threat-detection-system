import hashlib
import json


def hash_event(event_json):


    if isinstance(event_json, dict):
        event_json = json.dumps(event_json, sort_keys=True, separators=(",", ":"))
    elif not isinstance(event_json, str):
        event_json = str(event_json)

    event_bytes = event_json.encode("utf-8")

    sha256 = hashlib.sha256()
    sha256.update(event_bytes)

    return sha256.hexdigest()


def hash_events(event_list):


    hashes = []

    for event in event_list:
        hashes.append(hash_event(event))

    return hashes
