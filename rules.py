from store import Rule, audit, settings


def number(value, label, minimum=0, maximum=1_000_000_000):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise Rule(f"Enter a whole number for {label}.") from None
    if not minimum <= number <= maximum:
        raise Rule(f"{label.capitalize()} must be between {minimum} and {maximum}.")
    return number


def player_limits(form, allows_pvp):
    low = number(form.get("min"), "minimum players", 1, 100)
    high = number(form.get("max"), "maximum players", max(low, 2 if allows_pvp else 1), 100)
    return low, high


def name_value(value):
    name = value.strip()
    if not name or len(name) > 120:
        raise Rule("Enter a name of 1 to 120 characters.")
    return name


def find(db, table, item_id):
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
    if row is None:
        raise Rule("That record could not be found.")
    return row


def normalize(code):
    return "OGOL-" + code.strip().upper().removeprefix("OGOL-")


def card(db, code, expected):
    row = db.execute("SELECT * FROM cards WHERE code=?", (normalize(code),)).fetchone()
    if row is None:
        raise Rule("That card code does not exist.")
    if row["status"] != expected:
        raise Rule({"active": "That card is already claimed.", "disabled": "That card was disabled.",
                    "unused": "That card has not been registered."}[row["status"]])
    return row


class DuplicateName(Rule):
    pass


def register(db, code, name, *, override=False):
    code = card(db, code, "unused")["code"]
    name = name_value(name)
    duplicate = db.execute("SELECT 1 FROM players WHERE lower(name)=lower(?)", (name,)).fetchone()
    if duplicate and not override:
        raise DuplicateName("A player already has this name.")
    player = db.execute("INSERT INTO players(name,phone_last4) VALUES(?,'')", (name,)).lastrowid
    db.execute("UPDATE cards SET player_id=?,status='active' WHERE code=?", (player, code))
    audit(db, "Player registered", f"{name} · {code}" + (" · duplicate override" if duplicate else ""), "player", player)
    return player


def replace(db, player, new_code):
    find(db, "players", player)
    code = card(db, new_code, "unused")["code"]
    old = db.execute("SELECT code FROM cards WHERE player_id=? AND status='active'", (player,)).fetchone()
    if not old:
        raise Rule("That player has no active card.")
    db.execute("UPDATE cards SET status='disabled' WHERE code=?", (old["code"],))
    db.execute("UPDATE cards SET player_id=?,status='active' WHERE code=?", (player, code))
    audit(db, "Card replaced", f"{old['code']} → {code}", "player", player)


def day(db):
    return settings(db)["current_event_day"]


def balance(db, player):
    return db.execute("SELECT coalesce(sum(delta),0) FROM token_ledger WHERE player_id=?", (player,)).fetchone()[0]


def ledger(db, player, delta, kind, ref, reason, reverses=None):
    return db.execute("""INSERT INTO token_ledger(player_id,delta,kind,reference,reason,event_day,reverses_id)
                         VALUES(?,?,?,?,?,?,?)""", (player, delta, kind, ref, reason, day(db), reverses)).lastrowid


def bonus_eligible(db, player):
    return day(db) == "friday" and db.execute("""
        SELECT 1 FROM matches m JOIN match_players mp ON mp.match_id=m.id
        WHERE mp.player_id=? AND m.event_day='tuesday' AND m.status!='cancelled'
          AND NOT EXISTS(SELECT 1 FROM token_ledger WHERE player_id=? AND kind='bonus')
    """, (player, player)).fetchone() is not None


def bonus(db, player):
    if not bonus_eligible(db, player):
        raise Rule("This player has no unclaimed Friday return bonus.")
    amount = settings(db)["return_bonus_tokens"]
    ledger(db, player, amount, "bonus", None, "Friday return check-in")
    audit(db, "Return bonus", f"{amount} tokens", "player", player)


def payment(db, amount, method, player, match=None, rental=None, reverses=None):
    if method not in ("cash", "transfer"):
        raise Rule("Choose cash or transfer.")
    return db.execute("""INSERT INTO payments(amount_pkr,method,player_id,match_id,rental_id,event_day,reverses_id)
                         VALUES(?,?,?,?,?,?,?)""", (amount, method, player, match, rental, day(db), reverses)).lastrowid


