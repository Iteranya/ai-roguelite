import json
import sqlite3
from dataclasses import asdict, fields, is_dataclass
from pathlib import Path
from types import UnionType
from typing import Union, get_args, get_origin, get_type_hints
from uuid import uuid4

from models import Campaign

# --------------------
# DATABASE
# --------------------

# One Campaign = one row. The whole dataclass tree (Persona, Stats,
# Events, Sprites...) is stored as JSON in the `data` column.


class Database:
    def __init__(self, path: str | Path = "ai_roguelite.db"):
        path = Path(path)
        if str(path.parent):
            path.parent.mkdir(parents=True, exist_ok=True)

        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS campaigns (
                id   TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- Create --------------------------------------------------

    def create_campaign(self, campaign: Campaign) -> Campaign:
        if not campaign.id:
            campaign.id = uuid4().hex

        self.conn.execute(
            "INSERT INTO campaigns (id, name, data) VALUES (?, ?, ?)",
            (campaign.id, campaign.name, json.dumps(asdict(campaign))),
        )
        self.conn.commit()
        return campaign

    # -- Read ----------------------------------------------------

    def get_campaign(self, campaign_id: str) -> Campaign | None:
        row = self.conn.execute(
            "SELECT data FROM campaigns WHERE id = ?", (campaign_id,)
        ).fetchone()
        if row is None:
            return None
        return _build(Campaign, json.loads(row[0]))

    def list_campaigns(self) -> list[Campaign]:
        rows = self.conn.execute(
            "SELECT data FROM campaigns ORDER BY name"
        ).fetchall()
        return [_build(Campaign, json.loads(row[0])) for row in rows]

    # -- Update --------------------------------------------------

    def update_campaign(self, campaign: Campaign) -> Campaign:
        cur = self.conn.execute(
            "UPDATE campaigns SET name = ?, data = ? WHERE id = ?",
            (campaign.name, json.dumps(asdict(campaign)), campaign.id),
        )
        self.conn.commit()
        if cur.rowcount == 0:
            raise ValueError(f"Campaign not found: {campaign.id}")
        return campaign

    # -- Delete --------------------------------------------------

    def delete_campaign(self, campaign_id: str) -> bool:
        cur = self.conn.execute(
            "DELETE FROM campaigns WHERE id = ?", (campaign_id,)
        )
        self.conn.commit()
        return cur.rowcount > 0


# --------------------
# JSON -> dataclass
# --------------------

# Rebuild nested dataclasses (Campaign -> Persona -> Outfit -> Image...)
# from plain dicts. Types come from the dataclass annotations themselves,
# so new fields get picked up automatically.

def _build(cls, data: dict):
    hints = get_type_hints(cls)
    kwargs = {}
    for f in fields(cls):
        if f.name in data:
            kwargs[f.name] = _value(hints.get(f.name), data[f.name])
    return cls(**kwargs)


def _value(tp, value):
    if value is None or tp is None:
        return value

    origin = get_origin(tp)

    if origin is Union or isinstance(tp, UnionType):
        inner = next(a for a in get_args(tp) if a is not type(None))
        return _value(inner, value)

    if origin is list:
        return [_value(get_args(tp)[0], v) for v in value]

    if origin is dict:
        key_t, val_t = get_args(tp)
        return {k: _value(val_t, v) for k, v in value.items()}

    if is_dataclass(tp):
        return _build(tp, value)

    return value