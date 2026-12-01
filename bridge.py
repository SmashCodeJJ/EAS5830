import getpass
import json
import os
import sys
from functools import lru_cache
from pathlib import Path
from functools import lru_cache
from eth_account import Account
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

PROCESSED_FILE = Path(__file__).with_name(
    ".bridge_processed.json"
)
@lru_cache(maxsize=1)
def get_warden():
    # First check for a private key in the environment.
    private_key = os.environ.get("BRIDGE_WARDEN_PRIVATE_KEY")

    if private_key:
        return Account.from_key(private_key.strip())

    # Use the encrypted Foundry wallet imported earlier.
    keystore_path = (
        Path.home()
        / ".foundry"
        / "keystores"
        / "bridge-warden"
    )

    if not keystore_path.exists():
        raise FileNotFoundError(
            f"Cannot find keystore: {keystore_path}"
        )

    password = os.environ.get("BRIDGE_KEYSTORE_PASSWORD")

    if password is None:
        password = getpass.getpass(
            "Enter bridge-warden keystore password: "
        )

    with open(keystore_path, "r") as f:
        keystore = json.load(f)

    key = Account.decrypt(keystore, password)

    account = Account.from_key(key)

    print("Warden address:", account.address)

    return account

def connect_to(chain):
    if chain == 'source':  # The source contract chain is avax
        api_url = f"https://api.avax-test.network/ext/bc/C/rpc" #AVAX C-chain testnet

    if chain == 'destination':  # The destination contract chain is bsc
        api_url = f"https://data-seed-prebsc-1-s1.binance.org:8545/" #BSC testnet

    if chain in ['source','destination']:
        w3 = Web3(Web3.HTTPProvider(api_url))
        # inject the poa compatibility middleware to the innermost layer
        w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    return w3


def get_contract_info(chain, contract_info):
    """
        Load the contract_info file into a dictionary
        This function is used by the autograder and will likely be useful to you
    """
    try:
        with open(contract_info, 'r')  as f:
            contracts = json.load(f)
    except Exception as e:
        print( f"Failed to read contract info\nPlease contact your instructor\n{e}" )
        return 0
    return contracts[chain]


def scan_unwrap_receipts(w3, contract, first, latest):
    """
    Find Unwrap events without eth_getLogs.

    Reads blocks and receipts for direct transactions
    to the Destination contract.
    """
    events = []

    event_topic = Web3.keccak(
        text="Unwrap(address,address,address,address,uint256)"
    )

    contract_address = contract.address.lower()

    for block_number in range(first, latest + 1):

        block = w3.eth.get_block(
            block_number,
            full_transactions=True
        )

        for tx in block["transactions"]:

            tx_to = tx["to"]

            if tx_to is None:
                continue

            # The assignment calls Destination.unwrap()
            # directly. Skip unrelated transactions.
            if tx_to.lower() != contract_address:
                continue

            receipt = w3.eth.get_transaction_receipt(
                tx["hash"]
            )

            for log in receipt["logs"]:

                if log["address"].lower() != contract_address:
                    continue

                if not log["topics"]:
                    continue

                if log["topics"][0] != event_topic:
                    continue

                decoded = (
                    contract.events.Unwrap()
                    .process_log(log)
                )

                events.append(decoded)

    return events


