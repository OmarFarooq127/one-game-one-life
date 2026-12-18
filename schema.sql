CREATE TABLE IF NOT EXISTS settings (
 id INTEGER PRIMARY KEY CHECK(id=1), current_event_day TEXT NOT NULL DEFAULT 'tuesday',
 return_bonus_tokens INTEGER NOT NULL DEFAULT 2, admin_pin_hash TEXT, usb_folder TEXT,
 last_backup TEXT, backup_error TEXT, session_key TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS players (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone_last4 TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cards (
 code TEXT PRIMARY KEY, player_id INTEGER REFERENCES players, status TEXT NOT NULL CHECK(status IN ('unused','active','disabled')),
 batch TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_card ON cards(player_id) WHERE status='active';
CREATE TABLE IF NOT EXISTS games (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL CHECK(type IN ('match','rental')),
 fee_pkr INTEGER NOT NULL CHECK(fee_pkr>=0), reward_tokens INTEGER NOT NULL CHECK(reward_tokens>=0),
 min_players INTEGER NOT NULL, max_players INTEGER NOT NULL, allow_pvp INTEGER NOT NULL,
 allow_house INTEGER NOT NULL, visible INTEGER NOT NULL, placeholder INTEGER NOT NULL DEFAULT 0,
 icon TEXT NOT NULL DEFAULT 'gamepad', archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))
);
CREATE TABLE IF NOT EXISTS matches (
 id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games, mode TEXT NOT NULL CHECK(mode IN ('pvp','house')),
 status TEXT NOT NULL CHECK(status IN ('open','completed','cancelled')), outcome TEXT CHECK(outcome IN ('winners','house','draw')),
 fee_snapshot INTEGER NOT NULL, reward_snapshot INTEGER NOT NULL, event_day TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS match_players (
 match_id INTEGER REFERENCES matches, player_id INTEGER REFERENCES players, is_winner INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(match_id,player_id)
);
CREATE TABLE IF NOT EXISTS rentals (
 id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games, item_name TEXT NOT NULL,
 player_id INTEGER REFERENCES players, event_day TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments (
 id INTEGER PRIMARY KEY, match_id INTEGER REFERENCES matches, rental_id INTEGER REFERENCES rentals,
 player_id INTEGER REFERENCES players, amount_pkr INTEGER NOT NULL,
 method TEXT NOT NULL CHECK(method IN ('cash','transfer')), event_day TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reverses_id INTEGER UNIQUE REFERENCES payments,
 CHECK((match_id IS NULL) != (rental_id IS NULL))
);
CREATE TABLE IF NOT EXISTS token_ledger (
 id INTEGER PRIMARY KEY, player_id INTEGER NOT NULL REFERENCES players, delta INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('win','redeem','bonus','adjust','reversal')), reference INTEGER,
 reason TEXT NOT NULL, event_day TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 reverses_id INTEGER UNIQUE REFERENCES token_ledger
);
CREATE UNIQUE INDEX IF NOT EXISTS one_bonus ON token_ledger(player_id) WHERE kind='bonus';
CREATE TABLE IF NOT EXISTS prizes (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, cost_tokens INTEGER NOT NULL CHECK(cost_tokens>0),
 stock INTEGER NOT NULL CHECK(stock>=0), available_day TEXT NOT NULL CHECK(available_day IN ('any','tuesday','friday')),
 visible INTEGER NOT NULL, placeholder INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS redemptions (
 id INTEGER PRIMARY KEY, player_id INTEGER NOT NULL REFERENCES players, prize_id INTEGER NOT NULL REFERENCES prizes,
 cost_snapshot INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('done','reversed')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS audit_log (
 id INTEGER PRIMARY KEY, action TEXT NOT NULL, details TEXT NOT NULL, entity TEXT, entity_id INTEGER,
 event_day TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS requests (nonce TEXT PRIMARY KEY, destination TEXT NOT NULL);
