#!/usr/bin/env bash
# One-shot setup for a fresh machine. Safe to re-run: it never overwrites an
# existing .env without asking.
set -u

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\033[31m%s\033[0m\n' "$1"; }

say "1/3  Checking Python"
PY=""
for candidate in python3 python3.15 python3.14 python3.13 python3.12 python3.11; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
            PY="$candidate"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    found=$(python3 --version 2>&1 || echo "none")
    fail "Need Python 3.11 or newer. Found: $found"
    echo
    echo "Install it, then re-run this script:"
    echo "  Amazon Linux 2023 : sudo dnf install -y python3.11"
    echo "  Ubuntu / Debian   : sudo apt update && sudo apt install -y python3.11"
    exit 1
fi
echo "Using $PY ($($PY --version))"

say "2/3  Writing .env"
if [ -f .env ]; then
    printf '.env already exists. Overwrite? [y/N] '
    read -r reply
    case "$reply" in [Yy]*) ;; *) echo "Keeping existing .env."; SKIP_ENV=1 ;; esac
fi

if [ "${SKIP_ENV:-0}" != "1" ]; then
    printf 'Etherscan V2 API key: '
    read -r ETHERSCAN
    printf 'Alchemy Ethereum HTTPS URL: '
    read -r RPCURL
    umask 077
    cat > .env <<ENVEOF
ETHERSCAN_API_KEY=${ETHERSCAN}
RPC_URL_ETHEREUM=${RPCURL}
ENVEOF
    chmod 600 .env
    echo "Wrote .env (permissions 600, git-ignored)."
fi

say "3/3  Verifying"
$PY -m dustkeeper demo >/dev/null 2>&1 \
    && echo "Offline demo OK." \
    || { fail "Offline demo failed - the checkout is broken, not your keys."; exit 1; }

echo
$PY -m dustkeeper doctor --chain ethereum
echo
echo "Run scans with: $PY -m dustkeeper <command>"
