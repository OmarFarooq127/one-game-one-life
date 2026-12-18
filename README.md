# One Game, One Life

The event app runs on one laptop at [127.0.0.1:5000](http://127.0.0.1:5000). Tuesday 8 December and Friday 11 December share the same database.

## Start

On this Ubuntu laptop, open a terminal in this folder and run:

```sh
./start.sh
```

Open [127.0.0.1:5000](http://127.0.0.1:5000) in Chrome. Keep the terminal open. Set a 4–12 digit Admin PIN at first launch. Stop the app with **Ctrl+C** in the terminal. Dependencies are already installed here. Running the app requires no internet connection.

On a Windows PC with a 64-bit Intel or AMD processor, copy the project to a writable folder and double-click **start.bat**. If Python 3.14 is missing, run **windows\python-3.14.4-amd64.exe**, choose **Install Now**, and then double-click **start.bat** again. The first launch creates a Windows virtual environment and installs the bundled dependencies offline. Open the same local address in Chrome or Edge. If Windows asks about firewall access, the app only needs localhost.

The 150 initial cards are in `data/event.db`. Print `output/cards.pdf` on A4 at actual size. Cut along the borders and give each player one card. Use **Admin → Generate cards** for extra cards or **Admin → Generate cards** batch links to reprint a batch.

## Event-day operation

1. **Admin** — select the event day and verify fees, rewards, prize stock, and the return bonus. Seed values are marked **PLACEHOLDER**. Ludo and Classic Cards are available as preset rental tiles. Use **Games & rentals** to add items, change prices, rewards, and player limits, or suspend, resume, or delete a catalog item. Deleting a catalog item preserves its existing matches and transactions. Set prize token costs directly in **Prizes**.
2. **Register** — enter or scan an unused code. Enter the player's name. If the same name is already registered, confirm that this is a different person.
3. **New match** — select a game card and mode. You can also start from a player’s page to fill their first roster slot automatically. Find players by name or card code. Review each player's amount and method. A blank amount uses the game fee. Confirm only once the payments have been collected.
4. **Open matches** — select a match and record the result. Select every winning player in a player-win result. House wins and draws award nothing. Rematches use the same roster with a fresh payment confirmation.
5. **Rentals** — pick an item card such as Ludo or Classic Cards to use its preset price. Choose **Other item** for a one-off rental. The player card is optional. Record payment here and use the rental history below to refund.
6. **Shop** — scan the card, choose **Give prize** on a prize tile, and confirm before handing it over. The app deducts the token cost and one item from stock.
7. **Friday** — change the day in Admin. Open a player's record from a scan and use **Check in for Friday** where offered. Tuesday balances carry over.
8. **Reports** — compare cash, transfers, refunds, and net with the till. Export the CSVs and take a manual backup at the end of the day.

For camera scanning, allow camera access when Chrome prompts and hold the QR in view. The camera reads into the same inputs used for typed codes. USB scanners in keyboard mode can type a code into a focused card input. A trailing Enter looks up a card in scan forms and advances input in match rows.

## Recover from mistakes

- **Lost card** — open the player, choose **Replace lost card**, and enter a new unused code. The old code stops working immediately. The balance and history stay with the player.
- **Wrong name** — open the player and use **Edit player name**.
- **Wrong outcome** — open the match from History and choose **Correct result**. Cancelling an open match records refunds to every player. Voiding a completed match reverses awards and records the selected refunds. Handle the actual refunds outside the app using the original payment methods.
- **Wrong amount or method** — use **History → Correct a payment**. Enter the replacement values. The original and its reversal remain in the record.
- **Returned prize** — in History, confirm **Prize returned** and choose **Undo prize claim**. This restores stock and tokens once.
- **Negative balance warning** — undo the relevant prize claim if its prize was returned. If the event lead approves going below zero, enter an override reason on the match. The reason remains in the audit log.
- **Discretionary token change** — use **Admin → Adjust tokens** and enter the signed change and reason.

## Back up and restore

The app takes a timestamped SQLite backup on startup and every ten minutes. Backups are in `data/backups/`. **Admin → Back up now** takes an extra copy and shows the last backup time and any failure. For a second copy, mount the USB drive first, then enter the absolute path to an existing folder on that drive in **Admin → Event settings**.

To restore a backup intentionally, stop the app first and run:

```sh
./start.sh restore /absolute/path/to/event-YYYYMMDDTHHMMSS.db
./start.sh
```

The restore checks the backup and saves the current database as a `before-restore-*.db` snapshot first. A restore rolls the event records back to the backup's point in time. Verify the day, latest players, open matches, and reports before resuming operations. The backup's PIN and settings also apply after restore.

On Windows, run `.\start.bat restore "E:\Event Backups\event-YYYYMMDDTHHMMSS.db"` in a terminal opened in the project folder. Use the actual backup path.

## Switch laptops during the event

1. If you can, copy the project to the spare and finish setup before the battery runs low. At handoff, use **Admin → Back up now** if there is time, then stop the app with **Ctrl+C**. Confirm the terminal has returned to the prompt before copying the live database.
2. Copy the project folder over USB, including `data/event.db`, `data/backups/`, `output/cards.pdf`, `static/`, and `windows/`. You can skip `.venv/`, `.venv-windows/`, and `__pycache__/`. If the spare is already set up, stop its app and copy the latest `data/event.db` into its project folder. If the first laptop shut down and the live file is unavailable, use the latest USB backup in place of `data/event.db`. Check records since that backup before resuming.
3. Start the app on the spare. On Windows, use **start.bat** and follow the offline setup instructions above if needed. On Ubuntu, use `./start.sh` after running `./setup.sh` once with internet access. Keep using the existing Admin PIN.
4. Verify the selected event day, a known player's balance, and the latest open match or payment. Update the backup folder in Admin if the USB drive letter or mount path changed. Record all further activity on the spare laptop.

## Reset the Admin PIN

Stop the app and run `./start.sh reset-pin` on Ubuntu or `.\start.bat reset-pin` on Windows. Enter the new PIN twice when prompted, then start the app normally. This invalidates prior browser sessions and keeps the event records.

## Automated checks

Run `.venv/bin/python -m unittest discover -s tests -v`. Every test uses a new temporary database.

The browser walkthrough ran with only a loopback network interface and exercised registration, PvP and house matches, redemption and undo, duplicate submission, card replacement, Friday check-in, price snapshots, manual backup and CSV export. Startup backup, process restart, restore and PIN reset were verified through the launcher. Before opening the stall, print and scan a sample card with the actual webcam or USB scanner, and confirm permissions, final prices and prize stock.
