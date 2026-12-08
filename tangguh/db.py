"""Database SQLite (gratis, tanpa instalasi; satu file data/tangguh.sqlite3)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DATABASE_URL = os.getenv("DATABASE_URL")

from flask import g, has_request_context
from werkzeug.security import check_password_hash, generate_password_hash

from . import config, cloud_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  nama TEXT, nik TEXT, no_kk TEXT,
  provinsi TEXT DEFAULT 'Sumatera Barat',
  kabupaten TEXT DEFAULT 'Kabupaten Solok',
  kecamatan TEXT,
  desa TEXT,
  dusun TEXT,
  rt_rw TEXT,
  nagari TEXT, jorong TEXT,                 -- kolom kompatibilitas lama
  koordinat TEXT, deskripsi TEXT, foto TEXT,
  kerusakan_ai TEXT, ai_confidence REAL,
  kerusakan_final TEXT, penanganan TEXT,
  rules_status TEXT, issues_json TEXT DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'menunggu',   -- draft | menunggu | terverifikasi | ditolak | perlu_revisi | duplikat
  catatan_admin TEXT,
  catatan_petugas TEXT,
  petugas_nama TEXT,
  status_pemeriksaan TEXT DEFAULT 'menunggu_pemeriksaan',  -- menunggu_pemeriksaan | sedang_diperiksa | diteruskan
  waktu_pemeriksaan_petugas TEXT,
  admin_nama TEXT,
  waktu_verifikasi_admin TEXT,
  duplikat_dari TEXT,
  is_archived INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL,                       -- admin | petugas
  nama_lengkap TEXT,
  created_at TEXT NOT NULL
);
"""


class PgRowAdapter:
    """Wrapper untuk baris PostgreSQL agar mendukung akses kunci nama (row['col']) maupun indeks angka (row[0])."""
    def __init__(self, d: dict, keys: list):
        self._d = d
        self._keys = keys

    def __getitem__(self, item):
        if isinstance(item, int):
            return self._d[self._keys[item]]
        return self._d[item]

    def get(self, key, default=None):
        return self._d.get(key, default)

    def keys(self):
        return self._d.keys()

    def values(self):
        return self._d.values()

    def items(self):
        return self._d.items()

    def __contains__(self, key):
        return key in self._d

    def __iter__(self):
        return iter(self._d)

    def __repr__(self):
        return repr(self._d)


class PgCursorAdapter:
    def __init__(self, raw_cur):
        self._cur = raw_cur
        self.lastrowid = None

    def execute(self, sql, params=None):
        p_sql = sql.replace("?", "%s")
        p_sql = p_sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
        
        # Tangkap lastrowid untuk INSERT pada aid_records atau users
        if p_sql.strip().upper().startswith("INSERT INTO") and "RETURNING" not in p_sql.upper():
            p_sql = p_sql.rstrip(";") + " RETURNING id;"
            if params is not None:
                self._cur.execute(p_sql, params)
            else:
                self._cur.execute(p_sql)
            row = self._cur.fetchone()
            if row:
                self.lastrowid = row[0] if isinstance(row, (list, tuple)) else row.get("id")
            return self

        if params is not None:
            self._cur.execute(p_sql, params)
        else:
            self._cur.execute(p_sql)
        return self

    def fetchone(self):
        r = self._cur.fetchone()
        if r is None:
            return None
        if isinstance(r, dict):
            return PgRowAdapter(r, list(r.keys()))
        return r

    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows:
            return []
        if isinstance(rows[0], dict):
            keys = list(rows[0].keys())
            return [PgRowAdapter(r, keys) for r in rows]
        return rows


class PgConnectionAdapter:
    def __init__(self, raw_con):
        self._con = raw_con

    def cursor(self):
        return PgCursorAdapter(self._con.cursor())

    def execute(self, sql, params=None):
        if "PRAGMA table_info" in sql:
            table_name = sql.split("(")[1].split(")")[0].strip()
            cur = self._con.cursor()
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
                (table_name,)
            )
            cols = cur.fetchall()
            class FakeColResult:
                def __init__(self, rows):
                    self._rows = [(0, c["column_name"]) for c in rows]
                def fetchall(self):
                    return self._rows
            return FakeColResult(cols)

        cur = PgCursorAdapter(self._con.cursor())
        cur.execute(sql, params)
        return cur

    def executescript(self, script):
        for stmt in script.split(";"):
            stmt = stmt.strip()
            if stmt:
                self.execute(stmt)

    def commit(self):
        self._con.commit()

    def close(self):
        self._con.close()


