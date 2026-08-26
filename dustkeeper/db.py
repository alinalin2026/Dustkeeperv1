from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


# Wei values are stored as TEXT throughout. SQLite INTEGER is a signed 64-bit
# value, which overflows at roughly 9.22 ETH expressed in wei, so any numeric
# column would silently corrupt ordinary reward amounts.
SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scanned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    contract_name TEXT,
    report_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scans_chain_address ON scans(chain, address);

CREATE TABLE IF NOT EXISTS replays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    replayed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    tx_hash TEXT NOT NULL,
    method_id TEXT,
    fork_block INTEGER,
    original_success INTEGER NOT NULL,
    original_gas_used INTEGER NOT NULL DEFAULT 0,
    original_gas_cost_wei TEXT NOT NULL DEFAULT '0',
    original_reward_wei TEXT NOT NULL DEFAULT '0',
    original_error TEXT,
    alt_attempted INTEGER NOT NULL DEFAULT 0,
    alt_success INTEGER,
    alt_gas_used INTEGER,
    alt_gas_cost_wei TEXT,
    alt_reward_wei TEXT,
    alt_error TEXT,
    result_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replays_chain_address ON replays(chain, address);
CREATE INDEX IF NOT EXISTS idx_replays_method ON replays(chain, address, method_id);

CREATE TABLE IF NOT EXISTS probes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    probed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    has_code INTEGER NOT NULL,
    balance_wei TEXT NOT NULL DEFAULT '0',
    work_signal TEXT NOT NULL,
    kill_reason TEXT,
    result_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_probes_chain_address ON probes(chain, address);

CREATE TABLE IF NOT EXISTS keepers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profiled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    chain TEXT NOT NULL,
    address TEXT NOT NULL,
    verdict TEXT NOT NULL,
    total_calls INTEGER NOT NULL DEFAULT 0,
    distinct_targets INTEGER NOT NULL DEFAULT 0,
    silent_days INTEGER NOT NULL DEFAULT 0,
    profile_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_keepers_chain_address ON keepers(chain, address);
