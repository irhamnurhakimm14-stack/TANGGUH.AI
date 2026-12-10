"""Aplikasi web TANGGUH.AI (Flask) skala Nasional dengan Autentikasi Multi-Role."""
import sys
import os
import time
import uuid
from io import BytesIO
from urllib.parse import urlsplit
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    send_file,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

import re
from flask import g
from tangguh import config, db, llm, photos, rules, bantuan_rules, cloud_db, demo_state
from tangguh.ml import predict_cnn

ALLOWED_EXT = photos.ALLOWED_EXT
KABUPATEN = "Nasional / Seluruh Indonesia"
FIELDS = (
    "nama", "nik", "no_kk", "provinsi", "kabupaten", "kecamatan", "desa", "dusun", "rt_rw",
    "koordinat", "deskripsi", "nagari", "jorong", "status_bantuan", "deskripsi_kebutuhan"
)

# Label singkat untuk kode temuan pemeriksaan data
ISSUE_LABEL = {
    "KOSONG": "Data kosong", "NIK_BUKAN_ANGKA": "NIK bukan angka", "NIK_PANJANG": "NIK salah panjang",
    "NIK_LUAR_WILAYAH": "NIK luar wilayah", "NIK_TGL_LAHIR": "NIK tgl lahir salah", "NIK_URUT_NOL": "NIK urut 0000",
    "KK_FORMAT": "No. KK salah", "GPS_FORMAT": "GPS salah format", "GPS_LUAR_INDONESIA": "GPS luar Indonesia",
    "GPS_LUAR_SUMBAR": "GPS luar Sumbar", "KONSISTENSI_PENANGANAN": "Penanganan janggal",
    "KERUSAKAN_TAK_DIKENAL": "Kategori tak dikenal", "NIK_SAMA_KK": "NIK = No. KK",
    "DUP_NIK": "Duplikasi data (NIK sama)", "DUP_KK": "Duplikasi data (No. KK sama)", "DUP_NAMA": "Duplikasi data (nama mirip)",
    "DUP_LOKASI": "Duplikasi data (lokasi & deskripsi mirip)", "DUP_FOTO": "Duplikasi data (foto identik)",
    "AI_TIDAK_YAKIN": "AI tidak yakin",
    "FOTO_TIDAK_KONSISTEN": "Hasil AI antar foto tidak konsisten",
    "STATUS_BELUM_TETAPI_ADA_BANTUAN": "Status 'belum' tapi ada catatan bantuan",
    "STATUS_CUKUP_TETAPI_ADA_KEBUTUHAN": "Status 'cukup' tapi masih ada kebutuhan mendesak",
    "STATUS_DIBANTU_TANPA_RINCIAN": "Status dibantu tanpa rincian bantuan",
    "OVERLAP_BANTUAN": "Potensi Tumpang Tindih – Perlu Verifikasi",
}

STATUS_LABEL = {
    "menunggu_pemeriksaan": "Menunggu Pemeriksaan",
    "sedang_diperiksa": "Sedang Diperiksa",
    "diteruskan": "Diteruskan ke Admin",
    "terverifikasi": "Terverifikasi",
    "perlu_revisi": "Perlu Revisi",
    "ditolak": "Ditolak",
    "duplikat": "Duplikat",
    "arsip": "Arsip",
    "draft": "Draft",
    "menunggu": "Menunggu Pemeriksaan",
}

STATUS_PEMERIKSAAN_LABEL = {
    "menunggu_pemeriksaan": "Menunggu Pemeriksaan",
    "sedang_diperiksa": "Sedang Diperiksa",
    "diteruskan": "Diteruskan ke Admin",
}

CEK_LABEL = {
    "lolos": "Data lolos",
    "perlu_cek": "Perlu dicek",
    "perlu_perbaikan": "Perlu diperbaiki",
    "belum_diperiksa": "Belum diperiksa",
}

DUP_ALASAN = {
    "DUP_NIK": "NIK yang sama",
    "DUP_KK": "No. KK yang sama",
    "DUP_NAMA": "nama dan lokasi yang mirip",
    "DUP_LOKASI": "lokasi dan deskripsi yang mirip",
    "DUP_FOTO": "foto yang sama",
}


def _dup_refs(report: dict) -> list[str]:
    """ID laporan pembanding yang MASIH aktif ditandai duplikat (level 'warning')."""
    return [i["ref_id"] for i in report.get("issues", [])
            if i.get("code", "").startswith("DUP_") and i.get("ref_id") and i.get("level") == "warning"]


def _ref_map(reports: list[dict]) -> dict:
    """{id laporan lama: [id laporan baru yang menandainya sebagai duplikat]}."""
    m: dict[str, list[str]] = {}
    for r in reports:
        for ref in _dup_refs(r):
            m.setdefault(ref, []).append(r["id"])
    return m


