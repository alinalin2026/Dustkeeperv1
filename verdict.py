"""Run the alt-caller replay and print one word: GOLD or NOT GOLD.

Usage: python3 verdict.py <contract_address> <tx_hash>
"""
import json
import subprocess
import sys

if len(sys.argv) != 3:
    print("Usage: python3 verdict.py <contract_address> <tx_hash>")
    sys.exit(1)

address, tx_hash = sys.argv[1], sys.argv[2]

result = subprocess.run(
    [
        sys.executable, "-m", "dustkeeper", "replay", address,
        "--tx-hash", tx_hash, "--historical", "--alt-caller",
    ],
    capture_output=True, text=True,
)

print(result.stdout)
if result.stderr.strip():
    print(result.stderr, file=sys.stderr)

print("\n" + "=" * 40)

try:
    data = json.loads(result.stdout)
except json.JSONDecodeError:
    print("COULD NOT READ RESULT — paste everything above this line back to Claude.")
    sys.exit(1)

alt = data.get("alternate_caller_replay", {})

if alt.get("success"):
    reward_eth = int(alt.get("inferred_gross_native_reward_wei", 0)) / 10**18
    print(f"GOLD — a brand new wallet got paid {reward_eth:.6f} ETH")
    print("This is real. Paste this whole screen back to Claude to plan next steps.")
else:
    reason = alt.get("error", "unknown error")
    print("NOT GOLD — a new wallet could NOT collect this")
    print(f"Reason: {reason}")
    print("This one is a dead end. Paste this whole screen back to Claude for the next row to try.")

print("=" * 40)