"""


class Database:
    def __init__(self, path: str | Path = "dustkeeper.sqlite3"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ---------- writes ----------

    def save_scan(self, chain: str, address: str, contract_name: str, report: dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO scans(chain,address,contract_name,report_json) VALUES(?,?,?,?)",
            (chain, address.lower(), contract_name, json.dumps(report)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def save_replay(
        self,
        chain: str,
        address: str,
        tx_hash: str,
        method_id: str,
        fork_block: int | None,
        result: dict[str, Any],
    ) -> int:
        original = result.get("original_caller_replay", {}) or {}
        alt = result.get("alternate_caller_replay")
        cur = self.conn.execute(
            """INSERT INTO replays(
                chain,address,tx_hash,method_id,fork_block,
                original_success,original_gas_used,original_gas_cost_wei,
                original_reward_wei,original_error,
                alt_attempted,alt_success,alt_gas_used,alt_gas_cost_wei,
                alt_reward_wei,alt_error,result_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                chain,
                address.lower(),
                tx_hash.lower(),
                method_id,
                fork_block,
                1 if original.get("success") else 0,
                int(original.get("gas_used") or 0),
                str(original.get("gas_cost_wei") or 0),
                str(original.get("inferred_gross_native_reward_wei") or 0),
                original.get("error"),
                1 if alt is not None else 0,
                None if alt is None else (1 if alt.get("success") else 0),
                None if alt is None else int(alt.get("gas_used") or 0),
                None if alt is None else str(alt.get("gas_cost_wei") or 0),
                None if alt is None else str(alt.get("inferred_gross_native_reward_wei") or 0),
                None if alt is None else alt.get("error"),
                json.dumps(result),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def save_probe(self, result: dict[str, Any]) -> int:
        cur = self.conn.execute(
            """INSERT INTO probes(chain,address,has_code,balance_wei,work_signal,kill_reason,result_json)
               VALUES(?,?,?,?,?,?,?)""",
            (
                result["chain"],
                str(result["address"]).lower(),
                1 if result["has_code"] else 0,
                str(result.get("balance_wei", 0)),
                result.get("work_signal", "unknown"),
                result.get("kill_reason"),
                json.dumps(result),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def save_keeper(self, chain: str, profile: dict[str, Any]) -> int:
        cur = self.conn.execute(
            """INSERT INTO keepers(chain,address,verdict,total_calls,distinct_targets,silent_days,profile_json)
               VALUES(?,?,?,?,?,?,?)""",
            (
                chain,
                str(profile["address"]).lower(),
                profile["verdict"],
                int(profile.get("total_calls", 0)),
                int(profile.get("distinct_targets", 0)),
                int(profile.get("silent_days", 0)),
                json.dumps(profile),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    # ---------- reads ----------

    def scanned_addresses(self, chain: str) -> set[str]:
        rows = self.conn.execute("SELECT DISTINCT address FROM scans WHERE chain=?", (chain,))
        return {str(r["address"]) for r in rows}

    def latest_scans(self, chain: str | None = None) -> list[sqlite3.Row]:
        """Most recent scan row per (chain, address)."""
        sql = """
            SELECT s.* FROM scans s
            JOIN (
                SELECT chain, address, MAX(id) AS max_id
                FROM scans GROUP BY chain, address
            ) latest
              ON s.id = latest.max_id
        """
        params: tuple[Any, ...] = ()
        if chain:
            sql += " WHERE s.chain = ?"
            params = (chain,)
        sql += " ORDER BY s.chain, s.address"
        return list(self.conn.execute(sql, params))

    def replay_outcomes(self, chain: str, address: str) -> dict[str, dict[str, Any]]:
        """Best replay outcome per method_id: success outranks failure."""
        rows = self.conn.execute(
            "SELECT * FROM replays WHERE chain=? AND address=? ORDER BY id",
            (chain, address.lower()),
        )
        best: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = str(row["method_id"] or "")
            current = best.get(key)
            alt_reward = int(row["alt_reward_wei"] or 0) if row["alt_reward_wei"] else 0
            # A call can succeed on-chain (did not revert) and still transfer
            # nothing -- that happens whenever the calldata no longer matches
            # any live job. "alt_success" without a check on the actual reward
            # produced a false positive on exactly that pattern, so it now
            # requires both: the call went through AND money moved.
            alt_success_raw = None if row["alt_success"] is None else bool(row["alt_success"])
            alt_paid = alt_success_raw is True and alt_reward > 0
            candidate = {
                "tx_hash": row["tx_hash"],
                "original_success": bool(row["original_success"]),
                "alt_attempted": bool(row["alt_attempted"]),
                "alt_success": alt_paid if alt_success_raw is not None else None,
                "alt_error": row["alt_error"],
                "original_gas_used": row["original_gas_used"],
                "original_reward_wei": int(row["original_reward_wei"] or 0),
                "alt_reward_wei": alt_reward,
            }
            if current is None:
                best[key] = candidate
                continue
            # Prefer a row proving alt-caller success, then original success.
            rank = lambda c: (1 if c["alt_success"] else 0, 1 if c["original_success"] else 0)
            if rank(candidate) > rank(current):
                best[key] = candidate
        return best

    def probed_addresses(self, chain: str) -> set[str]:
        rows = self.conn.execute("SELECT DISTINCT address FROM probes WHERE chain=?", (chain,))
        return {str(r["address"]) for r in rows}

    def latest_probes(self, chain: str | None = None) -> dict[tuple[str, str], dict[str, Any]]:
        """Most recent probe per (chain, address)."""
        sql = """
            SELECT p.* FROM probes p
            JOIN (
                SELECT chain, address, MAX(id) AS max_id
                FROM probes GROUP BY chain, address
            ) latest ON p.id = latest.max_id
        """
        params: tuple[Any, ...] = ()
        if chain:
            sql += " WHERE p.chain = ?"
            params = (chain,)
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for row in self.conn.execute(sql, params):
            out[(row["chain"], str(row["address"]).lower())] = {
                "has_code": bool(row["has_code"]),
                "balance_wei": int(row["balance_wei"] or 0),
                "work_signal": row["work_signal"],
                "kill_reason": row["kill_reason"],
                "probed_at": row["probed_at"],
            }
        return out

    def profiled_keepers(self, chain: str) -> set[str]:
        rows = self.conn.execute("SELECT DISTINCT address FROM keepers WHERE chain=?", (chain,))
        return {str(r["address"]) for r in rows}

    def callers_from_scans(self, chain: str) -> dict[str, set[str]]:
        """Map each caller address -> the contracts it was paid by, from stored scans."""
        out: dict[str, set[str]] = {}
        for row in self.latest_scans(chain):
            try:
                report = json.loads(row["report_json"])
            except json.JSONDecodeError:
                continue
            contract = str(report.get("address") or row["address"]).lower()
            for event in report.get("reward_events", []):
                caller = str(event.get("caller", "")).lower()
                if caller:
                    out.setdefault(caller, set()).add(contract)
        return out

    def close(self) -> None:
        self.conn.close()
