// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

contract LogIntegrity {

    address public owner;
    uint public logCounter;

    struct LogEntry {
        string fileName;
        bytes32 hash;
    }

    mapping(uint => LogEntry) public logs;

    event LogStored(uint indexed id, string fileName, bytes32 hash, uint timestamp);

    constructor() {
        owner = msg.sender;
    }

    modifier onlyOwner() {
        require(msg.sender == owner, "Not authorized");
        _;
    }

    function storeLog(string memory _fileName, bytes32 _hash) public onlyOwner {

        logCounter++;

        logs[logCounter] = LogEntry(_fileName, _hash);

        emit LogStored(logCounter, _fileName, _hash, block.timestamp);
    }

    function getLog(uint _id) public view returns (string memory, bytes32) {
        require(_id > 0 && _id <= logCounter, "Invalid log ID");

        LogEntry memory entry = logs[_id];
        return (entry.fileName, entry.hash);
    }
}
