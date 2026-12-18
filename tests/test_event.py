import re
import tempfile
import unittest
from pathlib import Path

from app import create_app
from backups import restore, run_backup
from rules import balance
from store import DATABASE, contextmanager_db, generate, transaction


class EventTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ogol-tests-")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "event.db"
        self.assertNotEqual(self.path.resolve(), DATABASE)
        self.app = create_app(self.path)
        self.app.testing = True
        self.client = self.app.test_client()
        with contextmanager_db(self.path) as db, transaction(db):
            _, self.cards = generate(db, 12)
        self.assertEqual(self.client.get("/").location, "/pin")
        self.post("/pin", "/pin", {"pin": "1234", "confirm": "1234"})
        self.a = self.register(0, "Amina")
        self.b = self.register(1, "Bilal")

    def query(self, sql, args=()):
        with contextmanager_db(self.path) as db:
            return db.execute(sql, args).fetchall()

    def scalar(self, sql, args=()):
        return self.query(sql, args)[0][0]

    def get_balance(self, player=None):
        with contextmanager_db(self.path) as db:
            return balance(db, player or self.a)

    def payload(self, page, values, action=None):
        response = self.client.get(page)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        if action:
            html = html.split(f'action="{action}"', 1)[1].split("</form>", 1)[0]
        data = dict(values)
        data["csrf"] = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        match = re.search(r'name="nonce" value="([^"]+)"', html)
        if match:
            data["nonce"] = match.group(1)
        return data

    def post(self, page, url, data, action=None):
        return self.client.post(url, data=self.payload(page, data, action))

    def register(self, card, name):
        response = self.post("/register", "/register", {"code": self.cards[card].lower()[5:], "name": name})
        self.assertEqual(response.status_code, 303)
        return int(response.location.rsplit("/", 1)[1])

    def start(self, mode="pvp", indexes=(0, 1), game=1, data=None):
        values = {"game": game, "mode": mode, "player_code": [self.cards[index] for index in indexes],
                  "amount": [""] * len(indexes), "method": ["cash", "transfer"][:len(indexes)]}
        values.update(data or {})
        response = self.post("/matches/new", "/matches/new", values)
        self.assertEqual(response.status_code, 303, response.get_data(as_text=True))
        return response.location

    def finish(self, match, winner=None, outcome="winners"):
        url = match + "/finish"
        response = self.post(match, url, {"outcome": outcome, "winner": winner or []}, url)
        self.assertEqual(response.status_code, 303)

    def fund(self):
        self.finish(self.start(), self.a)
        self.finish(self.start("house", (0,)), self.a)
        self.assertEqual(self.get_balance(), 6)

    def redeem(self):
        page = f"/shop?player={self.a}"
        response = self.post(page, "/shop", {"player": self.a, "prize": 1})
        self.assertEqual(response.status_code, 303)
        return self.scalar("SELECT max(id) FROM redemptions")

    def test_money_tokens_shop_undo_and_reports(self):
        self.fund()
        item = self.redeem()
        self.assertEqual(self.get_balance(), 1)
        self.assertEqual(self.scalar("SELECT stock FROM prizes WHERE id=1"), 29)
        url = f"/redemptions/{item}/undo"
        data = self.payload("/history", {"returned": "on"}, url)
        stale = self.payload("/history", {"returned": "on"}, url)
        self.assertEqual(self.client.post(url, data=data).status_code, 303)
        self.assertEqual(self.client.post(url, data=data).status_code, 303)
        fresh_nonce = self.client.post(url, data=stale, follow_redirects=True)
        self.assertIn(b"already undone", fresh_nonce.data)
        self.assertEqual(self.get_balance(), 6)
        self.assertEqual(self.scalar("SELECT stock FROM prizes WHERE id=1"), 30)
        self.assertEqual(tuple(self.query("SELECT sum(amount_pkr),count(*) FROM payments")[0]), (300, 3))
        self.assertIn(b"<td>300</td>", self.client.get("/reports").data)
        self.assertEqual(self.get_balance(self.b), 0)

    def test_duplicate_submit_and_restart(self):
        payload = self.payload("/matches/new", {"game": 1, "mode": "pvp", "player_code": self.cards[:2],
                                                "amount": ["100", "90"], "method": ["cash", "transfer"]})
        first = self.client.post("/matches/new", data=payload)
        self.assertEqual(first.status_code, 303)
        self.assertEqual(self.client.post("/matches/new", data=payload).location, first.location)
        self.assertEqual(self.scalar("SELECT count(*) FROM payments"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM matches"), 1)
        restarted = create_app(self.path)
        with restarted.test_client() as browser:
            self.assertIn(b"Amina", browser.get("/").data)
            self.assertIn(first.location.encode(), browser.get("/").data)
            self.assertIn(b"Amina", browser.get(f"/players/{self.a}").data)
        route = first.location + "/finish"
        finish = self.payload(first.location, {"outcome": "winners", "winner": [self.a, self.b]}, route)
        self.client.post(route, data=finish)
        self.client.post(route, data=finish)
        self.assertEqual(self.scalar("SELECT count(*) FROM token_ledger"), 2)
        self.assertEqual(self.get_balance(), 3)
        self.assertEqual(self.get_balance(self.b), 3)

    def test_card_replacement_and_duplicate_registration(self):
        registration = self.client.get("/register").data
        self.assertNotIn(b'name="digits"', registration)
        self.assertNotIn(b'name="override"', registration)
        self.assertEqual(self.scalar("SELECT phone_last4 FROM players WHERE id=?", (self.a,)), "")
        self.fund()
        page = f"/players/{self.a}"
        url = page + "/replace"
        self.assertEqual(self.post(page, url, {"code": self.cards[2]}, url).status_code, 303)
        self.assertIn(b"That card was disabled", self.client.get(f"/players?code={self.cards[0]}").data)
        self.assertEqual(self.client.get(f"/players?code={self.cards[2].lower()}").location, page)
        self.assertEqual(self.get_balance(), 6)
        result = self.post("/register", "/register", {"code": self.cards[3], "name": "amina"})
        self.assertIn(b"already has this name", result.data)
        self.assertIn(b"This is a different player", result.data)
        result = self.post("/register", "/register", {"code": self.cards[3], "name": "amina", "override": "on"})
        self.assertEqual(result.status_code, 303)

    def test_return_bonus_once_and_cancelled_player_ineligible(self):
        self.start("house", (0,))
        cancelled = self.start("house", (1,))
        self.post(cancelled, cancelled + "/void", {}, cancelled + "/void")
        self.post("/admin", "/admin/settings", {"day": "friday", "bonus": 2})
        page = f"/players/{self.a}"
        self.assertIn(b"Check in for Friday", self.client.get(f"/players?code={self.cards[0]}", follow_redirects=True).data)
        url = page + "/bonus"
        payload = self.payload(page, {}, url)
        self.client.post(url, data=payload)
        self.client.post(url, data=payload)
        self.post(page, url, {})
        self.assertEqual(self.get_balance(), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM token_ledger WHERE kind='bonus'"), 1)
        self.assertNotIn(b"Check in for Friday", self.client.get(f"/players/{self.b}").data)

    def test_snapshot_prices_house_draw_and_money_corrections(self):
        opened = self.start()
        self.post("/admin", "/admin/game", {"id": 1, "name": "Repriced game", "type": "match", "fee": 240,
                  "reward": 12, "min": 1, "max": 6, "house": "on", "pvp": "on", "visible": "on"}, "/admin/game")
        self.assertEqual(tuple(self.query("SELECT fee_snapshot,reward_snapshot FROM matches")[0]), (100, 3))
        self.finish(opened, self.a)
        self.assertEqual(self.get_balance(), 3)
        house = self.start("house", (0,))
        self.finish(house, outcome="house")
        draw = self.start("house", (1,))
        self.finish(draw, outcome="draw")
        self.assertEqual(self.get_balance(), 3)
        url = "/payments/1/correct"
        self.post("/history", url, {"amount": 120, "method": "transfer"}, url)
        self.assertEqual(tuple(self.query("SELECT amount_pkr, reverses_id FROM payments WHERE reverses_id=1")[0]), (-100, 1))
        self.assertEqual(self.scalar("SELECT sum(amount_pkr) FROM payments"), 700)
        self.post(opened, opened + "/void", {"refund": [self.a]}, opened + "/void")
        self.assertEqual(self.get_balance(), 0)
        self.assertEqual(self.scalar("SELECT sum(amount_pkr) FROM payments"), 580)

    def test_negative_correction_atomic_and_override(self):
        first = self.start()
        self.finish(first, self.a)
        self.finish(self.start("house", (0,)), self.a)
        self.redeem()
        url = first + "/correct"
        self.post(first, url, {"outcome": "winners", "winner": self.b}, url)
        self.assertEqual(self.get_balance(), 1)
        self.assertEqual(self.get_balance(self.b), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM token_ledger WHERE kind='reversal'"), 0)
        self.post(first, url, {"outcome": "winners", "winner": self.b, "override_reason": "Approved by lead"}, url)
        self.assertEqual(self.get_balance(), -2)
        self.assertEqual(self.get_balance(self.b), 3)
        self.assertEqual(self.scalar("SELECT count(*) FROM audit_log WHERE action='Negative balance override'"), 1)

    def test_backup_restore_and_safety_snapshot(self):
        opened = self.start()
        copies, errors = run_backup(self.path)
        self.assertEqual(errors, [])
        self.assertEqual(len(copies), 1)
        self.finish(opened, self.a)
        self.assertEqual(self.get_balance(), 3)
        old_copy = restore(self.path, copies[0])
        self.assertEqual(self.get_balance(), 0)
        self.assertEqual(self.scalar("SELECT status FROM matches"), "open")
        with contextmanager_db(old_copy) as old:
            self.assertEqual(old.execute("SELECT status FROM matches").fetchone()[0], "completed")
            self.assertEqual(old.execute("SELECT sum(delta) FROM token_ledger").fetchone()[0], 3)

    def test_catalog_migration_preserves_existing_data(self):
        opened = self.start()
        with contextmanager_db(self.path) as db:
            db.execute("ALTER TABLE games DROP COLUMN icon")
            db.execute("ALTER TABLE games DROP COLUMN archived")
        upgraded = create_app(self.path)
        self.assertEqual(self.scalar("SELECT count(*) FROM cards"), 12)
        self.assertEqual(self.scalar("SELECT count(*) FROM players"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM payments"), 2)
        self.assertEqual(self.scalar("SELECT icon FROM games WHERE id=1"), "cards")
        self.assertIn(opened.encode(), upgraded.test_client().get("/").data)

    def test_rental_upgrade_keeps_operator_suspension(self):
        self.post("/admin", "/admin/game-status", {"id": 9, "operation": "suspend"}, "/admin/game-status")
        with contextmanager_db(self.path) as db:
            db.execute("PRAGMA user_version=0")
            db.execute("UPDATE games SET visible=0,icon='dice' WHERE id=8")
        upgraded = create_app(self.path)
        page = upgraded.test_client().get("/rentals").data
        self.assertIn(b"Ludo", page)
        self.assertNotIn(b"Classic Cards", page)
        self.assertEqual(self.scalar("SELECT icon FROM games WHERE id=8"), "ludo")
        self.post("/admin", "/admin/game-status", {"id": 8, "operation": "suspend"}, "/admin/game-status")
        self.assertNotIn(b"Ludo", create_app(self.path).test_client().get("/rentals").data)

    def test_catalog_actions_preserve_open_matches(self):
        opened = self.start()
        self.post("/admin", "/admin/game-price", {"id": 1, "fee": 400, "reward": 12, "min": 4, "max": 4}, "/admin/game-price")
        self.assertEqual(tuple(self.query("SELECT fee_pkr,reward_tokens,min_players,max_players FROM games WHERE id=1")[0]),
                         (400, 12, 4, 4))
        response = self.post("/matches/new", "/matches/new", {
            "game": 1, "mode": "pvp", "player_code": self.cards[:2], "amount": ["", ""], "method": ["cash", "cash"]
        })
        self.assertIn(b"This mode needs 4 to 4 players.", response.data)
        self.assertEqual(self.scalar("SELECT count(*) FROM matches"), 1)
        response = self.post("/admin", "/admin/game-price",
                             {"id": 1, "fee": 450, "reward": 13, "min": 5, "max": 3}, "/admin/game-price")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.scalar("SELECT fee_pkr FROM games WHERE id=1"), 400)
        self.assertEqual(tuple(self.query("SELECT fee_snapshot,reward_snapshot FROM matches")[0]), (100, 3))
        for action, visible in (("suspend", 0), ("resume", 1), ("delete", 0)):
            self.post("/admin", "/admin/game-status", {"id": 1, "operation": action}, "/admin/game-status")
            self.assertEqual(self.scalar("SELECT visible FROM games WHERE id=1"), visible)
        self.assertEqual(self.scalar("SELECT archived FROM games WHERE id=1"), 1)
        self.assertNotIn(b"Draft Wars: Build a Team", self.client.get("/matches/new").data)
        self.finish(opened, self.a)
        self.assertEqual(self.get_balance(), 3)
        self.post("/admin", "/admin/prize-cost", {"id": 1, "cost": 2}, "/admin/prize-cost")
        self.assertEqual(self.scalar("SELECT cost_tokens FROM prizes WHERE id=1"), 2)

    def test_operator_can_record_one_off_rental_while_admin_is_locked(self):
        self.post("/admin", "/lock", {}, "/lock")
        page = f"/rentals?player={self.a}"
        self.assertIn(self.cards[0].encode(), self.client.get(page).data)
        payload = self.payload(page, {"game": "custom", "item_name": "Table hire", "amount": "120",
                                      "method": "transfer", "code": self.cards[0]})
        self.client.post("/rentals", data=payload)
        self.client.post("/rentals", data=payload)
        self.assertEqual(tuple(self.query("SELECT item_name,player_id FROM rentals")[0]), ("Table hire", self.a))
        self.assertEqual(self.scalar("SELECT sum(amount_pkr) FROM payments"), 120)
        self.assertEqual(self.get_balance(), 0)

    def test_optional_second_backup_and_missing_mount(self):
        folder = self.path.parent / "usb"
        folder.mkdir()
        self.post("/admin", "/admin/settings", {"day": "tuesday", "bonus": 2, "usb": str(folder)})
        copies, errors = run_backup(self.path)
        self.assertEqual(errors, [])
        self.assertEqual({copy.parent for copy in copies}, {folder, self.path.parent / "backups"})
        folder.rename(self.path.parent / "unmounted")
        copies, errors = run_backup(self.path)
        self.assertEqual(len(copies), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn(b"USB backup", self.client.get("/admin").data)

    def test_shop_limits_rental_refund_and_admin_lock(self):
        self.fund()
        page = f"/shop?player={self.a}"
        for prize in (2, 4):
            self.assertEqual(self.post(page, "/shop", {"player": self.a, "prize": prize}).status_code, 200)
        stale = self.payload(page, {"player": self.a, "prize": 1})
        with contextmanager_db(self.path) as db:
            db.execute("UPDATE prizes SET stock=0 WHERE id=1")
        self.assertIn(b"out of stock", self.client.post("/shop", data=stale).data)
        self.assertEqual(self.get_balance(), 6)
        self.assertEqual(self.scalar("SELECT count(*) FROM redemptions"), 0)
        rentals = self.client.get("/rentals").data
        self.assertIn(b"Ludo", rentals)
        self.assertIn(b"Classic Cards", rentals)
        self.post("/rentals", "/rentals", {"game": 8, "amount": "70", "method": "transfer"})
        self.post("/rentals", "/rentals/1/refund", {}, "/rentals/1/refund")
        self.assertEqual(self.scalar("SELECT sum(amount_pkr) FROM payments WHERE rental_id=1"), 0)
        self.assertEqual(self.get_balance(), 6)
        self.post("/admin", "/lock", {}, "/lock")
        self.assertEqual(self.client.get("/admin/export/players.csv").location, "/pin")


if __name__ == "__main__":
    unittest.main()
