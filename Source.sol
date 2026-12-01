// SPDX-License-Identifier: MIT
pragma solidity ^0.8.17;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/access/AccessControl.sol";

contract Source is AccessControl {
    bytes32 public constant ADMIN_ROLE = keccak256("ADMIN_ROLE");
    bytes32 public constant WARDEN_ROLE = keccak256("BRIDGE_WARDEN_ROLE");
	mapping( address => bool) public approved;
	address[] public tokens;

	event Deposit( address indexed token, address indexed recipient, uint256 amount );
	event Withdrawal( address indexed token, address indexed recipient, uint256 amount );
	event Registration( address indexed token );

    constructor( address admin ) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ADMIN_ROLE, admin);
        _grantRole(WARDEN_ROLE, admin);

    }

	function deposit(
        address _token,
        address _recipient,
        uint256 _amount
    ) public {

        require(
            approved[_token],
            "Token not registered"
        );

        require(
            _recipient != address(0),
            "Invalid recipient"
        );

        require(
            _amount > 0,
            "Invalid amount"
        );

        require(
            ERC20(_token).transferFrom(
                msg.sender,
                address(this),
                _amount
            ),
            "Deposit transfer failed"
        );

        emit Deposit(
            _token,
            _recipient,
            _amount
        );
    }

    // Release original tokens after an Unwrap event
    function withdraw(
        address _token,
        address _recipient,
        uint256 _amount
    ) public onlyRole(WARDEN_ROLE) {

        require(
            _recipient != address(0),
            "Invalid recipient"
        );

        require(
            _amount > 0,
            "Invalid amount"
        );

        require(
            ERC20(_token).transfer(
                _recipient,
                _amount
            ),
            "Withdrawal transfer failed"
        );

        emit Withdrawal(
            _token,
            _recipient,
            _amount
        );
    }

    // Allow the administrator to register source tokens
    function registerToken(
        address _token
    ) public onlyRole(ADMIN_ROLE) {

        require(
            _token != address(0),
            "Invalid token address"
        );

        require(
            !approved[_token],
            "Token already registered"
        );

        approved[_token] = true;

        tokens.push(_token);

        emit Registration(_token);
    }


}