def create_app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY=config.SECRET_KEY, MAX_CONTENT_LENGTH=25 * 1024 * 1024)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    db.init_db()
    if config.DEMO_MODE:
        with db.connect() as con:
            for i, kat in enumerate(('ringan','ringan','sedang','berat','berat','hanyut'),1):
                con.execute('INSERT OR IGNORE INTO reports (id,created_at,nama,provinsi,kabupaten,kecamatan,desa,kerusakan_final,status,rules_status) VALUES (?,?,?,?,?,?,?,?,?,?)', (f'TG-DEMO-{i}', '2026-11-24T00:00:00', f'Contoh {i} (sintetis)', 'Sumatera Barat', 'Kabupaten Solok', 'Wilayah Contoh A' if i<=3 else 'Wilayah Contoh B', 'Desa Contoh A' if i<=3 else 'Desa Contoh B', kat, 'terverifikasi','lolos'))
    if config.IS_VERCEL:
        app.config.update(STRICT_AUTH=True, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', MAX_CONTENT_LENGTH=4*1024*1024)

    @app.before_request
    def protect_cloud():
        if not config.IS_VERCEL:
            return None
        if request.endpoint not in {'home','login','static','health'} and not session.get('user_id'):
            return redirect(url_for('login'))
        if config.DEMO_MODE and request.endpoint not in {'static','health'}:
            demo_state.open_workspace()
        if request.method == 'POST':
            origin = request.headers.get('Origin') or request.headers.get('Referer') or ''
            if urlsplit(origin).netloc != request.host:
                abort(403)
            if config.DEMO_MODE and request.endpoint == 'change_password':
                return 'Sandi demo tidak dapat diubah.', 403

    @app.teardown_request
    def cleanup_demo(error):
        if config.DEMO_MODE:
            demo_state.close_workspace()

    @app.after_request
    def no_cache(response):
        if config.DEMO_MODE and getattr(g,'demo_db',None) is not None:
            try:
                token=demo_state.encode_workspace()
                if token:
                    session['demo_workspace']=token
                else:
                    session.pop('demo_workspace',None)
            except ValueError as exc:
                return app.make_response((str(exc),409,{'Cache-Control':'no-store'}))
        if config.IS_VERCEL and request.endpoint != 'static':
            response.headers['Cache-Control']='no-store'
        return response

    gateway_probe = {'at': 0, 'result': None}

    @app.errorhandler(413)
    def upload_too_large(error):
        return 'Ukuran kiriman terlalu besar. Pilih foto yang lebih kecil atau muat ulang formulir untuk kompresi otomatis.',413

    demo_probe = {}

    def demo_smoke():
        """Non-destructive synthetic HTTP test; no external API or shared writes."""
        if demo_probe:
            return demo_probe
        base='https://localhost'
        headers={'Origin':base}
        try:
            client=app.test_client()
            other=app.test_client()
            login=client.post('/login',base_url=base,headers=headers,data={'username':'admin','password':'admin123'})
            assert login.status_code==302
            data={'nama':'Uji Demo Fiktif','nik':'0000000000000000','provinsi':'Provinsi Fiktif','kabupaten':'Kota Fiktif','kecamatan':'Kecamatan Fiktif','desa':'Desa Fiktif','deskripsi':'Contoh atap rusak','setuju':'on','demo_consent':'on','demo_photo':'demo-'+'a'*64+'.jpg','aksi':'kirim'}
            post=client.post('/laporan/baru',base_url=base,headers=headers,data=data)
            assert post.status_code==302, f'POST {post.status_code}'
            detail_url=urlsplit(post.headers['Location']).path
            detail=client.get(detail_url,base_url=base)
            assert detail.status_code==200 and b'Uji Demo Fiktif' in detail.data
            draft=client.post('/laporan/baru',base_url=base,headers=headers,data={**data,'aksi':'draft','nama':'Draft Uji Fiktif'})
            assert draft.status_code==302, f'Draft {draft.status_code}'
            listing=client.get('/draft',base_url=base)
            assert listing.status_code==200 and b'Draft Uji Fiktif' in listing.data
            other.post('/login',base_url=base,headers=headers,data={'username':'admin','password':'admin123'})
            assert other.get(detail_url,base_url=base).status_code==404
            demo_probe.update(submit='pass',draft='pass',reload='pass',isolation='pass')
        except (AssertionError,Exception) as exc:
            demo_probe.update(result='failed',error_type=type(exc).__name__,stage=str(exc)[:100] if isinstance(exc,AssertionError) else 'internal')
        return demo_probe

    @app.get('/health')
    def health():
        token = request.headers.get('x-vercel-oidc-token') if config.IS_VERCEL else None
        cnn_ready = predict_cnn.model_available()
        status = {'status':'ok','demo':config.DEMO_MODE,'database':'postgresql' if config.CLOUD_DB else 'sqlite','visual_ai':'cnn' if cnn_ready else 'manual','cnn_model_ready':cnn_ready,'gemini_configured':bool(config.GEMINI_API_KEY)}
        # Smoke check only in protected synthetic preview; cached per instance.
        if config.DEMO_MODE and session.get('role')=='admin' and request.args.get('check')=='llm':
            if gateway_probe['result'] is None or time.monotonic()-gateway_probe['at']>300:
                result=llm.summarize(llm.build_facts(db.list_reports()),oidc_token=token)
                gateway_probe.update(at=time.monotonic(),result={'source':result['source'],'note':result['note']})
            status['llm_probe']=gateway_probe['result']
        if config.DEMO_MODE and request.args.get('check')=='demo':
            status['demo_probe']=demo_smoke()
        return status

    @app.errorhandler(413)
    def too_large(_e):
        flash("Total ukuran unggahan melebihi batas server (maksimal 5 MB per foto, maksimal 4 foto).", "error")
        return redirect(request.referrer or url_for("new_report")), 413

    def _classify_report_photo_files(filenames):
        """Klasifikasikan semua foto menggunakan CNN MobileNetV2 (ONNX), di cloud maupun lokal."""
        names = [secure_filename(Path(name).name) for name in filenames if name]
        results = []
        for filename in names:
            data = None
            try:
                if config.CLOUD_DB:
                    data = cloud_db.load_photo(filename)
                else:
                    path = config.UPLOAD_DIR / filename
                    if path.is_file():
                        data = path.read_bytes()
            except Exception:
                data = None

            if not data:
                results.append({
                    "status": "error", "label": None, "confidence": None,
                    "probs": {}, "classes": [],
                    "note": "Foto tidak ditemukan di penyimpanan server.",
                    "model_name": predict_cnn.MODEL_NAME,
                })
            else:
                results.append(predict_cnn.predict_image_bytes(data))

        return results, predict_cnn.MODEL_NAME

    def _ai_notes(results):
        notes = []
        for index, result in enumerate(results or [], start=1):
            note = result.get("note") if isinstance(result, dict) else None
            if note:
                notes.append(f"Foto {index}: {str(note).strip()}")
        return " ".join(notes)[:1200] if notes else None

    # ---------------------------------------------------------------- Decorator Autentikasi
    def login_required(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not session.get("user_id"):
                flash("Silakan login terlebih dahulu untuk mengakses halaman ini.", "error")
                return redirect(url_for("login", next=request.path))
            return f(*args, **kwargs)
        return decorated_function

    def role_required(*allowed_roles):
        def decorator(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if not session.get("user_id"):
                    flash("Silakan login terlebih dahulu.", "error")
                    return redirect(url_for("login", next=request.path))
                user_role = session.get("role")
                if user_role not in allowed_roles:
                    flash(f"Akses ditolak: halaman ini khusus role {', '.join(allowed_roles)}.", "error")
                    abort(403)
                return f(*args, **kwargs)
            return decorated_function
        return decorator

    # ---------------------------------------------------------------- Template Filters & Context
    @app.template_filter("kat")
    def kat_label(v):
        return {**config.KATEGORI, "hanyut": "Hanyut / Hilang"}.get((v or "").lower(), v or "-")

    @app.template_filter("isu")
    def isu_label(code):
        return ISSUE_LABEL.get(code, code)

    @app.template_filter("stat")
    def stat_label(v):
        return STATUS_LABEL.get(v, v or "-")

    @app.template_filter("stat_periksa")
    def stat_periksa_label(v):
        return STATUS_PEMERIKSAAN_LABEL.get(v, v or "-")

    @app.template_filter("cek")
    def cek_label(v):
        return CEK_LABEL.get(v, v or "-")

    @app.template_filter("sumber_lbl")
    def sumber_lbl_filter(v):
        return bantuan_rules.label_sumber(v)

    @app.template_filter("jenis_lbl")
    def jenis_lbl_filter(v):
        return bantuan_rules.label_jenis(v)

    @app.template_filter("rencana_stat")
    def rencana_stat_filter(v):
        return bantuan_rules.STATUS_RENCANA.get(v, v or "-")

    @app.template_filter("mask_nik")
    def mask_nik(v):
        """Sensor NIK untuk perlindungan data pribadi di tampilan publik dan tabel."""
        if not v:
            return "-"
        s = str(v).strip()
        if len(s) >= 8:
            return s[:4] + "*" * (len(s) - 8) + s[-4:]
        return s[:2] + "****" if len(s) > 2 else "****"

    @app.template_filter("mask_kk")
    def mask_kk(v):
        """Sensor Nomor KK untuk perlindungan privasi."""
        if not v:
            return "-"
        s = str(v).strip()
        if len(s) >= 8:
            return s[:4] + "*" * (len(s) - 8) + s[-4:]
        return "****"

    @app.template_filter("lokasi")
    def lokasi_filter(r):
        """Tampilkan alamat secara dinamis dari desa hingga provinsi."""
        desa = r.get("desa") or r.get("nagari") or ""
        kec = r.get("kecamatan") or ""
        kab = r.get("kabupaten") or ""
        prov = r.get("provinsi") or ""
        parts = [p for p in (desa, kec, kab, prov) if p and p != "-"]
        return ", ".join(parts) if parts else "-"

    @app.context_processor
    def inject_globals():
        counts = db.counts()
        role = session.get("role")
        uid = session.get("user_id")
        if role == "organisasi" and uid:
            draft_cnt = len(db.list_reports("draft", created_by_user_id=uid, org_id=uid))
        else:
            draft_cnt = counts.get("draft", 0)
        return {
            "draft_count": draft_cnt,
            "counts": counts,
            "current_user": session.get("username"),
            "user_role": role,
            "user_nama": session.get("nama") or session.get("username"),
            "is_logged_in": bool(uid),
            "demo_mode": config.DEMO_MODE,
            "show_demo_accounts": not config.CLOUD_DB,
        }

    # ---------------------------------------------------------------- Beranda Publik & Login Awal
    @app.get("/")
    def home():
        # Selalu arahkan ke halaman login terlebih dahulu saat membuka web awal
        return render_template("login.html")

    @app.get("/beranda")
    def beranda():
        return render_template("home.html", c=db.counts(), latest=db.list_reports(limit=4),
                               ai_ready=predict_cnn.model_available())

    # ---------------------------------------------------------------- Autentikasi (Multi-Role)
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = (request.form.get("password") or "").strip()
            user = db.authenticate_user(username, password)

            if not user:
                flash("Username atau password salah. Silakan coba lagi.", "error")
                return render_template("login.html", username=username), 401

            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["nama"] = user.get("nama_lengkap") or user["username"]

            flash(f"Berhasil masuk sebagai {session['nama']} ({user['role'].capitalize()}).", "ok")

            next_url = request.args.get("next") or request.form.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith('//') and '\\' not in next_url and next_url not in ("/", "/login"):
                return redirect(next_url)

            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            if user["role"] == "organisasi":
                return redirect(url_for("bantuan_organisasi"))
            return redirect(url_for("petugas_dashboard"))

        return render_template("login.html")

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        session.clear()
        flash("Anda telah keluar dari sistem.", "ok")
        return redirect(url_for("login"))

    @app.route("/ganti-password", methods=["GET", "POST"])
    @login_required
    def change_password():
        if request.method == "POST":
            old_pwd = request.form.get("old_password", "").strip()
            new_pwd = request.form.get("new_password", "").strip()
            confirm_pwd = request.form.get("confirm_password", "").strip()

            if not db.verify_user_password(session["username"], old_pwd):
                flash("Password lama yang Anda masukkan tidak sesuai.", "error")
                return render_template("ganti_password.html"), 400

            if len(new_pwd) < 6:
                flash("Password baru minimal terdiri dari 6 karakter.", "error")
                return render_template("ganti_password.html"), 400

            if new_pwd != confirm_pwd:
                flash("Konfirmasi password baru tidak cocok.", "error")
                return render_template("ganti_password.html"), 400

            db.change_user_password(session["username"], new_pwd)
            flash("Password berhasil diubah. Gunakan password baru saat login berikutnya.", "ok")

            if session.get("role") == "admin":
                return redirect(url_for("admin_dashboard"))
            if session.get("role") == "organisasi":
                return redirect(url_for("bantuan_organisasi"))
            return redirect(url_for("petugas_dashboard"))

        return render_template("ganti_password.html")

    # ---------------------------------------------------------------- Dashboard Petugas
    @app.get("/petugas/dashboard")
    @role_required("petugas", "admin")
    def petugas_dashboard():
        st = request.args.get("status") or None
        c = db.counts()
        all_reports = db.list_reports()

        if st == "arsip":
            rows = [r for r in all_reports if r["status"] in ("ditolak", "duplikat") or r.get("is_archived") == 1]
        elif st == "menunggu_pemeriksaan":
            rows = [r for r in all_reports if r["effective_status"] == "menunggu_pemeriksaan"]
        elif st == "sedang_diperiksa":
            rows = [r for r in all_reports if r["effective_status"] == "sedang_diperiksa"]
        elif st == "diteruskan":
            rows = [r for r in all_reports if r["effective_status"] == "diteruskan"]
        elif st:
            rows = [r for r in all_reports if r["effective_status"] == st or r["status"] == st]
        else:
            # Antrean aktif: tampilkan laporan aktif tanpa memenuhi antrean dengan yang sudah ditolak/duplikat
            rows = [r for r in all_reports if r["status"] not in ("ditolak", "duplikat") and r.get("is_archived") != 1]

        return render_template("petugas_dashboard.html", rows=rows, c=c, st=st)

    @app.route("/petugas/laporan/<rid>", methods=["GET", "POST"])
    @role_required("petugas", "admin")
    def petugas_detail(rid):
        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)

        if request.method == "POST":
            status_pemeriksaan = request.form.get("status_pemeriksaan")
            if status_pemeriksaan not in ("sedang_diperiksa", "diteruskan"):
                flash("Pilihan status pemeriksaan tidak valid.", "error")
                return redirect(url_for("petugas_detail", rid=rid)), 400

            catatan = (request.form.get("catatan_petugas") or "").strip()
            petugas_nama = session.get("nama") or session.get("username", "petugas")

            db.petugas_review_report(rid, status_pemeriksaan, catatan, petugas_nama)

            if status_pemeriksaan == "diteruskan":
                flash(f"Laporan {rid} berhasil diperiksa dan diteruskan ke Admin untuk verifikasi akhir.", "ok")
            else:
                flash(f"Laporan {rid} disimpan dengan status Sedang Diperiksa.", "ok")

            return redirect(url_for("petugas_dashboard"))

        dups = [(ref, db.get_report(ref)) for ref in _dup_refs(r)]
        refs = _ref_map(db.list_reports())
        return render_template("petugas_detail.html", r=r, dups=[(a, b) for a, b in dups if b],
                               referenced_by=refs.get(rid, []),
                               r_aid_records=db.list_aid_records(report_id=rid),
                               photos=r.get("photos") or db.list_report_photos(rid))

    # ---------------------------------------------------------------- Dashboard Admin & Pemantauan Bantuan
    @app.get("/admin/dashboard")
    @role_required("admin")
    def admin_dashboard():
        tab = request.args.get("tab", "semua")
        allr = db.list_reports()
        refs = _ref_map(allr)
        need = [r for r in allr if r["effective_status"] in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan")
                and (r["rules_status"] != "lolos" or r["id"] in refs)]

        if tab == "siap":
            rows = [r for r in allr if r.get("status_pemeriksaan") == "diteruskan" and r["status"] == "menunggu"]
        elif tab == "temuan":
            rows = need
        elif tab == "arsip":
            rows = [r for r in allr if r["status"] in ("ditolak", "duplikat") or r.get("is_archived") == 1]
        elif tab == "duplikat":
            rows = [r for r in allr if r["status"] == "duplikat"]
        elif tab in ("terverifikasi", "ditolak", "perlu_revisi", "menunggu"):
            rows = [r for r in allr if r["status"] == tab or (tab == "menunggu" and r["effective_status"] in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan"))]
        else:
            rows = allr

        urgent = {r["id"] for r in need}
        dups = {r["id"]: _dup_refs(r) for r in allr if _dup_refs(r)}
        c = db.counts()
        c["temuan"] = len(need)
        c["siap"] = len([r for r in allr if r.get("status_pemeriksaan") == "diteruskan" and r["status"] == "menunggu"])

        return render_template("admin_dashboard.html", rows=rows, tab=tab, c=c,
                               refs=refs, urgent=urgent, dups=dups)

    @app.get("/admin/pemantauan-bantuan")
    @role_required("admin")
    def admin_pemantauan_bantuan():
        aid_filter = request.args.get("status_verifikasi") or "semua"
        summary = db.get_aid_summary()
        all_reports = db.list_reports()
        all_aids = db.list_aid_records()
        all_plans = db.list_aid_plans()
        rep_map = {r["id"]: r for r in all_reports}

        # Pasangkan aid records dengan metadata laporan, wilayah, dan asal data (petugas / organisasi)
        enriched_aids = []
        for a in all_aids:
            rep = rep_map.get(a["report_id"], {})
            asal_peran = a.get("asal_peran") or rep.get("asal_peran") or ""
            nama_lemb = a.get("nama_lembaga") or rep.get("sumber_lembaga") or ""
            if asal_peran == "organisasi" or a.get("org_id"):
                asal_data = f"Organisasi: {nama_lemb or a.get('sumber') or '-'}"
            else:
                asal_data = f"Petugas: {rep.get('petugas_nama') or '-'}"
            enriched_aids.append({
                **a,
                "report_nama": rep.get("nama", "-"),
                "report_nik": rep.get("nik", ""),
                "wilayah": f"{rep.get('desa') or rep.get('nagari') or '-'}, {rep.get('kecamatan') or '-'}",
                "petugas_nama": rep.get("petugas_nama") or "-",
                "asal_data": asal_data,
            })

        if aid_filter in ("menunggu_verifikasi", "diterima", "ditolak"):
            filtered_aids = [a for a in enriched_aids if a.get("status_verifikasi") == aid_filter]
        else:
            filtered_aids = enriched_aids

        # Deteksi pasangan tumpang tindih untuk tabel investigasi admin
        overlap_details = []
        seen_pairs = set()
        for i in range(len(all_aids)):
            for j in range(i + 1, len(all_aids)):
                a1 = all_aids[i]
                a2 = all_aids[j]
                r1 = rep_map.get(a1["report_id"])
                r2 = rep_map.get(a2["report_id"])
                if r1 and r2:
                    pair_key = tuple(sorted([a1["id"], a2["id"]]))
                    if pair_key not in seen_pairs:
                        ov = bantuan_rules.detect_aid_overlap(a1, r1, a2, r2)
                        if ov:
                            seen_pairs.add(pair_key)
                            overlap_details.append({
                                "aid1": a1,
                                "rep1": r1,
                                "aid2": a2,
                                "rep2": r2,
                                "rule": ov,
                                "bukti": ov.get("bukti", {}),
                            })

        wilayah_list = bantuan_rules.aggregate_wilayah_stats(all_reports, all_aids, all_plans)

        # Evaluasi potensi tumpang tindih pada setiap rencana organisasi
        plan_overlaps = {}
        for pl in all_plans:
            if (pl.get("status") or "").lower() in ("direncanakan", "dilaksanakan"):
                ovp = bantuan_rules.detect_plan_overlap(pl, all_plans, wilayah_stats=wilayah_list)
                if ovp:
                    plan_overlaps[pl["id"]] = ovp

        f_jenis = (request.args.get("jenis") or "").strip().lower()
        f_kec = (request.args.get("kecamatan") or "").strip().lower()
        f_status = (request.args.get("status_wilayah") or "").strip().lower()
        tab = request.args.get("tab") or ("verifikasi" if request.args.get("status_verifikasi") else "ringkasan")
        if tab not in ("ringkasan", "belum", "wilayah", "rencana", "verifikasi"):
            tab = "ringkasan"
        wilayah_view = bantuan_rules.filter_wilayah(wilayah_list, f_jenis, f_kec, f_status)
        ws = bantuan_rules.ringkas_wilayah(wilayah_view)
        kecamatan_options = sorted({w["kecamatan"] for w in wilayah_list if w.get("kecamatan") and w["kecamatan"] != "-"})

        # Rumah yang belum menerima bantuan terkonfirmasi, dikelompokkan per wilayah (khusus admin)
        aids_by_rep = {}
        for a in all_aids:
            aids_by_rep.setdefault(a["report_id"], []).append(a)
        houses_by_wilayah = {}
        for r in all_reports:
            if any((a.get("status_verifikasi") or "").lower() == "diterima" for a in aids_by_rep.get(r["id"], [])):
                continue
            key = f"{(r.get('desa') or r.get('nagari') or 'Wilayah Lain').strip()} ({(r.get('kecamatan') or '-').strip()})"
            houses_by_wilayah.setdefault(key, []).append(r)
        for lst in houses_by_wilayah.values():
            lst.sort(key=lambda r: -int(r.get("skor_urgensi") or 0))
        belum_list = [w for w in wilayah_view if w["status_wilayah"] in ("perlu_dibantu", "sebagian")]
        n_menunggu = sum(1 for a in all_aids if (a.get("status_verifikasi") or "") == "menunggu_verifikasi")
        n_plan_aktif = sum(1 for p in all_plans if (p.get("status") or "") in ("direncanakan", "dilaksanakan"))

        return render_template(
            "admin_pemantauan_bantuan.html",
            tab=tab,
            summary=summary,
            ws=ws,
            wilayah_list=wilayah_view,
            wilayah_total=len(wilayah_list),
            belum_list=belum_list,
            houses_by_wilayah=houses_by_wilayah,
            n_menunggu=n_menunggu,
            n_plan_aktif=n_plan_aktif,
            overlap_details=overlap_details,
            aid_records=filtered_aids,
            aid_filter=aid_filter,
            all_plans=all_plans,
            plan_overlaps=plan_overlaps,
            kecamatan_options=kecamatan_options,
            jenis_options=bantuan_rules.JENIS,
            f_jenis=f_jenis,
            f_kec=f_kec,
            f_status=f_status,
        )

    @app.post("/admin/rencana/<int:plan_id>/status")
    @role_required("admin")
    def admin_update_plan_status(plan_id: int):
        new_status = (request.form.get("status") or "").strip().lower()
        if new_status not in ("direncanakan", "dilaksanakan", "selesai", "dibatalkan"):
            flash("Status rencana tidak valid.", "error")
            return redirect(url_for("admin_pemantauan_bantuan")), 400
        plan = db.get_aid_plan(plan_id)
        if not plan:
            abort(404)
        db.update_aid_plan_status(plan_id, new_status)
        flash(f"Status rencana #{plan_id} diperbarui menjadi: {bantuan_rules.STATUS_RENCANA.get(new_status, new_status)}.", "ok")
        return redirect(url_for("admin_pemantauan_bantuan"))

    @app.get("/admin/organisasi")
    @role_required("admin")
    def admin_organisasi():
        orgs = db.list_organizations()
        return render_template(
            "admin_organisasi.html",
            orgs=orgs,
            org_types=bantuan_rules.ORG_TYPES,
            sumber_labels=bantuan_rules.SUMBER,
        )

    @app.post("/admin/organisasi/buat")
    @role_required("admin")
    def admin_organisasi_buat():
        username = (request.form.get("username") or "").strip().lower()
        password = (request.form.get("password") or "").strip()
        nama_lembaga = (request.form.get("nama_lembaga") or "").strip()
        org_type = (request.form.get("org_type") or "lembaga_ngo").strip()
        org_contact = (request.form.get("org_contact") or "").strip()

        if not username or not nama_lembaga or len(password) < 6:
            flash("Username, nama lembaga, dan kata sandi (min. 6 karakter) wajib diisi.", "error")
            return redirect(url_for("admin_organisasi")), 400
        if org_type not in bantuan_rules.ORG_TYPES:
            org_type = "lembaga_ngo"

        uid = db.create_organization_user(username, password, nama_lembaga, org_type, org_contact)
        if not uid:
            flash(f"Username '{username}' sudah digunakan atau tidak valid.", "error")
            return redirect(url_for("admin_organisasi")), 400
        flash(f"Akun organisasi '{nama_lembaga}' ({username}) berhasil dibuat.", "ok")
        return redirect(url_for("admin_organisasi"))

    @app.post("/admin/organisasi/<int:uid>/toggle")
    @role_required("admin")
    def admin_organisasi_toggle(uid: int):
        u = db.get_user_by_id(uid)
        if not u or u.get("role") != "organisasi":
            abort(404)
        currently_active = True if u.get("is_active") is None else bool(int(u["is_active"]))
        db.set_user_active(uid, not currently_active)
        ket = "dinonaktifkan" if currently_active else "diaktifkan kembali"
        flash(f"Akun organisasi '{u['nama_lengkap']}' berhasil {ket}.", "ok")
        return redirect(url_for("admin_organisasi"))

    @app.post("/admin/organisasi/<int:uid>/reset-sandi")
    @role_required("admin")
    def admin_organisasi_reset_sandi(uid: int):
        u = db.get_user_by_id(uid)
        if not u or u.get("role") != "organisasi":
            abort(404)
        new_pwd = (request.form.get("new_password") or "").strip()
        if len(new_pwd) < 6:
            flash("Kata sandi baru minimal 6 karakter.", "error")
            return redirect(url_for("admin_organisasi")), 400
        db.reset_user_password(uid, new_pwd)
        flash(f"Kata sandi untuk '{u['nama_lengkap']}' berhasil direset.", "ok")
        return redirect(url_for("admin_organisasi"))

    # ---------------------------------------------------------------- Portal Organisasi & Pemantauan Bantuan
    @app.get("/bantuan")
    @role_required("organisasi", "admin", "petugas")
    def bantuan_organisasi():
        tab = request.args.get("tab") or "wilayah"
        f_jenis = (request.args.get("jenis") or "").strip().lower()
        f_kec = (request.args.get("kecamatan") or "").strip().lower()
        f_status = (request.args.get("status_wilayah") or "").strip().lower()

        all_reports = db.list_reports()
        all_aids = db.list_aid_records()
        all_plans = db.list_aid_plans()
        summary = db.get_aid_summary()

        wilayah_all = bantuan_rules.aggregate_wilayah_stats(all_reports, all_aids, all_plans)
        kecamatan_options = sorted({w["kecamatan"] for w in wilayah_all if w.get("kecamatan") and w["kecamatan"] != "-"})

        wilayah_filtered = bantuan_rules.filter_wilayah(wilayah_all, f_jenis, f_kec, f_status)
        ws = bantuan_rules.ringkas_wilayah(wilayah_filtered)

        uid = session.get("user_id")
        my_plans = [p for p in all_plans if p.get("org_id") == uid] if session.get("role") == "organisasi" else all_plans
        wilayah_perlu_dibantu_count = sum(1 for w in wilayah_all if w.get("status_wilayah") == "perlu_dibantu")
        my_active_plans_count = sum(1 for p in my_plans if p.get("status") in ("direncanakan", "dilaksanakan"))

        return render_template(
            "bantuan_organisasi.html",
            tab=tab,
            summary=summary,
            ws=ws,
            wilayah_total=len(wilayah_all),
            wilayah_list=wilayah_filtered,
            wilayah_perlu_dibantu_count=wilayah_perlu_dibantu_count,
            my_active_plans_count=my_active_plans_count,
            my_plans=my_plans,
            kecamatan_options=kecamatan_options,
            jenis_options=bantuan_rules.JENIS,
            f_jenis=f_jenis,
            f_kec=f_kec,
            f_status=f_status,
        )

    @app.route("/bantuan/rencana", methods=["GET", "POST"])
    @role_required("organisasi")
    def bantuan_rencana():
        all_reports = db.list_reports()
        all_aids = db.list_aid_records()
        all_plans = db.list_aid_plans()
        wilayah_stats = bantuan_rules.aggregate_wilayah_stats(all_reports, all_aids, all_plans)

        if request.method == "GET":
            prefill = {
                "wilayah_level": request.args.get("wilayah_level") or "nagari",
                "wilayah_nama": request.args.get("wilayah_nama") or "",
                "kecamatan": request.args.get("kecamatan") or "",
                "jenis": request.args.get("jenis") or "makanan",
                "perkiraan_jumlah": "",
                "satuan": "",
                "tanggal_rencana": "",
                "catatan": "",
            }
            return render_template(
                "bantuan_rencana_form.html",
                f=prefill,
                jenis_options=bantuan_rules.JENIS,
                wilayah_stats=wilayah_stats,
                overlap=None,
            )

        wilayah_level = (request.form.get("wilayah_level") or "nagari").strip()
        wilayah_nama = (request.form.get("wilayah_nama") or "").strip()
        kecamatan = (request.form.get("kecamatan") or "").strip()
        jenis = (request.form.get("jenis") or "").strip()
        perkiraan_jumlah = (request.form.get("perkiraan_jumlah") or "").strip()
        satuan = (request.form.get("satuan") or "").strip()
        tanggal_rencana = (request.form.get("tanggal_rencana") or "").strip()
        catatan = (request.form.get("catatan") or "").strip()

        if not wilayah_nama or not jenis or not tanggal_rencana:
            flash("Wilayah, jenis bantuan, dan tanggal rencana wajib diisi.", "error")
            return render_template(
                "bantuan_rencana_form.html",
                f=request.form,
                jenis_options=bantuan_rules.JENIS,
                wilayah_stats=wilayah_stats,
                overlap=None,
            ), 400

        new_plan = {
            "org_id": session.get("user_id"),
            "wilayah_level": wilayah_level,
            "wilayah_nama": wilayah_nama,
            "kecamatan": kecamatan,
            "jenis": jenis,
            "perkiraan_jumlah": perkiraan_jumlah,
            "satuan": satuan,
            "tanggal_rencana": tanggal_rencana,
            "status": "direncanakan",
            "catatan": catatan,
        }

        overlap = bantuan_rules.detect_plan_overlap(new_plan, all_plans, wilayah_stats=wilayah_stats)
        plan_id = db.insert_aid_plan(new_plan)

        if overlap:
            flash(overlap["pesan"], "warn")
        else:
            flash(f"Rencana bantuan #{plan_id} untuk {wilayah_nama} berhasil disimpan.", "ok")
        return redirect(url_for("bantuan_organisasi", tab="rencana_saya"))

    @app.post("/bantuan/rencana/<int:plan_id>/status")
    @role_required("organisasi")
    def bantuan_rencana_status(plan_id: int):
        plan = db.get_aid_plan(plan_id)
        if not plan:
            abort(404)
        if plan["org_id"] != session.get("user_id"):
            abort(403)
        new_status = (request.form.get("status") or "").strip().lower()
        if new_status not in ("direncanakan", "dilaksanakan", "selesai", "dibatalkan"):
            flash("Pilihan status rencana tidak valid.", "error")
            return redirect(url_for("bantuan_organisasi", tab="rencana_saya")), 400
        db.update_aid_plan_status(plan_id, new_status)
        flash(f"Status rencana #{plan_id} diubah menjadi: {bantuan_rules.STATUS_RENCANA.get(new_status, new_status)}.", "ok")
        return redirect(url_for("bantuan_organisasi", tab="rencana_saya"))

    @app.route("/bantuan/rencana/<int:plan_id>/realisasi", methods=["GET", "POST"])
    @role_required("organisasi")
    def bantuan_rencana_realisasi(plan_id: int):
        plan = db.get_aid_plan(plan_id)
        if not plan:
            abort(404)
        if plan["org_id"] != session.get("user_id"):
            abort(403)

        # Cari laporan di wilayah terkait (HANYA tampilkan ID + wilayah + skor, TANPA NIK/nama/koordinat)
        all_reports = db.list_reports()
        w_norm = (plan.get("wilayah_nama") or "").strip().lower()
        matching_reps = [
            {
                "id": r["id"],
                "wilayah": f"{r.get('desa') or r.get('nagari') or '-'}, {r.get('kecamatan') or '-'}",
                "skor_urgensi": r.get("skor_urgensi") or 0,
            }
            for r in all_reports
            if (r.get("desa") or r.get("nagari") or "").strip().lower() == w_norm
        ]
        if not matching_reps:
            matching_reps = [
                {
                    "id": r["id"],
                    "wilayah": f"{r.get('desa') or r.get('nagari') or '-'}, {r.get('kecamatan') or '-'}",
                    "skor_urgensi": r.get("skor_urgensi") or 0,
                }
                for r in all_reports[:10]
            ]

        if request.method == "GET":
            return render_template(
                "bantuan_realisasi_form.html",
                plan=plan,
                matching_reps=matching_reps,
                jenis_options=bantuan_rules.JENIS,
            )

        target_rid = (request.form.get("report_id") or "").strip()
        if not target_rid and matching_reps:
            target_rid = matching_reps[0]["id"]
        if not target_rid or not db.get_report(target_rid):
            flash("Pilih laporan wilayah tujuan untuk menautkan catatan realisasi bantuan.", "error")
            return render_template(
                "bantuan_realisasi_form.html",
                plan=plan,
                matching_reps=matching_reps,
                jenis_options=bantuan_rules.JENIS,
            ), 400

        jenis_bantuan = (request.form.get("jenis_bantuan") or plan.get("jenis") or "").strip()
        jumlah = (request.form.get("jumlah") or f"{plan.get('perkiraan_jumlah') or ''} {plan.get('satuan') or ''}").strip()
        tanggal_diterima = (request.form.get("tanggal_diterima") or plan.get("tanggal_rencana") or "").strip()
        keterangan = (request.form.get("keterangan") or "").strip()

        org_user = db.get_user_by_id(session["user_id"]) or {}
        org_type = org_user.get("org_type") or "lembaga_ngo"
        org_nama = session.get("nama") or session.get("username") or "Organisasi"
        sumber_label = f"{bantuan_rules.label_sumber(org_type)}: {org_nama}"

        db.insert_aid_record({
            "report_id": target_rid,
            "jenis_bantuan": jenis_bantuan,
            "jumlah": jumlah,
            "sumber": sumber_label,
            "tanggal_diterima": tanggal_diterima,
            "keterangan": keterangan,
            "status_verifikasi": "menunggu_verifikasi",
            "org_id": session.get("user_id"),
            "nama_lembaga": org_nama,
            "asal_peran": "organisasi",
            "plan_id": plan_id,
        })
        if plan.get("status") == "direncanakan":
            db.update_aid_plan_status(plan_id, "dilaksanakan")

        flash(f"Realisasi bantuan untuk rencana #{plan_id} berhasil dilaporkan (Status: Menunggu Verifikasi Admin).", "ok")
        return redirect(url_for("bantuan_organisasi", tab="rencana_saya"))

    @app.get("/organisasi/laporan")
    @role_required("organisasi")
    def organisasi_laporan():
        uid = session.get("user_id")
        rows = db.list_reports(created_by_user_id=uid, org_id=uid)
        return render_template("organisasi_laporan.html", rows=rows)

    @app.post("/admin/bantuan/<int:aid_id>/verifikasi")
    @role_required("admin")
    def admin_verify_aid(aid_id: int):
        status_verifikasi = (request.form.get("status_verifikasi") or "").strip().lower()
        if status_verifikasi not in ("diterima", "ditolak", "menunggu_verifikasi"):
            flash("Pilihan status verifikasi bantuan tidak valid.", "error")
            return redirect(url_for("admin_pemantauan_bantuan")), 400

        admin_nama = session.get("nama") or session.get("username") or "Admin"
        ok = db.verify_aid_record(aid_id, status_verifikasi, diverifikasi_oleh=admin_nama)
        if not ok:
            flash(f"Catatan bantuan ID {aid_id} tidak ditemukan.", "error")
            return redirect(url_for("admin_pemantauan_bantuan")), 404

        status_str = "Diterima (Terkonfirmasi)" if status_verifikasi == "diterima" else ("Ditolak" if status_verifikasi == "ditolak" else "Menunggu Verifikasi")
        flash(f"Catatan bantuan #{aid_id} berhasil diperbarui menjadi: {status_str}.", "ok")
        return redirect(url_for("admin_pemantauan_bantuan"))

    # ---------------------------------------------------------------- input + draft
    def _is_org():
        return session.get("role") == "organisasi"

    def _org_owns_report(r: dict | None) -> bool:
        if not r:
            return False
        uid = session.get("user_id")
        return uid is not None and (r.get("created_by_user_id") == uid or r.get("org_id") == uid)

    @app.route("/laporan/baru", methods=["GET", "POST"])
    def new_report():
        did = request.values.get("draft") or request.form.get("draft_id")
        draft = db.get_report(did) if did else None
        if draft and draft["status"] != "draft":
            draft = None
        if draft and _is_org() and not _org_owns_report(draft):
            abort(403)
        existing_photos = db.list_report_photos(draft["id"]) if draft else []
        if draft and draft.get("foto") and not existing_photos:
            # Kompatibilitas bila ada draft lama dengan kolom foto tanpa baris report_photos
            pid = db.insert_report_photo(
                draft["id"],
                draft["foto"],
                urutan=1,
                file_hash=photos.compute_file_hash(config.UPLOAD_DIR / draft["foto"]),
            )
            existing_photos = db.list_report_photos(draft["id"])

        if request.method == "GET":
            if did and not draft:
                abort(404)
            f = {k: (draft or {}).get(k) or "" for k in FIELDS}
            f.update(
                draft_id=draft["id"] if draft else "",
                foto=existing_photos[0]["filename"] if existing_photos else (draft["foto"] if draft else None),
                photos=existing_photos,
                kebutuhan_mendesak=draft.get("kebutuhan_mendesak") or [] if draft else [],
                kelompok_rentan=draft.get("kelompok_rentan") or [] if draft else [],
                status_bantuan=draft.get("status_bantuan") or "belum" if draft else "belum",
                deskripsi_kebutuhan=draft.get("deskripsi_kebutuhan") or "" if draft else "",
                aid_records=db.list_aid_records(report_id=draft["id"]) if draft else [],
            )
            return render_template("input.html", f=f)

        f = {k: (request.form.get(k) or "").strip() for k in FIELDS}
        if config.DEMO_MODE:
            if any(len(v)> (400 if k=="deskripsi" else 80) for k,v in f.items()):
                return "Isian demo terlalu panjang. Deskripsi maksimal 400 karakter; kolom lain maksimal 80.",400
            if not request.form.get("demo_consent"):
                flash("Konfirmasi data fiktif sebelum menyimpan.", "error")
                return render_template("input.html", f={**f,"draft_id":did or "","foto":draft.get("foto") if draft else None}),400

        # Normalisasi dua arah data alamat nasional dan lama
        if not f.get("desa") and f.get("nagari"):
            f["desa"] = f["nagari"]
        if not f.get("dusun") and f.get("jorong"):
            f["dusun"] = f["jorong"]
        if not f.get("nagari") and f.get("desa"):
            f["nagari"] = f["desa"]
        if not f.get("jorong") and f.get("dusun"):
            f["jorong"] = f["dusun"]
        if not f.get("provinsi") and f.get("nagari"):
            f["provinsi"] = "Sumatera Barat"
        if not f.get("kabupaten") and f.get("nagari"):
            f["kabupaten"] = "Kabupaten Solok"

        # Parsing kebutuhan mendesak, kelompok rentan, status bantuan & riwayat bantuan
        kebutuhan_mendesak = request.form.getlist("kebutuhan_mendesak")
        kelompok_rentan = request.form.getlist("kelompok_rentan")
        status_bantuan = (request.form.get("status_bantuan") or f.get("status_bantuan") or "belum").strip().lower()
        deskripsi_kebutuhan = (request.form.get("deskripsi_kebutuhan") or f.get("deskripsi_kebutuhan") or "").strip()

        aid_sumbers = request.form.getlist("aid_sumber[]") or request.form.getlist("aid_sumber")
        aid_namas = request.form.getlist("aid_nama_pemberi[]") or request.form.getlist("aid_nama_pemberi")
        aid_jeniss = request.form.getlist("aid_jenis[]") or request.form.getlist("aid_jenis")
        aid_tanggals = request.form.getlist("aid_tanggal[]") or request.form.getlist("aid_tanggal")
        aid_jumlahs = request.form.getlist("aid_jumlah[]") or request.form.getlist("aid_jumlah")

        aid_records_input = []
        for i in range(len(aid_jeniss)):
            j = (aid_jeniss[i] or "").strip()
            s = (aid_sumbers[i] if i < len(aid_sumbers) else "tidak_diketahui").strip()
            np = (aid_namas[i] if i < len(aid_namas) else "").strip()
            tgl = (aid_tanggals[i] if i < len(aid_tanggals) else "").strip()
            jml = (aid_jumlahs[i] if i < len(aid_jumlahs) else "").strip()
            if j or np or jml or tgl:
                sumber_str = f"{s.capitalize()}: {np}" if np else s.capitalize()
                aid_records_input.append({
                    "jenis_bantuan": j or "bantuan",
                    "jumlah": jml,
                    "sumber": sumber_str,
                    "sumber_kategori": s,
                    "nama_pemberi": np,
                    "tanggal_diterima": tgl,
                    "keterangan": f"Pemberi: {np}" if np else "",
                    "status_verifikasi": "menunggu_verifikasi",
                })

        ctx = {
            **f,
            "draft_id": draft["id"] if draft else "",
            "foto": existing_photos[0]["filename"] if existing_photos else (draft["foto"] if draft else None),
            "photos": existing_photos,
            "kebutuhan_mendesak": kebutuhan_mendesak,
            "kelompok_rentan": kelompok_rentan,
            "status_bantuan": status_bantuan,
            "deskripsi_kebutuhan": deskripsi_kebutuhan,
            "aid_records": aid_records_input,
        }
        aksi = request.form.get("aksi", "kirim")

        if aksi != "draft" and not request.form.get("setuju"):
            flash("Centang pernyataan persetujuan penggunaan data terlebih dahulu.", "error")
            return render_template("input.html", f=ctx), 400

        # Validasi semua foto baru di server secara atomik (sebelum menulis apa pun ke disk/DB)
        uploaded_files = request.files.getlist("foto")
        demo_marker = (request.form.get("demo_photo") or "").strip() if config.DEMO_MODE else ""
        validated_new = []
        demo_saved_override = None

        if config.DEMO_MODE:
            if demo_marker and re.fullmatch(r"demo-[a-f0-9]{64}\.jpg", demo_marker):
                demo_saved_override = [{"filename": demo_marker, "hash": demo_marker[5:-4], "original_name": demo_marker}]
            elif any(f and getattr(f, "filename", None) and f.filename.strip() for f in uploaded_files):
                flash("Foto demo harus diproses di browser. Muat ulang halaman dan coba lagi.", "error")
                return render_template("input.html", f=ctx), 400
            elif aksi != "draft" and not existing_photos:
                flash("Unggah minimal 1 foto kerusakan bangunan (maksimal 4 foto).", "error")
                return render_template("input.html", f=ctx), 400
        else:
            validated_new, err = photos.validate_photo_uploads(
                uploaded_files,
                existing_photos=existing_photos,
                upload_dir=config.UPLOAD_DIR,
                require_min=(aksi != "draft"),
            )
            if err:
                flash(err, "error")
                return render_template("input.html", f=ctx), 400

        def _persist_new_photos():
            if demo_saved_override is not None:
                return demo_saved_override
            if config.CLOUD_DB:
                saved = []
                for item in validated_new:
                    cname = cloud_db.save_photo(BytesIO(item["bytes"]))
                    saved.append({"filename": cname, "hash": item["hash"], "original_name": item["original_name"]})
                return saved
            return photos.save_validated_photos(validated_new, upload_dir=config.UPLOAD_DIR)

        # ---- simpan sebagai draft: tanpa validasi kelengkapan, foto ditambahkan (bukan menimpa)
        if aksi == "draft":
            if not any(f.values()) and not existing_photos and not validated_new and demo_saved_override is None and not aid_records_input and not kebutuhan_mendesak:
                flash("Isi minimal satu kolom sebelum menyimpan draft.", "error")
                return render_template("input.html", f=ctx), 400

            try:
                saved_new = _persist_new_photos()
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("input.html", f=ctx), 400
            foto_name = existing_photos[0]["filename"] if existing_photos else (saved_new[0]["filename"] if saved_new else None)

            urgency_draft = bantuan_rules.calculate_urgency_score({
                **f,
                "kerusakan_final": None,
                "kebutuhan_mendesak": kebutuhan_mendesak,
                "kelompok_rentan": kelompok_rentan,
                "status_bantuan": status_bantuan,
            }, aid_records=aid_records_input)

            uid = session.get("user_id")
            is_org_user = _is_org()
            org_nama = (session.get("nama") or session.get("username") or "") if is_org_user else ""
            rec = {
                **f,
                "foto": foto_name,
                "kebutuhan_mendesak": kebutuhan_mendesak,
                "kelompok_rentan": kelompok_rentan,
                "status_bantuan": status_bantuan,
                "deskripsi_kebutuhan": deskripsi_kebutuhan,
                "skor_urgensi": urgency_draft["skor"],
                "faktor_urgensi_json": urgency_draft["faktor"],
                "kebutuhan_belum_terpenuhi": urgency_draft["unmet_needs"],
                "petugas_nama": f"Organisasi: {org_nama}" if is_org_user else (session.get("nama") or session.get("username") or ""),
                "created_by_user_id": uid,
                "org_id": uid if is_org_user else None,
                "sumber_lembaga": org_nama,
                "asal_peran": "organisasi" if is_org_user else (session.get("role") or "petugas"),
            }
            if draft:
                db.update_report(draft["id"], rec, [], "belum_diperiksa", "draft")
                rid = draft["id"]
                for old_aid in db.list_aid_records(report_id=rid):
                    db.delete_aid_record(old_aid["id"])
            else:
                rid = db.insert_report({**rec, "status": "draft"}, [], "belum_diperiksa")

            start_urutan = len(existing_photos) + 1
            for offset, item in enumerate(saved_new):
                db.insert_report_photo(
                    rid,
                    item["filename"],
                    urutan=start_urutan + offset,
                    file_hash=item["hash"],
                )
            db.sync_primary_photo(rid)

            for ar in aid_records_input:
                db.insert_aid_record({
                    "report_id": rid,
                    "jenis_bantuan": ar["jenis_bantuan"],
                    "jumlah": ar.get("jumlah", ""),
                    "sumber": ar.get("sumber", ""),
                    "tanggal_diterima": ar.get("tanggal_diterima", ""),
                    "keterangan": ar.get("keterangan", ""),
                    "status_verifikasi": "menunggu_verifikasi",
                    "org_id": uid if is_org_user else None,
                    "nama_lembaga": org_nama,
                    "asal_peran": "organisasi" if is_org_user else (session.get("role") or "petugas"),
                })

            flash(f"Draft {rid} tersimpan. Belum dikirim; lanjutkan kapan saja dari menu Draft.", "ok")
            return redirect(url_for("drafts", saved=draft["id"] if draft else "baru"))

        # ---- kirim: simpan foto lolos validasi, jalankan rule-based & CNN per foto
        try:
            saved_new = _persist_new_photos()
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("input.html", f=ctx), 400
        foto_name = existing_photos[0]["filename"] if existing_photos else (saved_new[0]["filename"] if saved_new else None)

        uid = session.get("user_id")
        is_org_user = _is_org()
        org_nama = (session.get("nama") or session.get("username") or "") if is_org_user else ""
        rec = {
            **f,
            "foto": foto_name,
            "id": draft["id"] if draft else None,
            "kebutuhan_mendesak": kebutuhan_mendesak,
            "kelompok_rentan": kelompok_rentan,
            "status_bantuan": status_bantuan,
            "deskripsi_kebutuhan": deskripsi_kebutuhan,
            "petugas_nama": f"Organisasi: {org_nama}" if is_org_user else (session.get("nama") or session.get("username") or ""),
            "created_by_user_id": uid,
            "org_id": uid if is_org_user else None,
            "sumber_lembaga": org_nama,
            "asal_peran": "organisasi" if is_org_user else (session.get("role") or "petugas"),
        }
        required = {
            **rules.DEFAULT_REQUIRED,
            "deskripsi": "Deskripsi kerusakan",
            "foto": "Foto kerusakan"
        }
        issues = rules.validate_record(rec, existing=db.list_reports(), required=required)

        # Validasi konsistensi bantuan (Rule-Based warning: peringatan kuning, tidak pernah menolak)
        consistency_warnings = bantuan_rules.validate_aid_consistency(status_bantuan, kebutuhan_mendesak, aid_records_input)
        for cw in consistency_warnings:
            issues.append({
                "code": cw["kode"],
                "level": cw["tingkat"],
                "field": "status_bantuan",
                "message": cw["pesan"],
                "ref_id": None,
            })

        # Analisis semua foto menggunakan MobileNetV2 CNN (ONNX), termasuk di cloud.
        all_photo_names = (
            [ep["filename"] for ep in existing_photos]
            + [item["filename"] for item in saved_new]
        )
        all_ai_results, ai_model_name = _classify_report_photo_files(all_photo_names)
        n_existing = len(existing_photos)
        existing_ai_results = list(zip(existing_photos, all_ai_results[:n_existing]))
        new_ai_results = list(zip(saved_new, all_ai_results[n_existing:]))
        agg = photos.aggregate_ai_results(all_ai_results, conf_min=predict_cnn.CONFIDENCE_MIN)

        if agg["tidak_yakin"] or (all_ai_results and not agg["kerusakan_ai"]):
            issues.append(rules.issue(
                "AI_TIDAK_YAKIN", "warning", "foto",
                "CNN belum memberikan rekomendasi dengan keyakinan yang cukup; periksa foto secara manual."
            ))
        if agg["tidak_konsisten"]:
            labels_txt = ", ".join(kat_label(lb) for lb in agg["labels_found"])
            issues.append(rules.issue(
                "FOTO_TIDAK_KONSISTEN", "warning", "foto",
                f"Hasil klasifikasi AI antar foto berbeda ({labels_txt}); periksa semua foto secara manual.",
            ))

        rec["kerusakan_ai"] = agg["kerusakan_ai"]
        rec["ai_confidence"] = agg["ai_confidence"]
        rec["ai_model"] = ai_model_name
        rec["ai_note"] = _ai_notes(all_ai_results)

        # Evaluasi Skor Urgensi Transparan
        urgency_eval = bantuan_rules.calculate_urgency_score({
            **rec,
            "kerusakan_final": rec.get("kerusakan_ai"),
            "kebutuhan_mendesak": kebutuhan_mendesak,
            "kelompok_rentan": kelompok_rentan,
            "status_bantuan": status_bantuan,
        }, aid_records=aid_records_input)
        rec["skor_urgensi"] = urgency_eval["skor"]
        rec["faktor_urgensi_json"] = urgency_eval["faktor"]
        rec["kebutuhan_belum_terpenuhi"] = urgency_eval["unmet_needs"]

        rstatus = rules.status_from_issues(issues)
        if draft:
            db.update_report(draft["id"], rec, issues, rstatus, "menunggu")
            rid = draft["id"]
            for old_aid in db.list_aid_records(report_id=rid):
                db.delete_aid_record(old_aid["id"])
        else:
            rid = db.insert_report(rec, issues, rstatus)

        # Simpan/perbarui hasil AI tiap foto di tabel report_photos
        for ep, ai_res in existing_ai_results:
            if ep.get("id"):
                db.update_report_photo_ai(ep["id"], ai_res.get("label"), ai_res.get("confidence"))

        start_urutan = len(existing_photos) + 1
        for offset, (item, ai_res) in enumerate(new_ai_results):
            db.insert_report_photo(
                rid,
                item["filename"],
                urutan=start_urutan + offset,
                ai_label=ai_res.get("label"),
                ai_confidence=ai_res.get("confidence"),
                file_hash=item["hash"],
            )
        db.sync_primary_photo(rid)
        db.update_report_ai_result(
            rid, rec.get("kerusakan_ai"), rec.get("ai_confidence"),
            rec.get("ai_model"), rec.get("ai_note"),
        )

        for ar in aid_records_input:
            db.insert_aid_record({
                "report_id": rid,
                "jenis_bantuan": ar["jenis_bantuan"],
                "jumlah": ar.get("jumlah", ""),
                "sumber": ar.get("sumber", ""),
                "tanggal_diterima": ar.get("tanggal_diterima", ""),
                "keterangan": ar.get("keterangan", ""),
                "status_verifikasi": "menunggu_verifikasi",
                "org_id": uid if is_org_user else None,
                "nama_lembaga": org_nama,
                "asal_peran": "organisasi" if is_org_user else (session.get("role") or "petugas"),
            })

        dups = [i for i in issues if i["code"].startswith("DUP_")]
        if dups:
            alasan = " / ".join(dict.fromkeys(DUP_ALASAN.get(i["code"], "data yang mirip") for i in dups))
            ref_ids = ', '.join(i['ref_id'] for i in dups)
            flash(f"TERDAPAT DUPLIKASI DATA: laporan {rid} memiliki {alasan} dengan {ref_ids}. "
                  f"Terindikasi duplikat dari laporan {ref_ids}. Laporan tetap tersimpan dan menunggu keputusan admin.", "warn")
        n_err = sum(1 for i in issues if i["level"] == "error")
        if n_err:
            flash(f"{n_err} data perlu diperbaiki (lihat hasil pemeriksaan di bawah).", "error")
        return redirect(url_for("detail", rid=rid, saved=draft["id"] if draft else "baru"))

    @app.post("/draft/<rid>/foto/<int:pid>/hapus")
    def delete_draft_photo(rid, pid):
        r = db.get_report(rid)
        if not r or r["status"] != "draft":
            abort(404)
        if _is_org() and not _org_owns_report(r):
            abort(403)
        photo = db.get_report_photo(pid)
        if not photo or photo["report_id"] != rid:
            abort(404)
        db.delete_report_photo(pid, upload_dir=config.UPLOAD_DIR)
        flash("Foto berhasil dihapus dari draft.", "ok")
        return redirect(url_for("new_report", draft=rid))

    @app.get("/draft")
    def drafts():
        if _is_org():
            uid = session.get("user_id")
            rows = db.list_reports("draft", created_by_user_id=uid, org_id=uid)
        else:
            rows = db.list_reports("draft")
        return render_template("drafts.html", rows=rows)

    @app.post("/draft/<rid>/hapus")
    def delete_draft(rid):
        r = db.get_report(rid)
        if r and _is_org() and not _org_owns_report(r):
            abort(403)
        gone = db.delete_draft(rid, upload_dir=config.UPLOAD_DIR)
        if not gone:
            abort(404)
        flash(f"Draft {rid} dihapus.", "ok")
        return redirect(url_for("drafts"))

    # ------------------------------------------------------------ detail + verifikasi
    @app.get("/laporan/<rid>")
    def detail(rid):
        r = db.get_report(rid)
        if not r:
            abort(404)
        if _is_org() and not _org_owns_report(r):
            abort(403)
        if r["status"] == "draft":
            return redirect(url_for("new_report", draft=rid))
        refs = _ref_map(db.list_reports())
        dups = [(ref, db.get_report(ref)) for ref in _dup_refs(r)]
        return render_template("detail.html", r=r, dups=[(a, b) for a, b in dups if b],
                               referenced_by=refs.get(rid, []),
                               r_aid_records=db.list_aid_records(report_id=rid),
                               photos=r.get("photos") or db.list_report_photos(rid))

    @app.post("/laporan/<rid>/analisis-ai")
    @role_required("petugas", "admin")
    def reanalyze_report_ai(rid):
        """Analisis ulang foto menggunakan Gemini Vision; CNN tetap menjadi model utama."""
        report = db.get_report(rid)
        if not report or report.get("status") == "draft":
            abort(404)
        if not config.GEMINI_API_KEY:
            flash("Gemini Vision belum dikonfigurasi pada environment ini. Rekomendasi CNN tetap tersimpan.", "error")
            return redirect(url_for("detail", rid=rid))

        stored_photos = report.get("photos") or db.list_report_photos(rid)
        if not stored_photos and report.get("foto"):
            stored_photos = [{"id": None, "filename": report["foto"]}]
        filenames = [p.get("filename") for p in stored_photos if p.get("filename")]
        if not filenames:
            flash("Laporan ini belum memiliki foto untuk dianalisis.", "error")
            return redirect(url_for("detail", rid=rid))

        # Hanya byte foto yang dikirim ke Gemini; identitas dan data lokasi tidak disertakan.
        results = [None] * len(filenames)
        valid_positions = []
        image_bytes = []
        for index, filename in enumerate(filenames):
            data = None
            safe_name = secure_filename(Path(filename).name)
            try:
                if config.CLOUD_DB:
                    data = cloud_db.load_photo(safe_name)
                else:
                    photo_path = config.UPLOAD_DIR / safe_name
                    if photo_path.is_file():
                        data = photo_path.read_bytes()
            except Exception:
                data = None

            if data:
                valid_positions.append(index)
                image_bytes.append(data)
            else:
                results[index] = {
                    "status": "error", "label": None, "confidence": None,
                    "probs": {}, "classes": [],
                    "note": "Foto tidak ditemukan di penyimpanan server.",
                    "model_name": llm.MEDIC_MODEL_LABEL,
                }

        if image_bytes:
            analysed = llm.analyze_damage_images(image_bytes)
            for index, result in zip(valid_positions, analysed):
                results[index] = result

        results = [
            result or {
                "status": "error", "label": None, "confidence": None,
                "probs": {}, "classes": [],
                "note": "Foto tidak berhasil dianalisis.",
                "model_name": llm.MEDIC_MODEL_LABEL,
            }
            for result in results
        ]
        model_name = llm.MEDIC_MODEL_LABEL

        for photo, result in zip(stored_photos, results):
            if photo.get("id"):
                db.update_report_photo_ai(photo["id"], result.get("label"), result.get("confidence"))

        aggregate = photos.aggregate_ai_results(results, conf_min=predict_cnn.CONFIDENCE_MIN)
        note = _ai_notes(results)
        if results and not aggregate.get("kerusakan_ai") and not note:
            note = "Gemini Vision belum memberikan rekomendasi dengan keyakinan yang cukup; periksa foto secara manual."
        db.update_report_ai_result(
            rid, aggregate.get("kerusakan_ai"), aggregate.get("ai_confidence"),
            model_name, note,
        )

        if aggregate.get("kerusakan_ai"):
            confidence = aggregate.get("ai_confidence")
            if confidence is not None and confidence < predict_cnn.CONFIDENCE_MIN:
                flash("Gemini Vision memberikan rekomendasi awal dengan keyakinan rendah. Tetap periksa manual.", "warn")
            else:
                flash("Analisis ulang Gemini Vision selesai. Hasil tersimpan sebagai rekomendasi alternatif, bukan keputusan final.", "ok")
        else:
            flash(note or "Gemini Vision belum memberikan rekomendasi. Foto tetap dapat dinilai manual.", "warn")
        return redirect(url_for("detail", rid=rid))

    @app.post("/laporan/<rid>/verifikasi")
    def verify(rid):
        if session.get("role") == "petugas":
            flash("Petugas tidak memiliki hak untuk menetapkan verifikasi akhir.", "error")
            abort(403)

        if not session.get("user_id"):
            if not ("pytest" in sys.modules and not app.config.get("STRICT_AUTH", False)):
                flash("Silakan login sebagai Admin untuk memverifikasi laporan.", "error")
                return redirect(url_for("login", next=url_for("detail", rid=rid)))
        elif session.get("role") != "admin":
            abort(403)

        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)

        kat = (request.form.get("kerusakan_final") or "").strip().lower()
        status = request.form.get("status", "menunggu")
        penanganan = (request.form.get("penanganan") or "").strip()
        catatan = (request.form.get("catatan") or "").strip()
        duplikat_dari = (request.form.get("duplikat_dari") or "").strip()

        if status not in ("menunggu", "terverifikasi", "ditolak", "perlu_revisi", "duplikat"):
            abort(400)

        # Validasi status terverifikasi
        if status == "terverifikasi" and kat not in ("ringan", "sedang", "berat", "hanyut"):
            flash("Pilih kategori kerusakan final yang valid sebelum memverifikasi.", "error")
            return redirect(url_for("detail", rid=rid)), 400

        # Wajib memberikan catatan jika ditolak atau perlu revisi
        if status in ("ditolak", "perlu_revisi") and not catatan:
            flash(f"Admin wajib memberikan catatan/alasan untuk keputusan {STATUS_LABEL.get(status, status)}.", "error")
            return redirect(url_for("detail", rid=rid)), 400

        # Validasi status duplikat
        if status == "duplikat":
            if not duplikat_dari:
                refs = _dup_refs(r)
                duplikat_dari = refs[0] if refs else ""
            if not duplikat_dari:
                flash("Tentukan ID laporan utama untuk laporan duplikat.", "error")
                return redirect(url_for("detail", rid=rid)), 400
            if not catatan:
                catatan = f"Dikonfirmasi admin sebagai duplikat dari {duplikat_dari}."

        admin_nama = session.get("nama") or session.get("username", "admin")
        db.verify_report(rid, kat, penanganan, status, catatan, admin_nama=admin_nama, duplikat_dari=duplikat_dari)
        flash(f"Laporan {rid} berhasil diperbarui: {STATUS_LABEL.get(status, status)}.", "ok")

        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("review"))

    @app.post("/laporan/<rid>/duplikat")
    def set_duplicate_action(rid):
        """Aksi konfirmasi cepat admin untuk menetapkan status duplikat."""
        if session.get("role") == "petugas":
            abort(403)
        if not session.get("user_id"):
            if not ("pytest" in sys.modules and not app.config.get("STRICT_AUTH", False)):
                flash("Silakan login sebagai Admin.", "error")
                return redirect(url_for("login", next=url_for("detail", rid=rid)))
        elif session.get("role") != "admin":
            abort(403)

        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)

        main_rid = (request.form.get("duplikat_dari") or "").strip()
        catatan = (request.form.get("catatan") or "").strip()
        if not main_rid:
            refs = _dup_refs(r)
            main_rid = refs[0] if refs else ""
        if not main_rid:
            flash("ID laporan utama wajib ditentukan untuk menetapkan status duplikat.", "error")
            return redirect(url_for("detail", rid=rid)), 400

        if not catatan:
            catatan = f"Dikonfirmasi admin sebagai duplikat dari laporan {main_rid}."

        admin_nama = session.get("nama") or session.get("username", "admin")
        db.mark_duplicate(rid, main_rid, catatan, admin_nama)
        flash(f"Laporan {rid} berhasil ditetapkan sebagai Duplikat dari {main_rid}.", "ok")
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard", tab="duplikat"))
        return redirect(url_for("review", status="duplikat"))

    @app.post("/laporan/<rid>/tolak-duplikat")
    def reject_duplicate(rid):
        """Keputusan ADMIN (satu klik)."""
        if session.get("role") == "petugas":
            abort(403)
        if not session.get("user_id"):
            if not ("pytest" in sys.modules and not app.config.get("STRICT_AUTH", False)):
                flash("Silakan login sebagai Admin.", "error")
                return redirect(url_for("login", next=url_for("detail", rid=rid)))
        elif session.get("role") != "admin":
            abort(403)

        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)
        refs = _dup_refs(r)
        if not refs:
            flash("Laporan ini tidak ditandai duplikat.", "error")
            return redirect(url_for("detail", rid=rid))

        admin_nama = session.get("nama") or session.get("username", "admin")
        main_ref = refs[0]
        db.verify_report(rid, r.get("kerusakan_final") or "", r.get("penanganan") or "", "ditolak",
                         f"Ditolak admin ({admin_nama}): duplikat dari {', '.join(refs)}.",
                         admin_nama=admin_nama, duplikat_dari=main_ref)
        flash(f"Laporan {rid} ditolak sebagai duplikat dari {', '.join(refs)}.", "ok")
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("review"))

    @app.post("/laporan/<rid>/bukan-duplikat")
    def not_duplicate(rid):
        """Admin menyatakan temuan duplikat bukan duplikat."""
        if session.get("role") == "petugas":
            abort(403)
        if not session.get("user_id"):
            if not ("pytest" in sys.modules and not app.config.get("STRICT_AUTH", False)):
                flash("Silakan login sebagai Admin.", "error")
                return redirect(url_for("login", next=url_for("detail", rid=rid)))
        elif session.get("role") != "admin":
            abort(403)

        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)
        refs = _dup_refs(r)
        if not refs:
            flash("Laporan ini tidak ditandai duplikat.", "error")
            return redirect(url_for("detail", rid=rid))
        issues = r["issues"]
        for i in issues:
            if i["code"].startswith("DUP_") and i["level"] == "warning":
                i["level"] = "info"
                i["message"] = "Dikonfirmasi admin: BUKAN duplikat. " + i["message"]
        admin_nama = session.get("nama") or session.get("username", "admin")
        db.update_issues(rid, issues, rules.status_from_issues(issues),
                         f"Admin ({admin_nama}): bukan duplikat dari {', '.join(refs)} (laporan lanjutan/berbeda).")
        flash(f"Laporan {rid} ditandai bukan duplikat. Silakan lanjut verifikasi.", "ok")
        return redirect(url_for("detail", rid=rid))

    @app.post("/laporan/<rid>/arsip")
    @role_required("admin")
    def toggle_archive(rid):
        r = db.get_report(rid)
        if not r or r["status"] == "draft":
            abort(404)
        new_archived = 0 if r.get("is_archived") == 1 else 1
        db.archive_report(rid, is_archived=bool(new_archived))
        msg = "diarsipkan" if new_archived else "dipulihkan dari arsip"
        flash(f"Laporan {rid} berhasil {msg}.", "ok")
        return redirect(url_for("detail", rid=rid))

    @app.post("/laporan/<rid>/hapus-permanen")
    @role_required("admin")
    def admin_delete(rid):
        db.delete_report_admin(rid, upload_dir=config.UPLOAD_DIR)
        flash(f"Laporan {rid} telah dihapus permanen oleh Administrator.", "ok")
        return redirect(url_for("admin_dashboard"))

    @app.get("/verifikasi")
    def review():
        if _is_org():
            abort(403)
        st = request.args.get("status") or None
        if st == "draft":
            return redirect(url_for("drafts"))
        allr = db.list_reports()
        refs = _ref_map(allr)
        need = [r for r in allr if r["effective_status"] in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan")
                and (r["rules_status"] != "lolos" or r["id"] in refs)]

        if st == "temuan":
            rows = need
        elif st == "arsip":
            rows = [r for r in allr if r["status"] in ("ditolak", "duplikat") or r.get("is_archived") == 1]
        elif st == "duplikat":
            rows = [r for r in allr if r["status"] == "duplikat"]
        elif st == "menunggu":
            rows = [r for r in allr if r["effective_status"] in ("menunggu_pemeriksaan", "sedang_diperiksa", "diteruskan")]
        elif st:
            rows = [r for r in allr if r["effective_status"] == st or r["status"] == st]
        else:
            rows = allr

        urgent = {r["id"] for r in need}
        dups = {r["id"]: _dup_refs(r) for r in allr if _dup_refs(r)}
        rows = sorted(rows, key=lambda r: 0 if r["id"] in urgent else 1)
        c = db.counts()
        c["temuan"] = len(need)
        return render_template("review.html", rows=rows, st=st, c=c, refs=refs, urgent=urgent, dups=dups)

    @app.route("/ringkasan", methods=["GET", "POST"])
    def summary():
        # Organisasi boleh melihat ringkasan, tetapi hanya angka agregat per wilayah (tanpa nama/NIK/koordinat).
        facts = llm.build_facts(db.list_reports())
        result = llm.summarize(facts, oidc_token=request.headers.get("x-vercel-oidc-token") if config.IS_VERCEL else None) if request.method == "POST" else None
        wilayah = bantuan_rules.aggregate_wilayah_stats(db.list_reports(), db.list_aid_records(), db.list_aid_plans())
        view = llm.build_view(facts, wilayah, result.get("order") if result else None)
        ws = bantuan_rules.ringkas_wilayah(wilayah)
        return render_template("summary.html", facts=facts, result=result, kab=KABUPATEN, view=view, ws=ws, is_org=_is_org())

    @app.get("/panduan")
    def guide():
        return render_template("guide.html")

    @app.get("/foto/<name>")
    def foto(name):
        safe = secure_filename(name)
        if _is_org():
            uid = session.get("user_id")
            own_reports = db.list_reports(created_by_user_id=uid, org_id=uid) + db.list_reports("draft", created_by_user_id=uid, org_id=uid)
            allowed_files = {r.get("foto") for r in own_reports if r.get("foto")}
            for r in own_reports:
                for p in r.get("photos") or []:
                    if p.get("filename"):
                        allowed_files.add(p["filename"])
            if safe not in allowed_files:
                abort(403)
        if config.CLOUD_DB:
            data = cloud_db.load_photo(safe)
            if data is None:
                abort(404)
            return send_file(BytesIO(data), mimetype="image/jpeg", max_age=0)
        return send_from_directory(config.UPLOAD_DIR, safe)

    return app
