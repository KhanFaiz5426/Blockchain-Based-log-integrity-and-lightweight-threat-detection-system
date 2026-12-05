import sys
import os

from snapshot_manager import create_snapshot
from event_collector import EventLogAccessDenied, EventCollectorError
from verification_engine import verify_snapshot
from monitor import start_monitor
from scheduler import start_scheduler

from blockchain_interface import (
    connect_to_blockchain,
    compile_contract,
    deploy_contract,
    attach_to_contract
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT_ADDRESS_FILE = os.path.join(BASE_DIR, "contract_address.txt")


def setup_contract():

    web3 = connect_to_blockchain()
    abi, bytecode = compile_contract()

    print("Connected to blockchain")
    print("Compiling contract...")

    contract, address = deploy_contract(web3, abi, bytecode)

    with open(CONTRACT_ADDRESS_FILE, "w") as f:
        f.write(address)

    print("Contract deployed successfully")
    print("Contract address:", address)


def load_contract():

    if not os.path.exists(CONTRACT_ADDRESS_FILE):
        print("Contract not deployed.")
        print("Run: python main.py setup")
        sys.exit(1)

    web3 = connect_to_blockchain()
    abi, _ = compile_contract()

    with open(CONTRACT_ADDRESS_FILE, "r") as f:
        address = f.read().strip()

    contract = attach_to_contract(web3, abi, address)

    return web3, contract


if __name__ == "__main__":

    if len(sys.argv) < 2:
        print("Usage: python main.py [setup | snapshot | verify | monitor | schedule]")
        sys.exit(1)

    mode = sys.argv[1].lower()


    if mode == "setup":

        setup_contract()


    elif mode == "snapshot":

        allow_empty = "--allow-empty" in sys.argv[2:]

        web3, contract = load_contract()

        print("\nCreating snapshot...\n")

        try:
            create_snapshot(web3, contract, allow_empty=allow_empty)
        except EventLogAccessDenied as exc:
            print("\nERROR:", exc)
            print(
                "Open a new PowerShell window with 'Run as Administrator' "
                "and run this command again."
            )
            sys.exit(2)
        except (EventCollectorError, RuntimeError) as exc:
            print("\nERROR:", exc)
            sys.exit(3)


    elif mode == "verify":

        print("\nRunning verification...\n")

        status, result = verify_snapshot()

        if status == "secure":

            print("All snapshots are secure.")

        elif status == "tampered":

            print("\nTampering detected!\n")

            for entry in result:

                print("Snapshot:", entry["snapshot"])
                print("Tampered Events:", entry["tampered_events"])
                print()

        else:

            print("Error:", result)


    elif mode == "monitor":

        start_monitor()


    elif mode == "schedule":

        web3, contract = load_contract()

        print("Starting snapshot scheduler...\n")

        start_scheduler(web3, contract)


    else:

        print("Invalid command.")
        print("Usage: python main.py [setup | snapshot [--allow-empty] | verify | monitor | schedule]")
