"""Daily backup: consistent snapshot -> gzip -> optional Fernet encryption -> rotation.
SQLite: uses the online backup API (safe while the app runs). PostgreSQL: pg_dump.
Schedule: cron (Linux)  `15 2 * * * cd /app && python scripts/backup.py`  or Windows Task Scheduler.
Generate a key once:  python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
Keep the key OFF the weighbridge PC - without it the backups cannot be restored."""
import gzip
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import settings  # noqa: E402


def main() -> str:
    out_dir = os.path.join(settings.data_dir, "backups")
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    raw = os.path.join(out_dir, f"qms-{stamp}.db")
    url = settings.database_url
    if url.startswith("sqlite"):
        src = sqlite3.connect(url.replace("sqlite:///", ""))
        dst = sqlite3.connect(raw)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
    else:
        raw = raw.replace(".db", ".sql")
        subprocess.run(["pg_dump", "--no-owner", "-f", raw, url.replace("+psycopg", "")], check=True)
    final = raw + ".gz"
    with open(raw, "rb") as f, gzip.open(final, "wb") as g:
        shutil.copyfileobj(f, g)
    os.remove(raw)
    if settings.backup_key:
        from cryptography.fernet import Fernet
        data = open(final, "rb").read()
        open(final + ".enc", "wb").write(Fernet(settings.backup_key.encode()).encrypt(data))
        os.remove(final)
        final += ".enc"
    cutoff = time.time() - settings.backup_keep_days * 86400
    for fn in os.listdir(out_dir):
        p = os.path.join(out_dir, fn)
        if fn.startswith("qms-") and os.path.getmtime(p) < cutoff:
            os.remove(p)
    print("Backup written:", final)
    return final


if __name__ == "__main__":
    main()
