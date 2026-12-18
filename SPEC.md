# One Game, One Life: Token App Specification

This file is the source of truth. The app must be usable on Tuesday 8 December 2026 and again on Friday 11 December 2026.

## 1. Context
A student games event at NBS ground, NUST. Players pay to play. Winners earn tokens and redeem them for prizes at an event shop. One non-developer-facing operator uses one laptop for everything. Players never use the app directly. Payments at the previous event were poorly tracked, so money records matter as much as tokens.

## 2. Constraints
- Runs on one laptop at `127.0.0.1`, fully offline. No cloud, no CDN, no external fonts, no accounts.
- Python 3, Flask, SQLite (`sqlite3`), server-rendered pages, minimal plain JavaScript. No frontend build step.
- Pin dependencies. All must be installed during setup, while internet is available.
- Find out the laptop's OS and provide a one-step launcher for it (`start.bat` or `start.sh`).
- Data lives in `data/event.db`. Starting, updating or re-seeding must never erase it.
- Operator must never need to edit code or the database during the event.

## 3. Data model
Use integers for PKR and tokens. Enable foreign keys. Wrap each money or token action in one database transaction.

- **players**: id, name, phone_last4, created_at, active
- **cards**: code (unique), player_id (nullable), status: unused | active | disabled. At most one active card per player.
- **games**: id, name, type: match | rental, fee_pkr, reward_tokens, min_players, max_players, allow_pvp, allow_house, visible
- **matches**: id, game_id, mode: pvp | house, status: open | completed | cancelled, outcome: winners | house | draw, fee_snapshot, reward_snapshot, event_day, timestamps
- **match_players**: match_id, player_id, is_winner (unique pair)
- **payments** (append-only): id, match_id or rental reference, player_id (nullable for rentals), amount_pkr (negative for refund), method: cash | transfer, event_day, created_at, reverses_id
- **token_ledger** (append-only): id, player_id, delta, kind: win | redeem | bonus | adjust | reversal, reference, reason, event_day, created_at, reverses_id (unique)
- **prizes**: id, name, cost_tokens, stock, available_day: any | tuesday | friday, visible
- **redemptions**: id, player_id, prize_id, cost_snapshot, status: done | reversed, created_at
- **settings**: current_event_day, return_bonus_tokens, admin_pin_hash
- **audit_log**: action, details, created_at

A player's balance is the sum of their ledger rows. Never store an editable balance. Never delete history.

## 4. Cards and registration
- Codes look like `OGOL-7K3F`: random, unique, without confusable characters (0/O, 1/I/L). The fixed prefix is exempt. Typed input is case-insensitive and the prefix is optional.
- Generate a batch (default 150) and a printable A4 PDF or print page: QR, readable code, event name. QR contains only the code.
- Register: scan or type an unused code, enter name and exactly 4 phone digits.
- Reject claimed or disabled codes and show why. Warn on matching name and digits, with explicit override.
- Search by name, digits or code. Player page shows balance and full history.
- Replace lost card: link an unused code to the same player and disable the old one.
- Operator can generate extra codes at any time.

## 5. Matches
1. Choose a visible game and mode.
2. Add players by scan, code or search. Enforce limits and no duplicates. In house mode the house is not a player and does not count toward limits.
3. Record each paying player's amount and method. Default amount is the game fee. Every player pays their own fee.
4. Start. The match joins the Open list. Many can be open at once.
5. Result: one or more winning players, House wins (house mode only), or Draw. Show a confirmation.
6. Each winning player gets the reward snapshot. The house never gets tokens. Draw gives none.

- Cancel an open match: record refunds, award nothing.
- Correct a completed result: add reversing ledger rows and new awards atomically.
- Void a completed match: reverse awards and record any refunds.
- Rematch button: same game and players, with payment confirmed again.
- Double clicks and page refreshes must never duplicate payments or awards.

## 6. Rentals
Rental items record item name, amount, method and optional player. No tokens. Allow refunds. Ludo and classic cards are unconfirmed, so seed them hidden.

## 7. Shop
- Scan card, show name, last 4 digits and balance.
- Show visible prizes for the current day. Show other-day prizes as locked teasers.
- Confirm, then deduct tokens and stock atomically.
- Block insufficient balance or zero stock.
- Undo restores tokens and stock once only.

## 8. Two days and return bonus
- Operator selects the current event day in Admin. Show it on every screen. Do not infer it from the clock.
- Tuesday balances carry to Friday.
- A player who took part in a non-cancelled match on Tuesday gets the return bonus once, on their first Friday check-in (button on player page, also prompted when their card is scanned).

## 9. Corrections
- History page lists every action with filters and an Undo or Correct button where valid.
- If a reversal would make a balance negative, block it and explain. Offer to reverse the related redemption first (only if the prize is returned) or let the operator choose a logged override.
- Manual token adjustment requires a reason.
- Edit player details. Correct a wrong payment amount or method through reversal plus new entry.

## 10. Admin (PIN protected)
Add, edit, hide and restore games and prizes; set fees, rewards, limits, stock, return bonus and event day; adjust tokens; generate cards; backup and export. Force a PIN to be set on first run. Document how to reset it from the command line.

## 11. Reports and backup
- Per day and total: cash, transfers, refunds, net; matches per game; tokens issued, redeemed and outstanding; prize stock.
- CSV export of players, payments, ledger, matches and redemptions.
- Safe SQLite backup (backup API) on startup, every 10 minutes and on demand, timestamped.
- Optional second backup folder (USB). Show last backup time and any failure.
- Documented restore procedure, tested, which backs up the current database first.

## 12. Screens and design
Screens: Home (day, open matches, quick scan), Register, Player, New Match, Shop, Rentals, History, Reports, Admin.

- Dark, energetic, anime-inspired look with original shapes and styling only. No copyrighted characters or logos.
- Large buttons, high contrast (used outdoors), laptop screen first, keyboard friendly.
- Clear success and error messages. Confirm destructive actions.
- Scan by webcam using a locally bundled library, with typed entry always available. Keyboard-style USB scanners should work in the same input.

## 13. Placeholder seed data (mark PLACEHOLDER in the UI)
Seed only into an empty database. Return bonus: 2 tokens.

| Game | Fee PKR | Reward | Players | Modes |
|---|---|---|---|---|
| Draft Wars: Build a Team | 100 | 3 | 1-6 | pvp, house |
| Draft Wars: Build a Character | 100 | 3 | 1-6 | pvp, house |
| Anime Trivia | 100 | 3 | 1-8 | pvp, house |
| Buzzwire | 50 | 2 | 1-4 | pvp, house |
| Liar's Dice | 100 | 3 | 1-6 | pvp, house |
| Eleven Peaks | 100 | 3 | 1-4 | pvp, house |
| Sequence | 100 | 3 | 1-12 | pvp, house |

PvP always needs at least 2 players, whatever the minimum says.
Prizes: Small (5 tokens, stock 30), Medium (15, 15), Large (40, 5), Friday Special (60, 2, friday).
Rentals: Ludo and Classic Cards, 100 PKR, hidden.

## 14. Priority
1. Database, cards and print sheet
2. Registration and player search
3. Matches and payments
4. Shop
5. Corrections and backups
6. Admin and reports
7. Webcam scanning
8. Visual polish and rentals

## 15. Acceptance checks
- Register, play PvP, play vs house, redeem, undo: balances, stock and money totals are right.
- Repeated submission changes nothing.
- Restart keeps players and open matches.
- Replaced card keeps balance; old code is rejected.
- Return bonus cannot be granted twice.
- Price changes do not alter existing matches.
- Backup restores correctly.
- Everything works with Wi-Fi off.