def live_payments(db, column, item):
    return db.execute(f"""SELECT p.* FROM payments p WHERE p.{column}=? AND p.amount_pkr>=0
           AND NOT (p.reverses_id IS NOT NULL AND p.amount_pkr=0)
           AND NOT EXISTS(SELECT 1 FROM payments r WHERE r.reverses_id=p.id)""", (item,)).fetchall()


def refund(db, row):
    return payment(db, -row["amount_pkr"], row["method"], row["player_id"], row["match_id"], row["rental_id"], row["id"])


def correct_payment(db, payment_id, amount, method):
    row = find(db, "payments", payment_id)
    column = "match_id" if row["match_id"] is not None else "rental_id"
    if not any(p["id"] == payment_id for p in live_payments(db, column, row[column])):
        raise Rule("That payment has already been reversed.")
    refund(db, row)
    new_id = payment(db, amount, method, row["player_id"], row["match_id"], row["rental_id"])
    audit(db, "Payment corrected", f"PKR {row['amount_pkr']} {row['method']} → PKR {amount} {method}",
          "payment", new_id)


def start_match(db, game_id, mode, entries):
    game = find(db, "games", game_id)
    if not game["visible"] or game["archived"] or game["type"] != "match" or mode not in ("pvp", "house") or not game[f"allow_{mode}"]:
        raise Rule("Choose a visible game and an allowed mode.")
    minimum = max(game["min_players"], 2 if mode == "pvp" else 1)
    if not minimum <= len(entries) <= game["max_players"]:
        raise Rule(f"This mode needs {minimum} to {game['max_players']} players.")
    if len({entry[0] for entry in entries}) != len(entries):
        raise Rule("A player can appear only once.")
    match = db.execute("""INSERT INTO matches(game_id,mode,status,fee_snapshot,reward_snapshot,event_day)
                         VALUES(?,?,'open',?,?,?)""", (game_id, mode, game["fee_pkr"], game["reward_tokens"], day(db))).lastrowid
    for player, amount, method in entries:
        if not find(db, "players", player)["active"]:
            raise Rule("An inactive player cannot play.")
        db.execute("INSERT INTO match_players(match_id,player_id) VALUES(?,?)", (match, player))
        payment(db, number(amount, "payment"), method, player, match=match)
    audit(db, "Match started", f"{game['name']} · {mode} · {len(entries)} players", "match", match)
    return match


def reverse_win_rows(db, match, new_winners, reward, override_reason):
    rows = db.execute("""SELECT w.* FROM token_ledger w WHERE kind='win' AND reference=?
                      AND NOT EXISTS(SELECT 1 FROM token_ledger r WHERE r.reverses_id=w.id)""", (match,)).fetchall()
    for row in rows:
        player = row["player_id"]
        resulting = balance(db, player) - row["delta"] + (reward if player in new_winners else 0)
        if resulting < 0 and resulting < balance(db, player) and not override_reason:
            raise Rule(f"Reversal would leave player #{player} with {resulting} tokens. In History, undo a prize claim if the prize was returned, or use the logged override on this match.")
        reason = "Match award reversed"
        if resulting < 0 and override_reason:
            reason += f" · Override: {override_reason}"
            audit(db, "Negative balance override", f"Player #{player} · {override_reason}", "match", match)
        ledger(db, player, -row["delta"], "reversal", match, reason, row["id"])


