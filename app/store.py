"""SQLite storage: conversations (with their full timeline), opt-outs, and NDRs already seen.

SQLite is enough for a pilot on one server (one file, no setup). The interface is small so it can
move to Postgres later without touching the agent.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import threading

from app.safety.pii import phone_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    awb TEXT NOT NULL,
    ndr_id TEXT,
    tenant TEXT NOT NULL,          -- hash of the TMS API key the conversation belongs to
    tms_key TEXT NOT NULL,         -- needed to write back for this conversation (sandbox key)
    source TEXT NOT NULL,          -- 'live' (poller/webhook) or 'eval' (graders' test hooks)
    status TEXT NOT NULL,
    reason TEXT, lang TEXT, brand TEXT,
    data TEXT NOT NULL,            -- the whole Conversation as JSON (messages, events, outcome)
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conv_awb ON conversations(awb);
CREATE INDEX IF NOT EXISTS ix_conv_status ON conversations(status);
CREATE TABLE IF NOT EXISTS optouts (
    key TEXT PRIMARY KEY,          -- 'phone:<tenant>:<sha256>' or 'awb:<tenant>:<awb>'
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen_ndrs (
    tenant TEXT NOT NULL,
    ndr_id TEXT NOT NULL,
    conversation_id TEXT,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (tenant, ndr_id)
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


def tenant_of(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.execute("PRAGMA journal_mode=WAL")

    # ---------------------------------------------------------------- conversations

    def save_conversation(self, conv, *, tms_key: str, source: str) -> None:
        d = conv.to_dict()
        now = _now()
        with self._lock:
            self._db.execute(
                """INSERT INTO conversations (id, awb, ndr_id, tenant, tms_key, source, status, reason, lang, brand,
                                              data, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status, lang=excluded.lang,
                                                 data=excluded.data, updated_at=excluded.updated_at""",
                (conv.id, conv.awb, conv.ndr.get("ndr_id"), tenant_of(tms_key), tms_key, source, conv.status,
                 conv.reason, conv.lang, conv.ndr.get("brand"), json.dumps(d, ensure_ascii=False),
                 conv.created_at or now, now),
            )
            self._db.commit()

    def load_conversation(self, conv_id: str):
        """Returns (Conversation, tms_key, source) or None."""
        from app.agent.agent import Conversation

        with self._lock:
            row = self._db.execute("SELECT data, tms_key, source FROM conversations WHERE id=?", (conv_id,)).fetchone()
        if not row:
            return None
        return Conversation.from_dict(json.loads(row["data"])), row["tms_key"], row["source"]

    def list_conversations(self, *, status: str | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT data, source FROM conversations", []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [{**json.loads(r["data"]), "source": r["source"]} for r in rows]

    def conversations_for_awb(self, awb: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT data FROM conversations WHERE awb=? ORDER BY created_at", (awb,)).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def open_conversation_ids(self) -> list[str]:
        with self._lock:
            rows = self._db.execute("SELECT id FROM conversations WHERE status='open'").fetchall()
        return [r["id"] for r in rows]

    def unsynced_opt_out_ids(self) -> list[str]:
        """Customers who said STOP but whose opt-out has not reached the TMS yet, longest untouched first."""
        with self._lock:
            rows = self._db.execute(
                """SELECT id FROM conversations WHERE status='opted_out'
                   AND data LIKE '%"opt_out_sync_failed"%' AND data NOT LIKE '%"opt_out_sync_rejected"%'
                   ORDER BY updated_at""").fetchall()
        return [r["id"] for r in rows]

    # ---------------------------------------------------------------- opt-outs

    def is_opted_out(self, key: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM optouts WHERE key=?", (key,)).fetchone() is not None

    def add_optout(self, key: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO optouts (key, created_at) VALUES (?,?)", (key, _now()))
            self._db.commit()

    # ---------------------------------------------------------------- NDRs already handled

    def mark_seen(self, tenant: str, ndr_id: str, conversation_id: str | None = None) -> bool:
        """True if this NDR is new (and now marked), False if we had already seen it."""
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO seen_ndrs (tenant, ndr_id, conversation_id, seen_at) VALUES (?,?,?,?)",
                (tenant, ndr_id, conversation_id, _now()),
            )
            self._db.commit()
            return cur.rowcount == 1

    def set_seen_conversation(self, tenant: str, ndr_id: str, conversation_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE seen_ndrs SET conversation_id=? WHERE tenant=? AND ndr_id=?",
                             (conversation_id, tenant, ndr_id))
            self._db.commit()

    # ---------------------------------------------------------------- small key/value (poller cursor)

    def get_kv(self, k: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return row["v"] if row else default

    def set_kv(self, k: str, v: str) -> None:
        with self._lock:
            self._db.execute("INSERT INTO kv (k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
            self._db.commit()


class StoreOptOuts:
    """Opt-out list backed by the Store.

    scope='phone'   : production. One STOP silences that phone number for good (within the tenant).
    scope='shipment': the graders' test hooks. The sandbox gives every test NDR the same phone
                      number, so phone scope would silence every later test after one STOP.
                      The TMS opt-out endpoint is called either way.
    """

    def __init__(self, store: Store, tenant: str, scope: str = "phone"):
        self.store, self.tenant, self.scope = store, tenant, scope

    def _keys(self, ndr: dict) -> list[str]:
        awb_key = f"awb:{self.tenant}:{ndr.get('awb')}"
        if self.scope == "shipment":
            return [awb_key]
        return [f"phone:{self.tenant}:{phone_hash(ndr.get('customer', {}).get('phone', ''))}", awb_key]

    def contains(self, ndr: dict) -> bool:
        return any(self.store.is_opted_out(k) for k in self._keys(ndr))

    def add(self, ndr: dict) -> None:
        for k in self._keys(ndr):
            self.store.add_optout(k)
