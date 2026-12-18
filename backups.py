import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from store import audit, contextmanager_db, settings, transaction


def snapshot(db, folder, prefix="event"):
    folder = Path(folder).resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = folder / f"{prefix}-{stamp}.db"
    with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with contextmanager_db(temporary) as target:
            db.backup(target)
            if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed.")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def run_backup(path, action="Automatic backup"):
    folder = path.parent / "backups"
    created, errors = [], []
    with contextmanager_db(path) as db:
        usb = settings(db)["usb_folder"]
        try:
            folder.mkdir(exist_ok=True)
            created.append(snapshot(db, folder))
        except (OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"Local backup: {exc}")
        if usb:
            try:
                created.append(snapshot(db, usb))
            except (OSError, ValueError, sqlite3.Error) as exc:
                errors.append(f"USB backup: {exc}")
        with transaction(db):
            if created:
                db.execute("UPDATE settings SET last_backup=? WHERE id=1",
                           (datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),))
            db.execute("UPDATE settings SET backup_error=? WHERE id=1", ("; ".join(errors) or None,))
            audit(db, action, f"{len(created)} copies" + (" · " + "; ".join(errors) if errors else ""), "admin")
    return created, errors


def restore(path, source):
    path, source = Path(path).resolve(), Path(source).resolve()
    if not source.is_file() or not path.is_file() or source.samefile(path):
        raise ValueError("Choose an existing backup file distinct from the existing event database.")
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    with contextmanager_db(source) as saved, contextmanager_db(path) as current:
        if saved.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or saved.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Backup failed integrity validation.")
        source_tables = {row[0] for row in saved.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        current_tables = {row[0] for row in current.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not current_tables <= source_tables or not settings(saved):
            raise ValueError("The file is missing event data or uses an incompatible schema.")
        safety = snapshot(current, folder, "before-restore")
        saved.backup(current)
    return safety
