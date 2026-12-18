import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("OGOL_DB", ROOT / "data/event.db")).resolve()
GAME_ICONS = {
    "gamepad": "Controller", "cards": "Cards", "dice": "Dice",
    "bolt": "Lightning", "mountain": "Mountain", "quiz": "Quiz", "grid": "Board", "ludo": "Ludo board",
}
SEED_ICONS = {
    "Draft Wars: Build a Team": "cards", "Draft Wars: Build a Character": "cards",
    "Anime Trivia": "quiz", "Buzzwire": "bolt", "Liar's Dice": "dice",
    "Eleven Peaks": "mountain", "Sequence": "grid", "Ludo": "ludo", "Classic Cards": "cards",
}
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


class Rule(ValueError):
    pass


def connect(path=DATABASE):
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def setup(path=DATABASE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextmanager_db(path) as db:
        db.executescript((ROOT / "schema.sql").read_text())
        with transaction(db):
            columns = {row["name"] for row in db.execute("PRAGMA table_info(games)")}
            if "icon" not in columns:
                db.execute("ALTER TABLE games ADD COLUMN icon TEXT NOT NULL DEFAULT 'gamepad'")
                set_seed_icons(db)
            if "archived" not in columns:
                db.execute("ALTER TABLE games ADD COLUMN archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))")
            if db.execute("SELECT 1 FROM settings").fetchone():
                enable_default_rentals(db)
                return
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO settings(id,session_key) VALUES(1,?)", (secrets.token_hex(32),))
            games = [
                ("Draft Wars: Build a Team", 100, 3, 6),
                ("Draft Wars: Build a Character", 100, 3, 6),
                ("Anime Trivia", 100, 3, 8),
                ("Buzzwire", 50, 2, 4),
                ("Liar's Dice", 100, 3, 6),
                ("Eleven Peaks", 100, 3, 4),
                ("Sequence", 100, 3, 12),
            ]
            db.executemany("INSERT INTO games(name,type,fee_pkr,reward_tokens,min_players,max_players,allow_pvp,allow_house,visible,placeholder) VALUES(?,'match',?,?,1,?,1,1,1,1)", games)
            db.executemany("INSERT INTO games(name,type,fee_pkr,reward_tokens,min_players,max_players,allow_pvp,allow_house,visible,placeholder) VALUES(?,'rental',100,0,1,1,0,0,1,1)",
                           [("Ludo",), ("Classic Cards",)])
            set_seed_icons(db)
            db.executemany("INSERT INTO prizes VALUES(NULL,?,?,?,?,1,1)",
                           [("Small",5,30,"any"), ("Medium",15,15,"any"), ("Large",40,5,"any"),
                            ("Friday Special",60,2,"friday")])


def enable_default_rentals(db):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return
    for name, icon in (("Ludo", "ludo"), ("Classic Cards", "cards")):
        item = db.execute("""SELECT id,visible FROM games
            WHERE type='rental' AND name=? AND placeholder=1 AND archived=0
              AND NOT EXISTS(SELECT 1 FROM audit_log WHERE entity='game' AND entity_id=games.id)
        """, (name,)).fetchone()
        if item:
            db.execute("UPDATE games SET visible=1,icon=? WHERE id=?", (icon, item["id"]))
            if not item["visible"]:
                audit(db, "Default rental enabled", name, "game", item["id"])
    db.execute("PRAGMA user_version=1")


def set_seed_icons(db):
    db.executemany("UPDATE games SET icon=? WHERE name=?", [(icon, name) for name, icon in SEED_ICONS.items()])


@contextmanager
def contextmanager_db(path=DATABASE):
    db = connect(path)
    try:
        yield db
    finally:
        db.close()


def settings(db):
    return db.execute("SELECT * FROM settings WHERE id=1").fetchone()


def audit(db, action, details, entity=None, entity_id=None):
    db.execute("INSERT INTO audit_log(action,details,entity,entity_id,event_day) VALUES(?,?,?,?,?)",
               (action, details, entity, entity_id, settings(db)["current_event_day"]))


def generate(db, count):
    if not 1 <= count <= 1000:
        raise Rule("Enter a batch size from 1 to 1000.")
    batch = secrets.token_hex(8)
    codes = []
    while len(codes) < count:
        code = "OGOL-" + "".join(secrets.choice(ALPHABET) for _ in range(4))
        if db.execute("INSERT OR IGNORE INTO cards VALUES(?,NULL,'unused',?)", (code,batch)).rowcount:
            codes.append(code)
    audit(db, "Cards generated", f"{count} cards · {batch}")
    return batch, codes
