import os
import sys
from pathlib import Path

# Daftarkan root direktori project ke Python PATH
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

# Buat folder sementara di /tmp untuk lingkungan Vercel
if os.getenv("VERCEL"):
    os.makedirs("/tmp/data", exist_ok=True)
    os.makedirs("/tmp/uploads", exist_ok=True)

from app import create_app
from tangguh import db

# Otomatis inisialisasi / migrasi skema tabel saat cold-start serverless
try:
    db.init_db()
except Exception as _err:
    print(f"[Vercel Init DB]: {_err}")

app = create_app()

# WSGI Application Handler untuk Vercel Serverless Function
if __name__ == "__main__":
    app.run()
