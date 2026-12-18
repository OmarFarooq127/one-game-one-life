# Decisions

- Ubuntu 26.04 and Python 3.14 were detected. Setup uses a project virtual environment. The launcher binds to IPv4 loopback.
- Day defaults to Tuesday on a new database and can be changed only in Admin. Payments, financial corrections and token entries use the operator-selected day at posting time. Matches retain the day and prices at start.
- Cards have five A4 pages of 30 cards each in the first batch. The existing database and PDF are guarded against repeat initialization.
- Cash and transfer totals are gross receipts. Refunds include negative correction rows. Net is the signed sum. Token reports include reversals in their original category and show cumulative balances by event day.
- Open match cancellation refunds all active payments. Completed match voids let the operator choose whose payments to refund. A negative-balance override requires a logged reason.
- Admin changes clear a seed item's PLACEHOLDER flag. The Admin PIN uses 4–12 digits, and the active browser session has a Lock Admin button.
- Backup filenames use UTC, while the last backup status displays the laptop's local time. A USB folder must already exist so a missing mount gives an error.
- Git reported that the folder is not a repository. The provided .git directory is an empty, read-only mount, so stage commits were unavailable.
- The initial sandboxed package install could not resolve the package host. The approved download installed every pinned package into .venv.
- Interface design follows the explicit brief because the operator requested unattended progress.
- Chrome's physical camera and USB hardware depend on the operator's laptop. jsQR 1.4.0 and its license are included locally. No browser asset loads from the internet.
- The browser acceptance walkthrough ran inside a network namespace with only loopback. It verified the local-only workflow without changing the laptop's actual Wi-Fi setting. Camera decoding used a generated video feed, and all 150 QR codes were independently decoded from the rendered PDF.
- Windows uses its own .venv-windows folder and an OS-managed file lock. The offline Windows setup targets 64-bit x86 Windows with Python 3.14. The Windows wheels and official 64-bit Python installer are in windows/.
- Verified the bundled Python installer SHA-256 against the official Python 3.14.4 release page (https://www.python.org/downloads/release/python-3144/).
- Deleting a catalog item archives it so open matches, past rentals and references in financial history remain usable. Suspension is reversible from Admin. The startup migration adds catalog icon and archive columns in place.
- Rentals can use an available catalog item or an operator-entered one-off name and amount. Hidden seed rentals stay suspended, and one-off receipts keep the typed name as a snapshot.
- Registration now collects only name and card code. Same-name registrations show a confirmation only when needed. The legacy database field is retained for compatibility, and new records leave it blank.
