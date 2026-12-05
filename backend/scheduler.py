import time
from snapshot_manager import create_snapshot
from verification_engine import verify_snapshot


def start_scheduler(web3, contract):
    """
    Run snapshot every hour ONLY if logs are secure
    """

    print("Scheduler started. Taking hourly snapshots...\n")

    try:
        while True:

            try:

                status, result = verify_snapshot()

                if status == "secure":
                    print("Logs verified secure. Creating snapshot...")
                    create_snapshot(web3, contract)

                elif status == "tampered":

                    tamper_info = result[0]

                    snapshot_id = tamper_info.get("snapshot")
                    tampered_events = tamper_info.get("tampered_events")

                    print("\nTampering detected!")
                    print(f"Snapshot: {snapshot_id}")
                    print(f"Tampered Events: {tampered_events}")
                    print("Snapshot skipped.\n")

                else:
                    print("Verification error:", result)
                    print("Retry next cycle.\n")

            except Exception as e:
                print("Scheduler error:", e)
                print("Retry next cycle.\n")

            time.sleep(10)

    except KeyboardInterrupt:
        print("\nScheduler stopped.")