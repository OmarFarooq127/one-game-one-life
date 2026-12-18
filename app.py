import argparse
import csv
import functools
import io
import re
import secrets
import threading
from pathlib import Path

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import rules as r
from backups import restore, run_backup
from cards import pdf_bytes
from process_lock import event_lock
from store import DATABASE, GAME_ICONS, Rule, audit, connect, contextmanager_db, generate, settings, setup, transaction


def pin_hash(pin):
    if not re.fullmatch(r"[0-9]{4,12}", pin):
        raise Rule("Use 4 to 12 ASCII digits for the PIN.")
    return generate_password_hash(pin)


def create_app(path=DATABASE):
    path = Path(path).resolve()
    setup(path)
    app = Flask(__name__)
    with contextmanager_db(path) as db:
        app.secret_key = settings(db)["session_key"]
    app.config.update(MAX_CONTENT_LENGTH=256_000, SESSION_COOKIE_SAMESITE="Strict",
                      TRUSTED_HOSTS=["127.0.0.1", "localhost"])

    @app.after_request
    def local_assets(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    def db():
        if "db" not in g:
            g.db = connect(path)
        return g.db

    @app.teardown_appcontext
    def close(_):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def protect():
        if request.endpoint == "static":
            return
        g.settings = settings(db())
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(24)
        if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", ""), session["csrf"]):
            abort(400, "Reload the page and try again.")
        if not g.settings["admin_pin_hash"] and request.endpoint != "pin":
            return redirect(url_for("pin"))

    def authorized():
        return bool(g.settings["admin_pin_hash"] and
                    session.get("admin_token") == g.settings["admin_pin_hash"].rsplit("$", 2)[1])

    def admin_only(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            if not authorized():
                flash("Enter the Admin PIN to continue.", "error")
                section = request.args.get("section") if request.endpoint == "admin" else None
                return redirect(url_for("pin", section="rentals" if section == "rentals" else None))
            return fn(*args, **kwargs)
        return wrapped

    @app.context_processor
    def context():
        return dict(nonce=lambda: secrets.token_urlsafe(24), authorized=authorized)

    def act(callback, on_error, message):
        key = request.form.get("nonce", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{24,64}", key):
            abort(400, "Reload the form and try again.")
        try:
            with transaction(db()):
                previous = db().execute("SELECT destination FROM requests WHERE nonce=?", (key,)).fetchone()
                if previous:
                    return redirect(previous["destination"], code=303)
                destination = callback()
                db().execute("INSERT INTO requests VALUES(?,?)", (key, destination))
        except Rule as exc:
            flash(str(exc), "error")
            return on_error()
        flash(message, "success")
        return redirect(destination, code=303)

    @app.errorhandler(Rule)
    def invalid(exc):
        return render_template("error.html", message=str(exc)), 400

    @app.route("/pin", methods=["GET", "POST"])
    def pin():
        first = not g.settings["admin_pin_hash"]
        if request.method == "POST":
            entered = request.form.get("pin", "")
            try:
                with transaction(db()):
                    saved = settings(db())["admin_pin_hash"]
                    if not saved:
                        if entered != request.form.get("confirm"):
                            raise Rule("The two PIN entries must match.")
                        saved = pin_hash(entered)
                        db().execute("UPDATE settings SET admin_pin_hash=? WHERE id=1", (saved,))
                        audit(db(), "Admin PIN set", "First-run setup")
                    elif not check_password_hash(saved, entered):
                        raise Rule("Incorrect Admin PIN.")
                session["admin_token"] = saved.rsplit("$", 2)[1]
                section = "rental-catalog" if request.args.get("section") == "rentals" else None
                return redirect(url_for("home") if first else url_for("admin", _anchor=section), code=303)
            except Rule as exc:
                flash(str(exc), "error")
        return render_template("pin.html", first=first)

    @app.post("/lock")
    def lock():
        session.pop("admin_token", None)
        return redirect(url_for("home"), code=303)

    def search(term):
        term = term.strip()
        if not term:
            return []
        return db().execute("""SELECT p.*,c.code FROM players p LEFT JOIN cards c ON c.player_id=p.id AND c.status='active'
            WHERE instr(lower(p.name),lower(?))>0 OR c.code=?
            ORDER BY p.name,p.id LIMIT 80""", (term, r.normalize(term))).fetchall()

    @app.get("/")
    def home():
        opened = db().execute("""SELECT m.*,g.name,group_concat(p.name, ', ') AS names FROM matches m
          JOIN games g ON m.game_id=g.id JOIN match_players mp ON mp.match_id=m.id
          JOIN players p ON p.id=mp.player_id WHERE m.status='open' GROUP BY m.id ORDER BY m.id DESC""").fetchall()
        return render_template("home.html", opened=opened)

    @app.get("/players")
    def players():
        code, term = request.args.get("code", "").strip(), request.args.get("q", "").strip()
        if code:
            try:
                return redirect(url_for("player", player_id=r.card(db(), code, "active")["player_id"]))
            except Rule as exc:
                flash(str(exc), "error")
                if db().execute("SELECT 1 FROM cards WHERE code=? AND status='unused'", (r.normalize(code),)).fetchone():
                    return redirect(url_for("register", code=r.normalize(code)))
        if term:
            found = db().execute("SELECT status,player_id FROM cards WHERE code=?", (r.normalize(term),)).fetchone()
            if found:
                if found["status"] == "active":
                    return redirect(url_for("player", player_id=found["player_id"]))
                flash("That card was disabled." if found["status"] == "disabled" else "That card has not been registered.", "error")
        return render_template("players.html", found=search(term), term=term)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        duplicate = False

        def page():
            values = request.form if request.method == "POST" else request.args
            return render_template("register.html", values=values, duplicate=duplicate)

        def save():
            nonlocal duplicate
            try:
                new = r.register(db(), request.form.get("code", ""), request.form.get("name", ""),
                                 override="override" in request.form)
            except r.DuplicateName:
                duplicate = True
                raise
            return url_for("player", player_id=new)

        return act(save, page, "Player registered.") if request.method == "POST" else page()

    @app.get("/players/<int:player_id>")
    def player(player_id):
        record = r.find(db(), "players", player_id)
        return render_template(
            "player.html", player=record, balance=r.balance(db(), player_id), eligible=r.bonus_eligible(db(), player_id),
            cards=db().execute("SELECT * FROM cards WHERE player_id=? ORDER BY status", (player_id,)).fetchall(),
            entries=db().execute("SELECT * FROM token_ledger WHERE player_id=? ORDER BY id DESC", (player_id,)).fetchall(),
            payments=db().execute("SELECT * FROM payments WHERE player_id=? ORDER BY id DESC", (player_id,)).fetchall(),
            matches=db().execute("""SELECT m.*,g.name,mp.is_winner FROM match_players mp JOIN matches m ON mp.match_id=m.id
                                     JOIN games g ON g.id=m.game_id WHERE mp.player_id=? ORDER BY m.id DESC""", (player_id,)).fetchall(),
            redemptions=db().execute("""SELECT d.*,p.name FROM redemptions d JOIN prizes p ON p.id=d.prize_id
                                        WHERE d.player_id=? ORDER BY d.id DESC""", (player_id,)).fetchall(),
        )

    @app.post("/players/<int:player_id>/<action>")
    def player_change(player_id, action):
        destination = url_for("player", player_id=player_id)

        def save():
            r.find(db(), "players", player_id)
            if action == "replace":
                r.replace(db(), player_id, request.form.get("code", ""))
            elif action == "bonus":
                r.bonus(db(), player_id)
            elif action == "edit":
                name = r.name_value(request.form.get("name", ""))
                old = r.find(db(), "players", player_id)
                db().execute("UPDATE players SET name=? WHERE id=?", (name, player_id))
                audit(db(), "Player edited", f"{old['name']} → {name}", "player", player_id)
            else:
                abort(404)
            return destination

        return act(save, lambda: redirect(destination), "Player updated.")

    @app.route("/matches/new", methods=["GET", "POST"])
    def new_match():
        games = db().execute("SELECT * FROM games WHERE type='match' AND visible=1 AND archived=0 ORDER BY id").fetchall()
        rematch = request.args.get("rematch", type=int)
        old = r.find(db(), "matches", rematch) if rematch else None

        def page():
            code_fields = request.form.getlist("player_code")
            rows = []
            for code, amount, method in zip(code_fields, request.form.getlist("amount"), request.form.getlist("method")):
                rows.append(dict(code=code, amount=amount, method=method, name=""))
            if old and request.method == "GET":
                roster = db().execute("""SELECT p.name,c.code FROM match_players mp JOIN players p ON p.id=mp.player_id
                    LEFT JOIN cards c ON c.player_id=p.id AND c.status='active' WHERE mp.match_id=?""", (rematch,))
                rows = [dict(code=row["code"] or "", amount="", method="cash", name=row["name"]) for row in roster]
            if request.method == "GET" and not old and request.args.get("player", type=int):
                player_id = request.args.get("player", type=int)
                active = db().execute("""SELECT p.name,c.code FROM players p JOIN cards c ON c.player_id=p.id
                    WHERE p.id=? AND p.active=1 AND c.status='active'""", (player_id,)).fetchone()
                if active:
                    rows = [dict(code=active["code"], amount="", method="cash", name=active["name"]),
                            dict(code="", amount="", method="cash", name="")]
            chosen = request.form.get("game", type=int) or (old["game_id"] if old else None)
            mode = request.form.get("mode") or (old["mode"] if old else "pvp")
            return render_template("new_match.html", games=games, chosen=chosen, mode=mode, rows=rows)

        def save():
            game_id = request.form.get("game", type=int)
            game = r.find(db(), "games", game_id)
            entries = []
            codes = request.form.getlist("player_code")
            amounts = request.form.getlist("amount")
            methods = request.form.getlist("method")
            if len(codes) != len(amounts) or len(codes) != len(methods):
                raise Rule("Every player needs one amount and payment method.")
            for code, amount, method in zip(codes, amounts, methods):
                if code.strip():
                    entry = r.card(db(), code, "active")
                    entries.append((entry["player_id"], amount if amount.strip() else game["fee_pkr"], method))
                elif amount.strip():
                    raise Rule("Enter a card code for each payment.")
            match = r.start_match(db(), game_id, request.form.get("mode"), entries)
            return url_for("match", match_id=match)

        return act(save, page, "Match started and payments recorded.") if request.method == "POST" else page()

    @app.get("/players/search.json")
    def player_search():
        return [dict(id=row["id"], name=row["name"], code=row["code"])
                for row in search(request.args.get("q", "")) if row["code"]]

    @app.get("/players/check-in.json")
    def check_in_lookup():
        try:
            record = r.card(db(), request.args.get("code", ""), "active")
        except Rule as exc:
            return {"name": None, "error": str(exc)}
        player_id = record["player_id"]
        player = r.find(db(), "players", player_id)
        return {"name": player["name"],
                "url": url_for("player", player_id=player_id) if r.bonus_eligible(db(), player_id) else None}

    @app.get("/matches/<int:match_id>")
    def match(match_id):
        record = r.find(db(), "matches", match_id)
        game = r.find(db(), "games", record["game_id"])
        roster = db().execute("""SELECT p.*,mp.is_winner FROM match_players mp JOIN players p ON p.id=mp.player_id
                                WHERE mp.match_id=? ORDER BY mp.rowid""", (match_id,)).fetchall()
        return render_template("match.html", match=record, game=game, roster=roster,
                               payments=r.live_payments(db(), "match_id", match_id))

    @app.post("/matches/<int:match_id>/<action>")
    def match_change(match_id, action):
        destination = url_for("match", match_id=match_id)

        def save():
            reason = request.form.get("override_reason", "").strip()
            if reason:
                reason = r.name_value(reason)
            if action in ("finish", "correct"):
                winners = {r.number(value, "player", 1) for value in request.form.getlist("winner")}
                r.result(db(), match_id, request.form.get("outcome"), winners,
                         correcting=action == "correct", override_reason=reason if action == "correct" else "")
            elif action == "void":
                players = {r.number(value, "player", 1) for value in request.form.getlist("refund")}
                r.void_match(db(), match_id, players, reason)
            else:
                abort(404)
            return destination

        return act(save, lambda: redirect(destination), "Match updated.")

    @app.route("/shop", methods=["GET", "POST"])
    def shop():
        player_id = request.values.get("player", type=int)
        code = request.args.get("code", "").strip()
        if code:
            try:
                return redirect(url_for("shop", player=r.card(db(), code, "active")["player_id"]))
            except Rule as exc:
                flash(str(exc), "error")
        record = r.find(db(), "players", player_id) if player_id else None

        def page():
            prizes = db().execute("SELECT * FROM prizes WHERE visible=1 ORDER BY cost_tokens").fetchall()
            return render_template("shop.html", player=record, prizes=prizes,
                                   balance=r.balance(db(), player_id) if record else None,
                                   eligible=r.bonus_eligible(db(), player_id) if record else False)

        def save():
            r.redeem(db(), player_id, request.form.get("prize", type=int))
            return url_for("shop", player=player_id)

        return act(save, page, "Prize given. Tokens and stock updated.") if request.method == "POST" else page()

    @app.post("/redemptions/<int:item>/undo")
    def redemption_undo(item):
        def save():
            if "returned" not in request.form:
                raise Rule("Confirm that the prize was returned.")
            r.undo_redemption(db(), item)
            return url_for("history")
        return act(save, lambda: redirect(url_for("history")), "Tokens and stock restored.")

    @app.get("/history")
    def history():
        event_day = request.args.get("day", "")
        entity = request.args.get("entity", "")
        rows = db().execute("""SELECT * FROM audit_log WHERE (?='' OR event_day=?) AND (?='' OR entity=?)
                               ORDER BY id DESC""", (event_day, event_day, entity, entity)).fetchall()
        redemptions = {row[0] for row in db().execute("SELECT id FROM redemptions WHERE status='done'")}
        payments = db().execute("""SELECT p.*,pl.name FROM payments p LEFT JOIN players pl ON p.player_id=pl.id
            WHERE (?='' OR p.event_day=?) AND p.reverses_id IS NULL AND
            NOT EXISTS(SELECT 1 FROM payments other WHERE other.reverses_id=p.id) ORDER BY p.id DESC""",
            (event_day, event_day)).fetchall()
        matches = {row["id"]: row["status"] for row in db().execute("SELECT id,status FROM matches")}
        return render_template("history.html", rows=rows, event_day=event_day, entity=entity,
                               redemptions=redemptions, payments=payments, matches=matches)

    @app.post("/payments/<int:item>/correct")
    def payment_correct(item):
        def save():
            amount = r.number(request.form.get("amount"), "payment")
            r.correct_payment(db(), item, amount, request.form.get("method"))
            return url_for("history")
        return act(save, lambda: redirect(url_for("history")), "Original payment reversed and replacement recorded.")

    @app.get("/admin")
    @admin_only
    def admin():
        return render_template("admin.html", games=db().execute("SELECT * FROM games WHERE archived=0 ORDER BY type,visible DESC,name").fetchall(),
                               icons=GAME_ICONS,
                               prizes=db().execute("SELECT * FROM prizes ORDER BY id").fetchall(),
                               batches=db().execute("SELECT batch,count(*) AS count FROM cards GROUP BY batch ORDER BY min(rowid) DESC").fetchall())

    @app.post("/admin/<action>")
    @admin_only
    def admin_change(action):
        form = request.form
        section = {"game": "catalog", "game-status": "catalog", "game-price": "catalog",
                   "prize": "prizes", "prize-cost": "prizes", "settings": "event", "adjust": "tools"}.get(action)
        destination = url_for("admin", _anchor=section)

        def save():
            if action == "settings":
                event_day = form.get("day")
                if event_day not in ("tuesday", "friday"):
                    raise Rule("Choose Tuesday or Friday.")
                bonus = r.number(form.get("bonus"), "return bonus")
                usb = form.get("usb", "").strip()
                if usb and not Path(usb).is_absolute():
                    raise Rule("Enter the full path to the USB backup folder.")
                db().execute("UPDATE settings SET current_event_day=?,return_bonus_tokens=?,usb_folder=? WHERE id=1",
                             (event_day, bonus, usb or None))
                audit(db(), "Settings changed", f"{event_day.title()} · return bonus {bonus} · USB folder {usb or 'unset'}", "admin")
            elif action == "cards":
                batch, _ = generate(db(), r.number(form.get("count"), "card count", 1, 1000))
                return url_for("batch_pdf", batch=batch)
            elif action == "adjust":
                player_id = r.card(db(), form.get("code", ""), "active")["player_id"]
                r.adjustment(db(), player_id, r.number(form.get("delta"), "token change", -1_000_000_000),
                             form.get("reason", ""), "override" in form)
            elif action in ("game-status", "game-price"):
                game = r.find(db(), "games", form.get("id", type=int))
                if game["archived"]:
                    raise Rule("This item has been removed from the catalog.")
                if action == "game-status":
                    operation = form.get("operation")
                    if operation not in ("suspend", "resume", "delete"):
                        raise Rule("Choose an availability action.")
                    db().execute("UPDATE games SET visible=?,archived=? WHERE id=?",
                                 (int(operation == "resume"), int(operation == "delete"), game["id"]))
                    label = {"suspend": "suspended", "resume": "resumed", "delete": "removed"}[operation]
                    audit(db(), f"Catalog item {label}", game["name"], "game", game["id"])
                else:
                    fee = r.number(form.get("fee"), "fee")
                    reward = r.number(form.get("reward"), "reward") if game["type"] == "match" else 0
                    low, high = game["min_players"], game["max_players"]
                    if game["type"] == "match" and ("min" in form or "max" in form):
                        low, high = r.player_limits(form, game["allow_pvp"])
                    db().execute("""UPDATE games SET fee_pkr=?,reward_tokens=?,min_players=?,max_players=?,
                                  placeholder=0 WHERE id=?""", (fee, reward, low, high, game["id"]))
                    audit(db(), "Game settings changed",
                          f"{game['name']} · PKR {game['fee_pkr']} → {fee} · reward {game['reward_tokens']} → {reward}"
                          f" · players {game['min_players']}–{game['max_players']} → {low}–{high}", "game", game["id"])
                if game["type"] == "rental":
                    return url_for("admin", _anchor="rental-catalog")
            elif action == "prize-cost":
                prize = r.find(db(), "prizes", form.get("id", type=int))
                cost = r.number(form.get("cost"), "token cost", 1)
                db().execute("UPDATE prizes SET cost_tokens=?,placeholder=0 WHERE id=?", (cost, prize["id"]))
                audit(db(), "Prize cost changed", f"{prize['name']} · {prize['cost_tokens']} → {cost} tokens",
                      "prize", prize["id"])
            elif action in ("game", "prize"):
                item_id = form.get("id", type=int)
                name = r.name_value(form.get("name", ""))
                visible = int("visible" in form)
                if action == "game":
                    kind = form.get("type")
                    if kind not in ("match", "rental"):
                        raise Rule("Choose match or rental.")
                    previous_game = r.find(db(), "games", item_id) if item_id else None
                    if previous_game and (previous_game["type"] != kind or previous_game["archived"]):
                        raise Rule("The type of an existing item is fixed, and removed items cannot be edited.")
                    icon = form.get("icon", previous_game["icon"] if previous_game else "gamepad")
                    if icon not in GAME_ICONS:
                        raise Rule("Choose a game icon.")
                    pvp = int(kind == "match" and "pvp" in form)
                    house = int(kind == "match" and "house" in form)
                    if kind == "match" and not (pvp or house):
                        raise Rule("Choose at least one match mode.")
                    low, high = r.player_limits(form, pvp) if kind == "match" else (1, 1)
                    fields = dict(name=name, type=kind, fee_pkr=r.number(form.get("fee"), "fee"),
                                  reward_tokens=r.number(form.get("reward"), "reward") if kind == "match" else 0,
                                  min_players=low, max_players=high, allow_pvp=pvp, allow_house=house, visible=visible, icon=icon)
                    table = "games"
                else:
                    available = form.get("available")
                    if available not in ("any", "tuesday", "friday"):
                        raise Rule("Choose the prize's available day.")
                    fields = dict(name=name, cost_tokens=r.number(form.get("cost"), "token cost", 1),
                                  stock=r.number(form.get("stock"), "stock"), available_day=available, visible=visible)
                    table = "prizes"
                values = list(fields.values())
                if item_id:
                    previous = r.find(db(), table, item_id)
                    assignments = ",".join(f"{field}=?" for field in fields)
                    db().execute(f"UPDATE {table} SET {assignments},placeholder=0 WHERE id=?", (*values, item_id))
                    details = "; ".join(f"{field} {previous[field]} → {value}" for field, value in fields.items()
                                        if previous[field] != value)
                else:
                    marks = ",".join("?" for _ in fields)
                    item_id = db().execute(f"INSERT INTO {table}({','.join(fields)}) VALUES({marks})", values).lastrowid
                    details = "Added"
                audit(db(), f"{action.title()} saved", f"{name} · {details or 'confirmed'}", action, item_id)
                if action == "game" and kind == "rental":
                    return url_for("admin", _anchor="rental-catalog")
            else:
                abort(404)
            return destination

        return act(save, lambda: redirect(destination), "Admin changes saved.")

    @app.get("/admin/cards/<batch>.pdf")
    @admin_only
    def batch_pdf(batch):
        codes = [row[0] for row in db().execute("SELECT code FROM cards WHERE batch=? ORDER BY rowid", (batch,))]
        if not codes:
            abort(404)
        return Response(pdf_bytes(codes), mimetype="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="cards-{batch}.pdf"'})

    @app.post("/admin/backup")
    @admin_only
    def backup_now():
        _, errors = run_backup(path, "Manual backup")
        flash("; ".join(errors) if errors else "Backup saved.", "error" if errors else "success")
        return redirect(url_for("admin"), code=303)

    @app.get("/reports")
    def reports():
        summaries = []
        for label, event_day in (("Tuesday", "tuesday"), ("Friday", "friday"), ("Total", "")):
            args = (event_day, event_day)
            money = db().execute("""SELECT
                coalesce(sum(CASE WHEN amount_pkr>0 AND method='cash' THEN amount_pkr ELSE 0 END),0) cash,
                coalesce(sum(CASE WHEN amount_pkr>0 AND method='transfer' THEN amount_pkr ELSE 0 END),0) transfers,
                coalesce(sum(CASE WHEN amount_pkr<0 THEN -amount_pkr ELSE 0 END),0) refunds,
                coalesce(sum(amount_pkr),0) net FROM payments WHERE (?='' OR event_day=?)""", args).fetchone()
            tokens = db().execute("""SELECT
                coalesce(sum(CASE WHEN coalesce(orig.kind,t.kind) NOT IN ('redeem') THEN t.delta ELSE 0 END),0) issued,
                coalesce(sum(CASE WHEN coalesce(orig.kind,t.kind)='redeem' THEN -t.delta ELSE 0 END),0) redeemed,
                coalesce(sum(t.delta),0) change
                FROM token_ledger t LEFT JOIN token_ledger orig ON orig.id=t.reverses_id
                WHERE (?='' OR t.event_day=?)""", args).fetchone()
            games = db().execute("""SELECT g.name,count(*) total,sum(m.status='open') open,
                       sum(m.status='completed') completed,sum(m.status='cancelled') cancelled
                       FROM matches m JOIN games g ON g.id=m.game_id WHERE (?='' OR m.event_day=?)
                       GROUP BY g.id ORDER BY g.name""", args).fetchall()
            outstanding = db().execute("""SELECT coalesce(sum(delta),0) FROM token_ledger
                WHERE (?!='tuesday' OR event_day='tuesday')""", (event_day,)).fetchone()[0]
            summaries.append((label, money, tokens, outstanding, games))
        return render_template("reports.html", summaries=summaries, prizes=db().execute("SELECT * FROM prizes ORDER BY id").fetchall())

    @app.get("/admin/export/<table>.csv")
    @admin_only
    def export(table):
        if table not in ("players", "payments", "token_ledger", "matches", "redemptions"):
            abort(404)
        result = db().execute(f"SELECT * FROM {table} ORDER BY id")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow([column[0] for column in result.description])
        for row in result:
            writer.writerow(["'" + item if isinstance(item, str) and item.lstrip().startswith(("=", "+", "-", "@")) else item
                             for item in row])
        return Response(stream.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})

    @app.route("/rentals", methods=["GET", "POST"])
    def rentals():
        destination = url_for("rentals")

        form = request.form

        def save():
            if form.get("game") == "custom":
                item_name = r.name_value(form.get("item_name", ""))
                amount = r.number(form.get("amount"), "rental payment")
                # One-off receipts share one internal catalog reference.
                reference = db().execute("SELECT id FROM games WHERE icon='receipt' AND archived=1").fetchone()
                game_id = reference["id"] if reference else db().execute("""
                    INSERT INTO games(name,type,fee_pkr,reward_tokens,min_players,max_players,allow_pvp,allow_house,
                                      visible,icon,archived)
                    VALUES('One-off rental','rental',0,0,1,1,0,0,0,'receipt',1)
                """).lastrowid
            else:
                game = r.find(db(), "games", form.get("game", type=int))
                if game["type"] != "rental" or not game["visible"] or game["archived"]:
                    raise Rule("Choose an available rental.")
                game_id, item_name = game["id"], game["name"]
                amount = r.number(form.get("amount") or game["fee_pkr"], "rental payment")
            code = form.get("code", "").strip()
            player = r.card(db(), code, "active")["player_id"] if code else None
            rental = db().execute("INSERT INTO rentals(game_id,item_name,player_id,event_day) VALUES(?,?,?,?)",
                                  (game_id, item_name, player, r.day(db()))).lastrowid
            r.payment(db(), amount, form.get("method"), player, rental=rental)
            audit(db(), "Rental recorded", f"{item_name} · PKR {amount}", "rental", rental)
            return destination

        def page():
            games = db().execute("SELECT * FROM games WHERE type='rental' AND visible=1 AND archived=0 ORDER BY name").fetchall()
            recorded = db().execute("""SELECT r.*, p.name FROM rentals r LEFT JOIN players p ON r.player_id=p.id
                                      ORDER BY r.id DESC""").fetchall()
            player_id = request.args.get("player", type=int)
            active = db().execute("SELECT code FROM cards WHERE player_id=? AND status='active'", (player_id,)).fetchone()
            code = form.get("code", active["code"] if active else "")
            return render_template("rentals.html", games=games, recorded=recorded, form=form, code=code,
                                   payments={row["id"]: r.live_payments(db(), "rental_id", row["id"]) for row in recorded})

        return act(save, page, "Rental recorded.") if request.method == "POST" else page()

    @app.post("/rentals/<int:item>/refund")
    def rental_refund(item):
        destination = url_for("rentals")

        def save():
            rental = r.find(db(), "rentals", item)
            payments = r.live_payments(db(), "rental_id", item)
            if not payments:
                raise Rule("This rental has already been refunded.")
            for payment in payments:
                r.refund(db(), payment)
            audit(db(), "Rental refunded", rental["item_name"], "rental", item)
            return destination

        return act(save, lambda: redirect(destination), "Rental refunded.")

    return app


def main():
    import getpass

    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=("serve", "restore", "reset-pin"), default="serve")
    parser.add_argument("source", nargs="?")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    if args.command == "restore" and (not args.source or not DATABASE.is_file()):
        parser.error("Supply a backup path and make sure the event database exists.")
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with event_lock(DATABASE):
        if args.command == "restore":
            print("Restored. The previous database was backed up at", restore(DATABASE, args.source))
            return
        setup()
        if args.command == "reset-pin":
            entered = getpass.getpass("New Admin PIN: ")
            if entered != getpass.getpass("Repeat new Admin PIN: "):
                raise SystemExit("The PINs did not match.")
            try:
                hasher = pin_hash(entered)
            except Rule as exc:
                raise SystemExit(str(exc)) from None
            with contextmanager_db() as db, transaction(db):
                db.execute("UPDATE settings SET admin_pin_hash=?,session_key=? WHERE id=1", (hasher, secrets.token_hex(32)))
                audit(db, "Admin PIN reset", "Local command line", "admin")
            print("Admin PIN updated.")
            return

        def periodic():
            while not stop.wait(600):
                backup()

        def backup():
            try:
                _, failures = run_backup(DATABASE)
                for failure in failures:
                    print(failure, flush=True)
            except Exception as exc:
                print(f"Backup failed: {exc}", flush=True)

        stop = threading.Event()
        app = create_app()
        backup()
        worker = threading.Thread(target=periodic, daemon=True)
        worker.start()
        try:
            app.run(host="127.0.0.1", port=args.port, use_reloader=False)
        finally:
            stop.set()
            worker.join()


if __name__ == "__main__":
    main()