@contextmanager
def connect():
    """Koneksi database dual-mode.
    Demo Vercel: SQLite in-memory per sesi.
    Cloud/Postgres: cloud_db.connect() atau DATABASE_URL.
    Default lokal: SQLite (config.DB_PATH, tanpa instalasi, gratis)."""
    if config.DEMO_MODE and has_request_context() and getattr(g, 'demo_db', None) is not None:
        try:
            yield g.demo_db
            g.demo_db.commit()
        except Exception:
            g.demo_db.rollback()
            raise
        return
    if config.CLOUD_DB:
        with cloud_db.connect() as con:
            yield con
        return
    if DATABASE_URL and (DATABASE_URL.startswith("postgresql://") or DATABASE_URL.startswith("postgres://")):
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
            url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
            raw_con = psycopg2.connect(url, cursor_factory=RealDictCursor)
            adapter = PgConnectionAdapter(raw_con)
            try:
                yield adapter
                adapter.commit()
            finally:
                adapter.close()
            return
        except Exception as _err:
            print(f"[Database Error]: Gagal menghubungkan ke DATABASE_URL ({_err}), beralih ke SQLite lokal.")

    # Mode default SQLite
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    if config.CLOUD_DB:
        cloud_db.initialize(SCHEMA)
        seed_users()
        return
    with connect() as con:
        con.executescript(SCHEMA)

        # Migrasi kolom tambahan pada tabel reports jika database sudah ada sebelumnya
        cols = [c[1] for c in con.execute("PRAGMA table_info(reports)").fetchall()]
        extra_cols = [
            ("ai_model", "TEXT"),
            ("ai_note", "TEXT"),
            ("catatan_petugas", "TEXT"),
            ("petugas_nama", "TEXT"),
            ("status_pemeriksaan", "TEXT DEFAULT 'menunggu_pemeriksaan'"),
            ("waktu_pemeriksaan_petugas", "TEXT"),
            ("admin_nama", "TEXT"),
            ("waktu_verifikasi_admin", "TEXT"),
            ("provinsi", "TEXT DEFAULT 'Sumatera Barat'"),
            ("kabupaten", "TEXT DEFAULT 'Kabupaten Solok'"),
            ("desa", "TEXT"),
            ("dusun", "TEXT"),
            ("rt_rw", "TEXT"),
            ("duplikat_dari", "TEXT"),
            ("is_archived", "INTEGER DEFAULT 0"),
            ("kebutuhan_mendesak", "TEXT"),
            ("kelompok_rentan", "TEXT"),
            ("deskripsi_kebutuhan", "TEXT"),
            ("status_bantuan", "TEXT DEFAULT 'belum'"),
            ("kebutuhan_belum_terpenuhi", "TEXT"),
            ("skor_urgensi", "INTEGER DEFAULT 0"),
            ("faktor_urgensi_json", "TEXT"),
            ("created_by_user_id", "INTEGER"),
            ("org_id", "INTEGER"),
            ("sumber_lembaga", "TEXT DEFAULT ''"),
            ("asal_peran", "TEXT DEFAULT ''"),
        ]
        for col_name, col_type in extra_cols:
            if col_name not in cols:
                con.execute(f"ALTER TABLE reports ADD COLUMN {col_name} {col_type}")

        # Migrasi kolom tambahan pada tabel users (untuk profil & status aktif organisasi)
        user_cols = [c[1] for c in con.execute("PRAGMA table_info(users)").fetchall()]
        for col_name, col_type in [
            ("is_active", "INTEGER DEFAULT 1"),
            ("org_type", "TEXT DEFAULT ''"),
            ("org_contact", "TEXT DEFAULT ''"),
        ]:
            if col_name not in user_cols:
                con.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")

        # Tabel riwayat & verifikasi bantuan
        con.execute("""
        CREATE TABLE IF NOT EXISTS aid_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id TEXT NOT NULL,
            jenis_bantuan TEXT NOT NULL,
            jumlah TEXT,
            sumber TEXT,
            tanggal_diterima TEXT,
            keterangan TEXT,
            status_verifikasi TEXT DEFAULT 'menunggu_verifikasi',
            diverifikasi_oleh TEXT,
            waktu_verifikasi TEXT,
            created_at TEXT,
            FOREIGN KEY(report_id) REFERENCES reports(id)
        )
        """)

        aid_cols = [c[1] for c in con.execute("PRAGMA table_info(aid_records)").fetchall()]
        for col_name, col_type in [
            ("org_id", "INTEGER"),
            ("nama_lembaga", "TEXT DEFAULT ''"),
            ("asal_peran", "TEXT DEFAULT ''"),
            ("plan_id", "INTEGER"),
        ]:
            if col_name not in aid_cols:
                con.execute(f"ALTER TABLE aid_records ADD COLUMN {col_name} {col_type}")

        # Tabel rencana / komitmen bantuan organisasi
        con.execute("""
        CREATE TABLE IF NOT EXISTS aid_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            wilayah_level TEXT NOT NULL DEFAULT 'nagari',
            wilayah_nama TEXT NOT NULL,
            kecamatan TEXT DEFAULT '',
            jenis TEXT NOT NULL,
            perkiraan_jumlah TEXT DEFAULT '',
            satuan TEXT DEFAULT '',
            tanggal_rencana TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'direncanakan',
            catatan TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(org_id) REFERENCES users(id)
        )
        """)

        # Tabel multi-foto laporan
        con.execute("""
        CREATE TABLE IF NOT EXISTS report_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            urutan INTEGER NOT NULL DEFAULT 1,
            ai_label TEXT,
            ai_confidence REAL,
            file_hash TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(report_id) REFERENCES reports(id)
        )
        """)

        # Migrasi non-destruktif: salin foto lama dari reports.foto ke report_photos
        existing_photo_reports = {
            r["report_id"]
            for r in con.execute("SELECT DISTINCT report_id FROM report_photos").fetchall()
        }
        legacy_rows = con.execute(
            "SELECT id, foto, kerusakan_ai, ai_confidence, created_at FROM reports "
            "WHERE foto IS NOT NULL AND TRIM(foto) != ''"
        ).fetchall()
        for lr in legacy_rows:
            rid = lr["id"]
            if rid in existing_photo_reports:
                continue
            fname = (lr["foto"] or "").strip()
            if not fname:
                continue
            fhash = ""
            try:
                fpath = config.UPLOAD_DIR / fname
                if fpath.is_file():
                    fhash = hashlib.sha256(fpath.read_bytes()).hexdigest()
            except Exception:
                pass
            con.execute(
                """INSERT INTO report_photos
                   (report_id, filename, urutan, ai_label, ai_confidence, file_hash, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    rid,
                    fname,
                    1,
                    lr["kerusakan_ai"],
                    lr["ai_confidence"],
                    fhash,
                    lr["created_at"] or datetime.now().isoformat(timespec="seconds"),
                ),
            )

    seed_users()


def seed_users():
    """Seed accounts; cloud requires explicitly configured passwords."""
    if config.CLOUD_DB:
        with connect() as con:
            for role in ("admin", "petugas"):
                password = os.getenv(role.upper() + "_PASSWORD")
                if password and len(password) >= 12:
                    con.execute("INSERT INTO users (username,password_hash,role,nama_lengkap,created_at) VALUES (?,?,?,?,?) ON CONFLICT (username) DO NOTHING", (role,generate_password_hash(password),role,role.capitalize(),datetime.now().isoformat(timespec="seconds")))
        return
    with connect() as con:
        if not con.execute("SELECT 1 FROM users WHERE username='admin'").fetchone():
            con.execute(
                "INSERT INTO users (username, password_hash, role, nama_lengkap, created_at) VALUES (?, ?, ?, ?, ?)",
                ("admin", generate_password_hash("admin123"), "admin", "Administrator Utama",
                 datetime.now().isoformat(timespec="seconds")),
            )
        if not con.execute("SELECT 1 FROM users WHERE username='petugas'").fetchone():
            con.execute(
                "INSERT INTO users (username, password_hash, role, nama_lengkap, created_at) VALUES (?, ?, ?, ?, ?)",
                ("petugas", generate_password_hash("petugas123"), "petugas", "Petugas Lapangan Demo",
                 datetime.now().isoformat(timespec="seconds")),
            )


def authenticate_user(username: str, password: str) -> dict | None:
    """Verifikasi username & password hash. Akun nonaktif tidak boleh login."""
    with connect() as con:
        r = con.execute("SELECT * FROM users WHERE username=?", (username.strip(),)).fetchone()
        if r and check_password_hash(r["password_hash"], password):
            u = dict(r)
            if u.get("is_active") is not None and int(u["is_active"]) == 0:
                return None
            u.pop("password_hash", None)
            return u
    return None


def get_user_by_id(user_id: int) -> dict | None:
    with connect() as con:
        r = con.execute(
            "SELECT id, username, role, nama_lengkap, org_type, org_contact, is_active, created_at "
            "FROM users WHERE id=?",
            (int(user_id),),
        ).fetchone()
        return dict(r) if r else None


def list_organizations() -> list[dict]:
    """Daftar seluruh akun organisasi (untuk admin)."""
    with connect() as con:
        rows = con.execute(
            "SELECT id, username, role, nama_lengkap, org_type, org_contact, is_active, created_at "
            "FROM users WHERE role='organisasi' ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def create_organization_user(
    username: str,
    password: str,
    nama_lembaga: str,
    org_type: str = "lembaga_ngo",
    org_contact: str = "",
) -> int | None:
    """Membuat akun organisasi baru (hanya dipanggil oleh admin)."""
    uname = username.strip().lower()
    if not uname or not password or not nama_lembaga.strip():
        return None
    with connect() as con:
        existing = con.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone()
        if existing:
            return None
        cur = con.cursor()
        cur.execute(
            """INSERT INTO users
               (username, password_hash, role, nama_lengkap, org_type, org_contact, is_active, created_at)
               VALUES (?, ?, 'organisasi', ?, ?, ?, 1, ?)""",
            (
                uname,
                generate_password_hash(password),
                nama_lembaga.strip(),
                (org_type or "lembaga_ngo").strip(),
                (org_contact or "").strip(),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return cur.lastrowid


def set_user_active(user_id: int, is_active: bool) -> bool:
    """Mengaktifkan atau menonaktifkan akun (termasuk organisasi)."""
    with connect() as con:
        con.execute("UPDATE users SET is_active=? WHERE id=?", (1 if is_active else 0, int(user_id)))
        return True


def reset_user_password(user_id: int, new_password: str) -> bool:
    """Reset kata sandi akun berdasarkan ID (hanya admin)."""
    with connect() as con:
        con.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (generate_password_hash(new_password), int(user_id)),
        )
        return True


def get_user_by_username(username: str) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT id, username, role, nama_lengkap, created_at FROM users WHERE username=?",
                        (username.strip(),)).fetchone()
        return dict(r) if r else None


def verify_user_password(username: str, password: str) -> bool:
    with connect() as con:
        r = con.execute("SELECT password_hash FROM users WHERE username=?", (username.strip(),)).fetchone()
        return bool(r and check_password_hash(r["password_hash"], password))


def change_user_password(username: str, new_password: str) -> bool:
    """Ganti password akun dengan hash baru."""
    with connect() as con:
        con.execute("UPDATE users SET password_hash=? WHERE username=?",
                    (generate_password_hash(new_password), username.strip()))
        return True


def _next_id(con) -> str:
    if config.CLOUD_DB:
        return "TG-" + uuid.uuid4().hex[:16]
    n = con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] + 1
    while con.execute("SELECT 1 FROM reports WHERE id=?", (f"TG-{n:03d}",)).fetchone():
        n += 1
    return f"TG-{n:03d}"


def get_effective_status(r: dict) -> str:
    """Status konsisten satu pintu untuk seluruh tampilan sistem.
    Prioritas: Keputusan Admin > Status Pemeriksaan Petugas > Menunggu Pemeriksaan."""
    st = r.get("status")
    if st in ("terverifikasi", "ditolak", "perlu_revisi", "duplikat"):
        return st
    if st == "draft":
        return "draft"
    sp = r.get("status_pemeriksaan")
    if sp in ("sedang_diperiksa", "diteruskan"):
        return sp
    return "menunggu_pemeriksaan"


def insert_report(rec: dict, issues: list[dict], rules_status: str) -> str:
    with connect() as con:
        rid = rec.get("id") or _next_id(con)
        # Normalisasi alamat nasional dua arah
        provinsi = rec.get("provinsi") or ("Sumatera Barat" if rec.get("nagari") else "-")
        kabupaten = rec.get("kabupaten") or ("Kabupaten Solok" if rec.get("nagari") else "-")
        desa = rec.get("desa") or rec.get("nagari") or ""
        dusun = rec.get("dusun") or rec.get("jorong") or ""
        nagari = rec.get("nagari") or desa
        jorong = rec.get("jorong") or dusun
        rt_rw = rec.get("rt_rw") or ""
        duplikat_dari = rec.get("duplikat_dari") or ""
        is_archived = int(rec.get("is_archived") or 0)

        # Bantuan & Urgensi
        kebutuhan_mendesak = rec.get("kebutuhan_mendesak")
        if isinstance(kebutuhan_mendesak, (list, tuple)):
            kebutuhan_mendesak = json.dumps(kebutuhan_mendesak, ensure_ascii=False)
        kelompok_rentan = rec.get("kelompok_rentan")
        if isinstance(kelompok_rentan, (list, tuple)):
            kelompok_rentan = json.dumps(kelompok_rentan, ensure_ascii=False)
        kebutuhan_belum_terpenuhi = rec.get("kebutuhan_belum_terpenuhi")
        if isinstance(kebutuhan_belum_terpenuhi, (list, tuple)):
            kebutuhan_belum_terpenuhi = json.dumps(kebutuhan_belum_terpenuhi, ensure_ascii=False)
        faktor_urgensi_json = rec.get("faktor_urgensi_json")
        if isinstance(faktor_urgensi_json, (list, dict)):
            faktor_urgensi_json = json.dumps(faktor_urgensi_json, ensure_ascii=False)

        con.execute(
            """INSERT INTO reports (id, created_at, nama, nik, no_kk, provinsi, kabupaten, kecamatan,
               desa, dusun, rt_rw, nagari, jorong, koordinat, deskripsi, foto, kerusakan_ai, ai_confidence,
               kerusakan_final, penanganan, rules_status, issues_json, status, status_pemeriksaan,
               catatan_petugas, petugas_nama, duplikat_dari, is_archived,
               kebutuhan_mendesak, kelompok_rentan, deskripsi_kebutuhan, status_bantuan,
               kebutuhan_belum_terpenuhi, skor_urgensi, faktor_urgensi_json,
               created_by_user_id, org_id, sumber_lembaga, asal_peran)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rid, rec.get("created_at") or datetime.now().isoformat(timespec="seconds"),
             rec.get("nama"), rec.get("nik"), rec.get("no_kk"), provinsi, kabupaten, rec.get("kecamatan"),
             desa, dusun, rt_rw, nagari, jorong, rec.get("koordinat"), rec.get("deskripsi"), rec.get("foto"),
             rec.get("kerusakan_ai"), rec.get("ai_confidence"), rec.get("kerusakan_final"),
             rec.get("penanganan"), rules_status, json.dumps(issues, ensure_ascii=False),
             rec.get("status", "menunggu"),
             rec.get("status_pemeriksaan", "menunggu_pemeriksaan"),
             rec.get("catatan_petugas", ""),
             rec.get("petugas_nama", ""),
             duplikat_dari, is_archived,
             kebutuhan_mendesak or "[]",
             kelompok_rentan or "[]",
             rec.get("deskripsi_kebutuhan", ""),
             rec.get("status_bantuan", "belum"),
             kebutuhan_belum_terpenuhi or "[]",
             int(rec.get("skor_urgensi") or 0),
             faktor_urgensi_json or "[]",
             rec.get("created_by_user_id"),
             rec.get("org_id"),
             rec.get("sumber_lembaga", ""),
             rec.get("asal_peran", "")),
        )
        return rid


