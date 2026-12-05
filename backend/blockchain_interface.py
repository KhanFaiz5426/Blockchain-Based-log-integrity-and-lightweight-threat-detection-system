from web3 import Web3
from solcx import compile_standard, install_solc
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT_PATH = os.path.join(BASE_DIR, "smart_contract", "LogIntegrity.sol")

GANACHE_URL = "http://127.0.0.1:7545" 

def connect_to_blockchain():
    web3 = Web3(Web3.HTTPProvider(GANACHE_URL))

    if not web3.is_connected():
        raise Exception("Failed to connect to Ganache")

    account = web3.eth.accounts[0]
    web3.eth.default_account = account

    return web3

def compile_contract():
    install_solc("0.8.0")

    with open(CONTRACT_PATH, "r") as file:
        contract_source_code = file.read()

    compiled_sol = compile_standard(
        {
            "language": "Solidity",
            "sources": {
                "LogIntegrity.sol": {
                    "content": contract_source_code
                }
            },
            "settings": {
                "outputSelection": {
                    "*": {
                        "*": ["abi", "metadata", "evm.bytecode"]
                    }
                }
            },
        },
        solc_version="0.8.0",
    )

    contract_interface = compiled_sol["contracts"]["LogIntegrity.sol"]["LogIntegrity"]

    abi = contract_interface["abi"]
    bytecode = contract_interface["evm"]["bytecode"]["object"]

    return abi, bytecode

def deploy_contract(web3, abi, bytecode):

    LogIntegrity = web3.eth.contract(abi=abi, bytecode=bytecode)

    tx_hash = LogIntegrity.constructor().transact()
    tx_receipt = web3.eth.wait_for_transaction_receipt(tx_hash)

    contract_address = tx_receipt.contractAddress

    contract = web3.eth.contract(
        address=contract_address,
        abi=abi)
    
    return contract, contract_address


def attach_to_contract(web3, abi, contract_address):
    contract = web3.eth.contract(
        address=contract_address,
        abi=abi
    )

    return contract

def store_log_hash(web3, contract, file_name, hash_bytes):
    tx_hash = contract.functions.storeLog(file_name, hash_bytes).transact()
    web3.eth.wait_for_transaction_receipt(tx_hash)

def get_log_hash(contract, log_id):
    return contract.functions.getLog(log_id).call()



    