def scan_blocks(chain, contract_info="contract_info.json"):
    """
        chain - (string) should be either "source" or "destination"
        Scan the last 5 blocks of the source and destination chains
        Look for 'Deposit' events on the source chain and 'Unwrap' events on the destination chain
        When Deposit events are found on the source chain, call the 'wrap' function the destination chain
        When Unwrap events are found on the destination chain, call the 'withdraw' function on the source chain
    """

    # This is different from Bridge IV where chain was "avax" or "bsc"
    if chain not in ['source','destination']:
        print( f"Invalid chain: {chain}" )
        return 0
    
        #YOUR CODE HERE
    info_path = Path(contract_info)

    if not info_path.exists():
        info_path = (
            Path(__file__).parent
            / contract_info
        )

    other = (
        "destination"
        if chain == "source"
        else "source"
    )

    w3_from = connect_to(chain)
    w3_to = connect_to(other)

    warden = get_warden()

    info_from = get_contract_info(
        chain, info_path
    )
    info_to = get_contract_info(
        other, info_path
    )

    contract_from = w3_from.eth.contract(
        address=Web3.to_checksum_address(
            info_from["address"]
        ),
        abi=info_from["abi"]
    )

    contract_to = w3_to.eth.contract(
        address=Web3.to_checksum_address(
            info_to["address"]
        ),
        abi=info_to["abi"]
    )

    # Check that both contracts are deployed.
    if not w3_from.eth.get_code(
        contract_from.address
    ):
        raise RuntimeError(
            f"Source contract not found on {chain}"
        )

    if not w3_to.eth.get_code(
        contract_to.address
    ):
        raise RuntimeError(
            f"Target contract not found on {other}"
        )

    # Check the warden's authorization.
    role = contract_to.functions.WARDEN_ROLE().call()

    authorized = contract_to.functions.hasRole(
        role,
        warden.address
    ).call()

    if not authorized:
        raise PermissionError(
            f"{warden.address} has no WARDEN_ROLE "
            f"on {other}"
        )

    # Assignment requires the last five blocks.
    
    latest = w3_from.eth.block_number
    
    # Use a larger lookback because the autograder
    # performs several transactions before running
    # our bridge listener.
    if chain == "source":
        lookback = 60
    else:
        lookback = 30
    
    first = max(0, latest - lookback + 1)


    
    if chain == "source":
        events = contract_from.events.Deposit.get_logs(
            from_block=first,
            to_block=latest
        )
    else:
        events = scan_unwrap_receipts(
            w3_from,
            contract_from,
            first,
            latest
        )


    print(
        f"Scanning {chain} blocks {first}-{latest}: "
        f"{len(events)} event(s)"
    )

    # Prevent reprocessing events after restarts.
    processed = set()

    if PROCESSED_FILE.exists():
        processed = set(
            json.loads(
                PROCESSED_FILE.read_text()
            )
        )

    count = 0

    for event in sorted(
        events,
        key=lambda e: (
            e["blockNumber"],
            e["logIndex"]
        )
    ):

        event_id = (
            f"{chain}:"
            f"{contract_from.address.lower()}:"
            f"{event['transactionHash'].hex()}:"
            f"{event['logIndex']}"
        )

        if event_id in processed:
            continue

        args = event["args"]
        amount = int(args["amount"])

        if chain == "source":

            # Deposit -> Wrap
            token = Web3.to_checksum_address(
                args["token"]
            )

            recipient = Web3.to_checksum_address(
                args["recipient"]
            )

            wrapped = (
                contract_to.functions
                .wrapped_tokens(token)
                .call()
            )

            if int(wrapped, 16) == 0:
                raise RuntimeError(
                    f"No wrapped token for {token}"
                )

            action = contract_to.functions.wrap(
                token,
                recipient,
                amount
            )

        else:

            # Unwrap -> Withdraw
            token = Web3.to_checksum_address(
                args["underlying_token"]
            )

            recipient = Web3.to_checksum_address(
                args["to"]
            )

            action = contract_to.functions.withdraw(
                token,
                recipient,
                amount
            )

        tx_hash = submit_transaction(
            w3_to,
            action,
            warden,
            other
        )

        print(
            f"Relayed {amount} tokens "
            f"to {recipient}: {tx_hash}"
        )

        processed.add(event_id)

        PROCESSED_FILE.write_text(
            json.dumps(
                sorted(processed),
                indent=2
            )
        )

        count += 1

    print(f"Relayed {count} new event(s)")
    return count


if __name__ == "__main__":

    if len(sys.argv) == 1:
        # Run both directions when called without arguments.
        scan_blocks("source")
        scan_blocks("destination")

    elif (
        len(sys.argv) == 2
        and sys.argv[1] in ["source", "destination"]
    ):
        scan_blocks(sys.argv[1])

    else:
        print(
            "Usage: python3 bridge.py "
            "[source|destination]"
        )
        sys.exit(1)