def _attach_photos(d: dict, photos: list[dict]) -> dict:
    if photos:
        d["photos"] = photos
        if not d.get("foto"):
            d["foto"] = photos[0]["filename"]
    elif d.get("foto"):
        d["photos"] = [{
            "id": None,
            "report_id": d["id"],
            "filename": d["foto"],
            "urutan": 1,
            "ai_label": d.get("kerusakan_ai"),
            "ai_confidence": d.get("ai_confidence"),
            "file_hash": "",
            "created_at": d.get("created_at"),
        }]
    else:
        d["photos"] = []
    return d


def get_report(rid: str):
    with connect() as con:
        r = con.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        photos = [
            dict(p)
            for p in con.execute(
                "SELECT * FROM report_photos WHERE report_id=? ORDER BY urutan ASC, id ASC",
                (rid,),
            ).fetchall()
        ]
    return _attach_photos(_row(r), photos)


def list_reports(
    status: str | None = None,
    limit: int | None = None,
    created_by_user_id: int | None = None,
    org_id: int | None = None,
) -> list[dict]:
    """Mengambil daftar laporan dengan filter status, arsip, atau pemilik (organisasi)."""
    with connect() as con:
        raw_rows = con.execute("SELECT * FROM reports ORDER BY created_at DESC, id DESC").fetchall()
        raw_photos = con.execute("SELECT * FROM report_photos ORDER BY urutan ASC, id ASC").fetchall()

    photos_by_rep: dict[str, list[dict]] = {}
    for p in raw_photos:
        pd = dict(p)
        photos_by_rep.setdefault(pd["report_id"], []).append(pd)

    all_reports = [_attach_photos(_row(r), photos_by_rep.get(r["id"], [])) for r in raw_rows]

    if created_by_user_id is not None or org_id is not None:
        all_reports = [
            r for r in all_reports
            if (created_by_user_id is not None and r.get("created_by_user_id") == created_by_user_id)
            or (org_id is not None and r.get("org_id") == org_id)
        ]

    if status == "draft":
        return [r for r in all_reports if r["status"] == "draft"]

    # Jangan sertakan draft dalam daftar biasa
    non_draft = [r for r in all_reports if r["status"] != "draft"]

    if status == "arsip":
        return [r for r in non_draft if r["status"] in ("ditolak", "duplikat") or r.get("is_archived") == 1]

    if status in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan"):
        return [r for r in non_draft if r["effective_status"] == status]

    if status == "menunggu":
        return [r for r in non_draft if r["effective_status"] in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan")]

    if status:
        return [r for r in non_draft if r["effective_status"] == status or r["status"] == status]

    if limit:
        return non_draft[:int(limit)]
    return non_draft


def petugas_review_report(rid: str, status_pemeriksaan: str, catatan: str, petugas_nama: str):
    """Pemeriksaan awal oleh petugas (memberikan catatan & meneruskan ke admin)."""
    with connect() as con:
        con.execute(
            """UPDATE reports SET status_pemeriksaan=?, catatan_petugas=?, petugas_nama=?,
               waktu_pemeriksaan_petugas=? WHERE id=?""",
            (status_pemeriksaan, catatan, petugas_nama, datetime.now().isoformat(timespec="seconds"), rid),
        )


def verify_report(rid: str, kerusakan_final: str, penanganan: str, status: str, catatan: str = "",
                  admin_nama: str = "", duplikat_dari: str = ""):
    """Verifikasi keputusan akhir oleh admin."""
    with connect() as con:
        if duplikat_dari:
            con.execute(
                """UPDATE reports SET kerusakan_final=?, penanganan=?, status=?, catatan_admin=?,
                   admin_nama=?, waktu_verifikasi_admin=?, duplikat_dari=? WHERE id=?""",
                (kerusakan_final, penanganan, status, catatan, admin_nama,
                 datetime.now().isoformat(timespec="seconds"), duplikat_dari, rid),
            )
        else:
            con.execute(
                """UPDATE reports SET kerusakan_final=?, penanganan=?, status=?, catatan_admin=?,
                   admin_nama=?, waktu_verifikasi_admin=? WHERE id=?""",
                (kerusakan_final, penanganan, status, catatan, admin_nama,
                 datetime.now().isoformat(timespec="seconds"), rid),
            )


def mark_duplicate(rid: str, main_rid: str, catatan: str, admin_nama: str):
    """Menetapkan laporan sebagai duplikat dan menghubungkannya dengan laporan utama."""
    with connect() as con:
        con.execute(
            """UPDATE reports SET status='duplikat', duplikat_dari=?, catatan_admin=?,
               admin_nama=?, waktu_verifikasi_admin=? WHERE id=?""",
            (main_rid, catatan, admin_nama, datetime.now().isoformat(timespec="seconds"), rid),
        )


def archive_report(rid: str, is_archived: bool = True):
    """Pengarsipan laporan (soft delete/archive)."""
    with connect() as con:
        con.execute("UPDATE reports SET is_archived=? WHERE id=?", (1 if is_archived else 0, rid))


def counts() -> dict:
    all_reports = list_reports()  # non-draft
    drafts = list_reports("draft")

    d = {
        "total": len(all_reports),
        "draft": len(drafts),
        "terverifikasi": 0,
        "perlu_revisi": 0,
        "ditolak": 0,
        "duplikat": 0,
        "arsip": 0,
        "menunggu_pemeriksaan": 0,
        "sedang_diperiksa": 0,
        "diteruskan": 0,
        "menunggu": 0,
    }

    for r in all_reports:
        eff = r["effective_status"]
        if eff == "terverifikasi":
            d["terverifikasi"] += 1
        elif eff == "perlu_revisi":
            d["perlu_revisi"] += 1
        elif eff == "ditolak":
            d["ditolak"] += 1
        elif eff == "duplikat":
            d["duplikat"] += 1
        elif eff == "menunggu_pemeriksaan":
            d["menunggu_pemeriksaan"] += 1
            d["menunggu"] += 1
        elif eff == "sedang_diperiksa":
            d["sedang_diperiksa"] += 1
            d["menunggu"] += 1
        elif eff == "diteruskan":
            d["diteruskan"] += 1
            d["menunggu"] += 1

        if r.get("is_archived") == 1 or eff in ("ditolak", "duplikat"):
            d["arsip"] += 1

    return d


def update_report(rid: str, rec: dict, issues: list[dict], rules_status: str, status: str):
    """Perbarui isi laporan (dipakai untuk menyimpan ulang draft atau mengirim draft)."""
    provinsi = rec.get("provinsi") or ("Sumatera Barat" if rec.get("nagari") else "-")
    kabupaten = rec.get("kabupaten") or ("Kabupaten Solok" if rec.get("nagari") else "-")
    desa = rec.get("desa") or rec.get("nagari") or ""
    dusun = rec.get("dusun") or rec.get("jorong") or ""
    nagari = rec.get("nagari") or desa
    jorong = rec.get("jorong") or dusun
    rt_rw = rec.get("rt_rw") or ""

    # Bantuan & Urgensi
    kebutuhan_mendesak = rec.get("kebutuhan_mendesak")
    if isinstance(kebutuhan_mendesak, (list, tuple)):
        kebutuhan_mendesak = json.dumps(kebutuhan_mendesak, ensure_ascii=False)
    kelompok_rentan = rec.get("kelompok_rentan")
    if isinstance(kelompok_rentan, (list, tuple)):
        kelompok_rentan = json.dumps(kelompok_rentan, ensure_ascii=False)
    kebutuhan_belum_terpenuhi = rec.get("kebutuhan_belum_terpenuhi")
    if isinstance(kebutuhan_belum_terpenuhi, (list, tuple)):
        kebutuhan_belum_terpenuhi = json.dumps(kebutuhan_belum_terpenuhi, ensure_ascii=False)
    faktor_urgensi_json = rec.get("faktor_urgensi_json")
    if isinstance(faktor_urgensi_json, (list, dict)):
        faktor_urgensi_json = json.dumps(faktor_urgensi_json, ensure_ascii=False)

    with connect() as con:
        con.execute(
            """UPDATE reports SET created_at=?, nama=?, nik=?, no_kk=?, provinsi=?, kabupaten=?,
               kecamatan=?, desa=?, dusun=?, rt_rw=?, nagari=?, jorong=?,
               koordinat=?, deskripsi=?, foto=?, kerusakan_ai=?, ai_confidence=?, rules_status=?,
               issues_json=?, status=?, kebutuhan_mendesak=?, kelompok_rentan=?, deskripsi_kebutuhan=?,
               status_bantuan=?, kebutuhan_belum_terpenuhi=?, skor_urgensi=?, faktor_urgensi_json=?
               WHERE id=?""",
            (datetime.now().isoformat(timespec="seconds"), rec.get("nama"), rec.get("nik"), rec.get("no_kk"),
             provinsi, kabupaten, rec.get("kecamatan"), desa, dusun, rt_rw, nagari, jorong,
             rec.get("koordinat"), rec.get("deskripsi"), rec.get("foto"), rec.get("kerusakan_ai"),
             rec.get("ai_confidence"), rules_status, json.dumps(issues, ensure_ascii=False), status,
             kebutuhan_mendesak or "[]", kelompok_rentan or "[]", rec.get("deskripsi_kebutuhan", ""),
             rec.get("status_bantuan", "belum"), kebutuhan_belum_terpenuhi or "[]",
             int(rec.get("skor_urgensi") or 0), faktor_urgensi_json or "[]", rid))


def update_issues(rid: str, issues: list[dict], rules_status: str, catatan: str | None = None):
    """Perbarui daftar temuan Rule-Based (mis. setelah admin menandai 'bukan duplikat')."""
    with connect() as con:
        if catatan is None:
            con.execute("UPDATE reports SET issues_json=?, rules_status=? WHERE id=?",
                        (json.dumps(issues, ensure_ascii=False), rules_status, rid))
        else:
            con.execute("UPDATE reports SET issues_json=?, rules_status=?, catatan_admin=? WHERE id=?",
                        (json.dumps(issues, ensure_ascii=False), rules_status, catatan, rid))


def _remove_unreferenced_files(con, filenames: set[str], upload_dir: Path | None = None):
    up_dir = upload_dir or config.UPLOAD_DIR
    for fname in filenames:
        if not fname:
            continue
        still_used_photos = con.execute(
            "SELECT 1 FROM report_photos WHERE filename=? LIMIT 1", (fname,)
        ).fetchone()
        still_used_reports = con.execute(
            "SELECT 1 FROM reports WHERE foto=? LIMIT 1", (fname,)
        ).fetchone()
        if not still_used_photos and not still_used_reports:
            try:
                (up_dir / Path(fname).name).unlink(missing_ok=True)
            except Exception:
                pass


def delete_draft(rid: str, upload_dir: Path | None = None) -> dict | None:
    """Hapus HANYA laporan berstatus draft beserta foto dan catatan bantuannya."""
    r = get_report(rid)
    if not r or r["status"] != "draft":
        return None
    with connect() as con:
        photo_rows = con.execute(
            "SELECT filename FROM report_photos WHERE report_id=?", (rid,)
        ).fetchall()
        filenames = {row["filename"] for row in photo_rows if row["filename"]}
        if r.get("foto"):
            filenames.add(r["foto"])
        con.execute("DELETE FROM report_photos WHERE report_id=?", (rid,))
        con.execute("DELETE FROM aid_records WHERE report_id=?", (rid,))
        con.execute("DELETE FROM reports WHERE id=? AND status='draft'", (rid,))
        _remove_unreferenced_files(con, filenames, upload_dir=upload_dir)
    return r


def delete_report_admin(rid: str, upload_dir: Path | None = None) -> bool:
    """Penghapusan oleh admin beserta seluruh foto dan catatan bantuan terkait."""
    r = get_report(rid)
    with connect() as con:
        photo_rows = con.execute(
            "SELECT filename FROM report_photos WHERE report_id=?", (rid,)
        ).fetchall()
        filenames = {row["filename"] for row in photo_rows if row["filename"]}
        if r and r.get("foto"):
            filenames.add(r["foto"])
        con.execute("DELETE FROM report_photos WHERE report_id=?", (rid,))
        con.execute("DELETE FROM aid_records WHERE report_id=?", (rid,))
        con.execute("DELETE FROM reports WHERE id=?", (rid,))
        _remove_unreferenced_files(con, filenames, upload_dir=upload_dir)
        return True


# -----------------------------------------------------------------------------
# Manajemen Multi-Foto Laporan (report_photos)
# -----------------------------------------------------------------------------

def list_report_photos(report_id: str) -> list[dict]:
    """Mengambil daftar foto untuk satu laporan, urut berdasarkan urutan."""
    with connect() as con:
        rows = con.execute(
            "SELECT * FROM report_photos WHERE report_id=? ORDER BY urutan ASC, id ASC",
            (report_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_report_photo(photo_id: int) -> dict | None:
    """Mengambil detail satu foto laporan."""
    with connect() as con:
        r = con.execute("SELECT * FROM report_photos WHERE id=?", (photo_id,)).fetchone()
        return dict(r) if r else None


def insert_report_photo(
    report_id: str,
    filename: str,
    urutan: int = 1,
    ai_label: str | None = None,
    ai_confidence: float | None = None,
    file_hash: str = "",
    created_at: str | None = None,
) -> int:
    """Menyimpan satu foto baru ke tabel report_photos."""
    with connect() as con:
        cur = con.cursor()
        cur.execute(
            """INSERT INTO report_photos
               (report_id, filename, urutan, ai_label, ai_confidence, file_hash, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                report_id,
                filename,
                int(urutan),
                ai_label,
                ai_confidence,
                file_hash or "",
                created_at or datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return cur.lastrowid


def update_report_photo_ai(photo_id: int, ai_label: str | None, ai_confidence: float | None):
    """Memperbarui hasil klasifikasi AI pada satu foto."""
    with connect() as con:
        con.execute(
            "UPDATE report_photos SET ai_label=?, ai_confidence=? WHERE id=?",
            (ai_label, ai_confidence, photo_id),
        )


def update_report_ai_result(
    report_id: str,
    ai_label: str | None,
    ai_confidence: float | None,
    ai_model: str | None = None,
    ai_note: str | None = None,
) -> bool:
    """Simpan rekomendasi AI ke laporan tanpa mengubah keputusan/verifikasi manusia."""
    with connect() as con:
        cur = con.execute(
            """UPDATE reports
               SET kerusakan_ai=?, ai_confidence=?, ai_model=?, ai_note=?
               WHERE id=?""",
            (ai_label, ai_confidence, ai_model, ai_note, report_id),
        )
        return cur.rowcount > 0


def sync_primary_photo(report_id: str):
    """Rapikan urutan foto (1..N) dan sinkronkan kolom reports.foto ke foto urutan 1."""
    with connect() as con:
        rows = con.execute(
            "SELECT id, filename, urutan FROM report_photos WHERE report_id=? ORDER BY urutan ASC, id ASC",
            (report_id,),
        ).fetchall()
        for idx, row in enumerate(rows, start=1):
            if row["urutan"] != idx:
                con.execute("UPDATE report_photos SET urutan=? WHERE id=?", (idx, row["id"]))
        primary = rows[0]["filename"] if rows else None
        con.execute("UPDATE reports SET foto=? WHERE id=?", (primary, report_id))


def delete_report_photo(photo_id: int, upload_dir: Path | None = None) -> dict | None:
    """Menghapus 1 foto dari draft/laporan, menghapus file fisiknya, lalu menyinkronkan foto utama."""
    with connect() as con:
        row = con.execute("SELECT * FROM report_photos WHERE id=?", (photo_id,)).fetchone()
        if not row:
            return None
        photo = dict(row)
        rid = photo["report_id"]
        con.execute("DELETE FROM report_photos WHERE id=?", (photo_id,))
        remaining = con.execute(
            "SELECT id, filename, urutan FROM report_photos WHERE report_id=? ORDER BY urutan ASC, id ASC",
            (rid,),
        ).fetchall()
        for idx, rem in enumerate(remaining, start=1):
            if rem["urutan"] != idx:
                con.execute("UPDATE report_photos SET urutan=? WHERE id=?", (idx, rem["id"]))
        primary = remaining[0]["filename"] if remaining else None
        con.execute("UPDATE reports SET foto=? WHERE id=?", (primary, rid))
        if photo.get("filename"):
            _remove_unreferenced_files(con, {photo["filename"]}, upload_dir=upload_dir)
        return photo


# -----------------------------------------------------------------------------
# Manajemen Catatan Bantuan (Aid Records)
# -----------------------------------------------------------------------------

def insert_aid_record(rec: dict) -> int:
    """Menambahkan catatan bantuan baru untuk suatu laporan."""
    with connect() as con:
        cur = con.cursor()
        cur.execute(
            """INSERT INTO aid_records (report_id, jenis_bantuan, jumlah, sumber,
               tanggal_diterima, keterangan, status_verifikasi, diverifikasi_oleh,
               waktu_verifikasi, created_at, org_id, nama_lembaga, asal_peran, plan_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rec.get("report_id"),
                rec.get("jenis_bantuan"),
                rec.get("jumlah", ""),
                rec.get("sumber", ""),
                rec.get("tanggal_diterima", ""),
                rec.get("keterangan", ""),
                rec.get("status_verifikasi", "menunggu_verifikasi"),
                rec.get("diverifikasi_oleh", ""),
                rec.get("waktu_verifikasi", ""),
                rec.get("created_at") or datetime.now().isoformat(timespec="seconds"),
                rec.get("org_id"),
                rec.get("nama_lembaga", ""),
                rec.get("asal_peran", ""),
                rec.get("plan_id"),
            ),
        )
        return cur.lastrowid


def list_aid_records(report_id: str | None = None, status_verifikasi: str | None = None) -> list[dict]:
    """Mengambil daftar catatan bantuan dengan filter opsional."""
    query = "SELECT * FROM aid_records WHERE 1=1"
    params = []
    if report_id:
        query += " AND report_id=?"
        params.append(report_id)
    if status_verifikasi:
        query += " AND status_verifikasi=?"
        params.append(status_verifikasi)
    query += " ORDER BY id DESC"

    with connect() as con:
        rows = con.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_aid_record(aid_id: int) -> dict | None:
    """Mengambil detail satu catatan bantuan."""
    with connect() as con:
        r = con.execute("SELECT * FROM aid_records WHERE id=?", (aid_id,)).fetchone()
        return dict(r) if r else None


def verify_aid_record(aid_id: int, status_verifikasi: str, diverifikasi_oleh: str = "") -> bool:
    """Admin memverifikasi catatan bantuan ('diterima' atau 'ditolak')."""
    if status_verifikasi not in ("menunggu_verifikasi", "diterima", "ditolak"):
        return False
    with connect() as con:
        con.execute(
            """UPDATE aid_records SET status_verifikasi=?, diverifikasi_oleh=?,
               waktu_verifikasi=? WHERE id=?""",
            (status_verifikasi, diverifikasi_oleh, datetime.now().isoformat(timespec="seconds"), aid_id),
        )
        return True


def delete_aid_record(aid_id: int) -> bool:
    """Menghapus catatan bantuan."""
    with connect() as con:
        con.execute("DELETE FROM aid_records WHERE id=?", (aid_id,))
        return True


def get_aid_summary() -> dict:
    """Menghitung ringkasan statistik bantuan & pemantauan untuk admin."""
    from . import bantuan_rules

    all_reports = list_reports()  # non-draft
    all_aids = list_aid_records()

    # Kumpulan bantuan per laporan
    aids_by_rep: dict[str, list[dict]] = {}
    for a in all_aids:
        aids_by_rep.setdefault(a["report_id"], []).append(a)

    total_laporan = len(all_reports)
    belum_menerima = 0
    menerima_sebagian = 0
    kebutuhan_mendesak_belum_terpenuhi = 0

    for r in all_reports:
        st_bantuan = (r.get("status_bantuan") or "belum").lower()
        if st_bantuan == "belum":
            belum_menerima += 1
        elif st_bantuan == "sebagian":
            menerima_sebagian += 1

        rep_aids = aids_by_rep.get(r["id"], [])
        if bantuan_rules.is_mendesak_belum_terpenuhi(r, rep_aids):
            kebutuhan_mendesak_belum_terpenuhi += 1

    # Deteksi pasangan tumpang tindih unik
    overlap_pairs = set()
    for i in range(len(all_aids)):
        for j in range(i + 1, len(all_aids)):
            a1 = all_aids[i]
            a2 = all_aids[j]
            r1 = next((r for r in all_reports if r["id"] == a1.get("report_id")), None)
            r2 = next((r for r in all_reports if r["id"] == a2.get("report_id")), None)
            if r1 and r2:
                ov = bantuan_rules.detect_aid_overlap(a1, r1, a2, r2)
                if ov:
                    pair_key = tuple(sorted([a1["id"], a2["id"]]))
                    overlap_pairs.add(pair_key)

    # PENTING: Hanya status 'diterima' yang dihitung sebagai bantuan terkonfirmasi!
    bantuan_terkonfirmasi = sum(1 for a in all_aids if a.get("status_verifikasi") == "diterima")
    bantuan_menunggu = sum(1 for a in all_aids if a.get("status_verifikasi") == "menunggu_verifikasi")
    bantuan_ditolak = sum(1 for a in all_aids if a.get("status_verifikasi") == "ditolak")

    return {
        "total_laporan": total_laporan,
        "lokasi_belum_menerima": belum_menerima,
        "lokasi_sebagian": menerima_sebagian,
        "lokasi_kebutuhan_mendesak_belum_terpenuhi": kebutuhan_mendesak_belum_terpenuhi,
        "potensi_tumpang_tindih_count": len(overlap_pairs),
        "total_bantuan_terkonfirmasi": bantuan_terkonfirmasi,
        "total_bantuan_menunggu": bantuan_menunggu,
        "total_bantuan_ditolak": bantuan_ditolak,
    }


def _parse_list_field(val) -> list:
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    if not val:
        return []
    s = str(val).strip()
    if s.startswith("["):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    return [x.strip() for x in s.split(",") if x.strip()]


def _row(r) -> dict:
    d = dict(r)
    d["issues"] = json.loads(d.pop("issues_json") or "[]")
    d["status_pemeriksaan"] = d.get("status_pemeriksaan") or "menunggu_pemeriksaan"
    d["catatan_petugas"] = d.get("catatan_petugas") or ""
    d["petugas_nama"] = d.get("petugas_nama") or ""
    d["admin_nama"] = d.get("admin_nama") or ""
    d["duplikat_dari"] = d.get("duplikat_dari") or ""
    d["is_archived"] = int(d.get("is_archived") or 0)

    # Sumber asal data (petugas / organisasi)
    d["sumber_lembaga"] = d.get("sumber_lembaga") or ""
    d["asal_peran"] = d.get("asal_peran") or ("organisasi" if d.get("org_id") else ("petugas" if d["petugas_nama"] else ""))
    if d.get("org_id") or d["asal_peran"] == "organisasi":
        d["asal_data_label"] = f"Organisasi: {d['sumber_lembaga'] or d['petugas_nama'] or '-'}"
    elif d["petugas_nama"]:
        d["asal_data_label"] = f"Petugas: {d['petugas_nama']}"
    else:
        d["asal_data_label"] = "Petugas / Lapangan"

    # Pemetaan fallback alamat nasional vs lama
    desa = d.get("desa") or d.get("nagari") or ""
    dusun = d.get("dusun") or d.get("jorong") or ""
    d["desa"] = desa
    d["dusun"] = dusun
    d["nagari"] = d.get("nagari") or desa
    d["jorong"] = d.get("jorong") or dusun
    d["provinsi"] = d.get("provinsi") or ("Sumatera Barat" if d.get("nagari") else "-")
    d["kabupaten"] = d.get("kabupaten") or ("Kabupaten Solok" if d.get("nagari") else "-")
    d["rt_rw"] = d.get("rt_rw") or ""

    # Parsing kolom bantuan & urgensi (mendukung JSON array maupun string dipisah koma)
    d["kebutuhan_mendesak"] = _parse_list_field(d.get("kebutuhan_mendesak"))
    d["kelompok_rentan"] = _parse_list_field(d.get("kelompok_rentan"))
    d["kebutuhan_belum_terpenuhi"] = _parse_list_field(d.get("kebutuhan_belum_terpenuhi"))
    try:
        d["faktor_urgensi"] = json.loads(d.get("faktor_urgensi_json") or "[]")
    except Exception:
        d["faktor_urgensi"] = []
    d["deskripsi_kebutuhan"] = d.get("deskripsi_kebutuhan") or ""
    d["status_bantuan"] = d.get("status_bantuan") or "belum"
    d["skor_urgensi"] = int(d.get("skor_urgensi") or 0)

    # Status efektif terpadu
    d["effective_status"] = get_effective_status(d)
    return d


# -----------------------------------------------------------------------------
# Manajemen Rencana / Komitmen Bantuan (aid_plans)
# -----------------------------------------------------------------------------

def insert_aid_plan(rec: dict) -> int:
    """Menyimpan rencana/komitmen bantuan baru dari suatu organisasi."""
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as con:
        cur = con.cursor()
        cur.execute(
            """INSERT INTO aid_plans
               (org_id, wilayah_level, wilayah_nama, kecamatan, jenis,
                perkiraan_jumlah, satuan, tanggal_rencana, status, catatan,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(rec["org_id"]),
                rec.get("wilayah_level") or "nagari",
                (rec.get("wilayah_nama") or "").strip(),
                (rec.get("kecamatan") or "").strip(),
                (rec.get("jenis") or "").strip(),
                (rec.get("perkiraan_jumlah") or "").strip(),
                (rec.get("satuan") or "").strip(),
                (rec.get("tanggal_rencana") or "").strip(),
                rec.get("status") or "direncanakan",
                (rec.get("catatan") or "").strip(),
                rec.get("created_at") or now,
                rec.get("updated_at") or now,
            ),
        )
        return cur.lastrowid


def list_aid_plans(org_id: int | None = None, status: str | None = None) -> list[dict]:
    """Mengambil daftar rencana bantuan beserta nama & tipe organisasi."""
    query = """
        SELECT p.*, u.nama_lengkap AS org_nama, u.org_type AS org_type,
               u.org_contact AS org_contact, u.username AS org_username
        FROM aid_plans p
        LEFT JOIN users u ON p.org_id = u.id
        WHERE 1=1
    """
    params = []
    if org_id is not None:
        query += " AND p.org_id=?"
        params.append(int(org_id))
    if status:
        query += " AND p.status=?"
        params.append(status)
    query += " ORDER BY p.tanggal_rencana ASC, p.id DESC"
    with connect() as con:
        rows = con.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_aid_plan(plan_id: int) -> dict | None:
    """Mengambil detail satu rencana bantuan."""
    with connect() as con:
        r = con.execute(
            """SELECT p.*, u.nama_lengkap AS org_nama, u.org_type AS org_type,
                      u.org_contact AS org_contact, u.username AS org_username
               FROM aid_plans p
               LEFT JOIN users u ON p.org_id = u.id
               WHERE p.id=?""",
            (int(plan_id),),
        ).fetchone()
        return dict(r) if r else None


def update_aid_plan_status(plan_id: int, status: str, catatan: str | None = None) -> bool:
    """Memperbarui status rencana ('direncanakan' | 'dilaksanakan' | 'selesai' | 'dibatalkan')."""
    if status not in ("direncanakan", "dilaksanakan", "selesai", "dibatalkan"):
        return False
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as con:
        if catatan is not None:
            con.execute(
                "UPDATE aid_plans SET status=?, catatan=?, updated_at=? WHERE id=?",
                (status, catatan.strip(), now, int(plan_id)),
            )
        else:
            con.execute(
                "UPDATE aid_plans SET status=?, updated_at=? WHERE id=?",
                (status, now, int(plan_id)),
            )
        return True
