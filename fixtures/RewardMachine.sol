pragma solidity ^0.8.20;

contract RewardMachine {
    mapping(uint256 => bool) public settled;
    mapping(uint256 => uint256) public executionFee;

    // Demonstration only: a permissionless settlement-style reward.
    function settle(uint256 id) external {
        require(!settled[id], "done");
        settled[id] = true;
        uint256 reward = executionFee[id];
        payable(msg.sender).transfer(reward);
    }
}
