from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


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
"""


class Database:
    def __init__(self, path: str | Path = "dustkeeper.sqlite3"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(SCHEMA)

    def save_scan(self, chain: str, address: str, contract_name: str, report: dict[str, Any]) -> int:
        cur = self.conn.execute(
            "INSERT INTO scans(chain,address,contract_name,report_json) VALUES(?,?,?,?)",
            (chain, address.lower(), contract_name, json.dumps(report)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def close(self) -> None:
        self.conn.close()