def result(db, match_id, outcome, winners, *, correcting=False, override_reason=""):
    match = find(db, "matches", match_id)
    if match["status"] != ("completed" if correcting else "open"):
        raise Rule("This match is no longer in the required state.")
    players = {r[0] for r in db.execute("SELECT player_id FROM match_players WHERE match_id=?", (match_id,))}
    if outcome not in ("winners", "draw", "house") or (outcome == "house" and match["mode"] != "house"):
        raise Rule("Choose an outcome allowed in this mode.")
    if not winners <= players or (outcome == "winners") != bool(winners):
        raise Rule("Select winning players only for a player-win result.")
    reward = match["reward_snapshot"]
    if correcting:
        current = {r[0] for r in db.execute("SELECT player_id FROM match_players WHERE match_id=? AND is_winner=1", (match_id,))}
        if match["outcome"] == outcome and current == winners:
            raise Rule("That result is already recorded.")
        reverse_win_rows(db, match_id, winners, reward, override_reason)
    db.execute("UPDATE match_players SET is_winner=0 WHERE match_id=?", (match_id,))
    for player in sorted(winners):
        db.execute("UPDATE match_players SET is_winner=1 WHERE match_id=? AND player_id=?", (match_id, player))
        ledger(db, player, reward, "win", match_id, "Match win")
    db.execute("UPDATE matches SET status='completed',outcome=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (outcome, match_id))
    audit(db, "Result corrected" if correcting else "Match completed",
          f"Match #{match_id} · {outcome} · winners {', '.join(map(str, sorted(winners))) or 'none'}", "match", match_id)


def void_match(db, match_id, refund_players=None, override_reason=""):
    match = find(db, "matches", match_id)
    if match["status"] == "cancelled":
        raise Rule("This match was already cancelled or voided.")
    if match["status"] == "completed":
        reverse_win_rows(db, match_id, set(), 0, override_reason)
    for row in live_payments(db, "match_id", match_id):
        if match["status"] == "open" or refund_players is None or row["player_id"] in refund_players:
            refund(db, row)
    db.execute("UPDATE matches SET status='cancelled',updated_at=CURRENT_TIMESTAMP WHERE id=?", (match_id,))
    audit(db, "Match cancelled" if match["status"] == "open" else "Match voided", f"Match #{match_id}", "match", match_id)


def redeem(db, player, prize_id):
    find(db, "players", player)
    prize = find(db, "prizes", prize_id)
    if not prize["visible"] or prize["available_day"] not in ("any", day(db)):
        raise Rule("This prize is locked today.")
    if prize["stock"] < 1:
        raise Rule("This prize is out of stock.")
    cost = prize["cost_tokens"]
    if balance(db, player) < cost:
        raise Rule("This player has insufficient tokens.")
    redemption = db.execute("INSERT INTO redemptions(player_id,prize_id,cost_snapshot,status) VALUES(?,?,?,'done')",
                            (player, prize_id, cost)).lastrowid
    db.execute("UPDATE prizes SET stock=stock-1 WHERE id=?", (prize_id,))
    ledger(db, player, -cost, "redeem", redemption, prize["name"])
    audit(db, "Prize redeemed", f"{prize['name']} · player #{player} · {cost} tokens", "redemption", redemption)
    return redemption


def undo_redemption(db, redemption):
    row = find(db, "redemptions", redemption)
    if row["status"] != "done":
        raise Rule("That prize claim was already undone.")
    entry = db.execute("SELECT id FROM token_ledger WHERE reference=? AND kind='redeem'", (redemption,)).fetchone()
    ledger(db, row["player_id"], row["cost_snapshot"], "reversal", redemption, "Prize returned", entry["id"])
    db.execute("UPDATE prizes SET stock=stock+1 WHERE id=?", (row["prize_id"],))
    db.execute("UPDATE redemptions SET status='reversed' WHERE id=?", (redemption,))
    audit(db, "Redemption undone", f"Claim #{redemption} · prize returned", "redemption", redemption)


def adjustment(db, player, delta, reason, override=False):
    find(db, "players", player)
    reason = name_value(reason)
    if not delta:
        raise Rule("Enter a nonzero adjustment.")
    if delta < 0 and balance(db, player) + delta < 0:
        if not override:
            raise Rule("This adjustment would make the balance negative. Confirm the override to continue.")
        reason = "Negative balance override: " + reason
    entry = ledger(db, player, delta, "adjust", None, reason)
    audit(db, "Tokens adjusted", f"Player #{player} · {delta:+} · {reason}", "ledger", entry)
