"""Koordinasi bantuan per kejadian, wilayah lengkap, jenis barang dan satuan.
Laporan donor dicatat oleh petugas; hanya admin menetapkan kebutuhan dan status.
Tidak ada pengiriman atau pengalihan bantuan otomatis.
"""
from datetime import datetime, timezone
import uuid
from . import db, config, rules

ITEMS={"beras":"kg","air_minum":"liter","makanan_siap_saji":"paket","selimut":"buah","hygiene_kit":"paket","terpal":"lembar"}
SOURCES={"komunitas":"Komunitas/relawan","organisasi":"LSM/organisasi sosial","perusahaan":"Perusahaan/CSR","perorangan":"Donatur perorangan","pemerintah":"Pemerintah"}
SCHEMA="""
CREATE TABLE IF NOT EXISTS aid_needs (
 id TEXT PRIMARY KEY, incident TEXT NOT NULL, provinsi TEXT NOT NULL,
 kabupaten TEXT NOT NULL, kecamatan TEXT NOT NULL, desa TEXT NOT NULL,
 item TEXT NOT NULL, unit TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0),
 scope_key TEXT NOT NULL UNIQUE, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS aid_deliveries (
 id TEXT PRIMARY KEY, need_id TEXT NOT NULL REFERENCES aid_needs(id),
 source_type TEXT NOT NULL, donor TEXT NOT NULL, reference TEXT NOT NULL,
 unique_key TEXT NOT NULL UNIQUE, quantity INTEGER NOT NULL CHECK(quantity>0),
 kind TEXT NOT NULL CHECK(kind IN ('rencana','realisasi')),
 status TEXT NOT NULL CHECK(status IN ('menunggu','disetujui','diterima','ditolak')),
 created_by TEXT NOT NULL, created_at TEXT NOT NULL, reviewer TEXT, reviewed_at TEXT, note TEXT
);
"""
def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def _text(value, label, limit=60):
    value=str(value or "").strip()
    if not value or len(value)>limit: raise ValueError(f"{label}: isi 1–{limit} karakter.")
    return value
def _qty(value):
    s=str(value or "").strip()
    if not s.isascii() or not s.isdigit() or len(s)>7: raise ValueError("Jumlah harus bilangan bulat positif.")
    n=int(s)
    if not 1<=n<=1000000: raise ValueError("Jumlah harus 1–1.000.000.")
    return n
def _key(values):
    import hashlib, json
    return hashlib.sha256(json.dumps([rules.norm_text(v) for v in values],ensure_ascii=False).encode()).hexdigest()
def _begin(con):
    if not config.CLOUD_DB: con.execute("BEGIN IMMEDIATE")
def _need(con,nid,lock=False):
    row=con.execute("SELECT * FROM aid_needs WHERE id=?"+(" FOR UPDATE" if lock and config.CLOUD_DB else ""), (nid,)).fetchone()
    if not row: raise ValueError("Kebutuhan tidak ditemukan.")
    return dict(row)
def _ship(con,nid):
    return [dict(r) for r in con.execute("SELECT * FROM aid_deliveries WHERE need_id=? ORDER BY created_at,id",(nid,)).fetchall()]
def balance(need, shipments):
    sums={s:0 for s in ("menunggu","disetujui","diterima","ditolak")}
    for d in shipments: sums[d["status"]]+=d["quantity"]
    target=need["quantity"]; received=sums["diterima"]; committed=sums["disetujui"]
    remaining=max(0,target-received-committed); actual_gap=max(0,target-received)
    excess=max(0,received+committed-target); projected=max(0,received+committed+sums["menunggu"]-target)
    if received>target: state="KELEBIHAN_DITERIMA"
    elif excess: state="POTENSI_KELEBIHAN"
    elif received==target: state="TERPENUHI"
    elif remaining==0: state="KOMITMEN_CUKUP"
    else: state="KEKURANGAN"
    return dict(target=target,received=received,committed=committed,pending=sums["menunggu"],remaining=remaining,actual_gap=actual_gap,excess=excess,projected_excess=projected,state=state)
def create_need(form, actor):
    scope=[_text(form.get(k),k) for k in ("incident","provinsi","kabupaten","kecamatan","desa")]
    item=form.get("item")
    if item not in ITEMS: raise ValueError("Jenis bantuan tidak didukung.")
    qty=_qty(form.get("quantity"))
    key=_key(scope+[item])
    with db.connect() as con:
        _begin(con)
        if con.execute("SELECT id FROM aid_needs WHERE scope_key=?",(key,)).fetchone(): raise ValueError("Kebutuhan untuk kejadian, wilayah dan jenis ini sudah ada.")
        if config.DEMO_MODE and len(con.execute("SELECT id FROM aid_needs WHERE id NOT LIKE 'DEMO-%'").fetchall())>=2: raise ValueError("Maksimal dua kebutuhan tambahan di demo.")
        nid="NEED-"+uuid.uuid4().hex[:12]
        con.execute("INSERT INTO aid_needs (id,incident,provinsi,kabupaten,kecamatan,desa,item,unit,quantity,scope_key,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(nid,*scope,item,ITEMS[item],qty,key,actor,now()))
    return nid
def submit(form,actor):
    nid=_text(form.get("need_id"),"Kebutuhan")
    donor=_text(form.get("donor"),"Nama organisasi/donatur fiktif atau organisasi")
    ref=_text(form.get("reference"),"Referensi penyaluran")
    src=form.get("source_type"); kind=form.get("kind")
    if src not in SOURCES or kind not in ("rencana","realisasi"): raise ValueError("Pilih sumber dan jenis laporan yang valid.")
    qty=_qty(form.get("quantity")); key=_key([nid,donor,ref])
    with db.connect() as con:
        _begin(con)
        need=_need(con,nid,True)
        if con.execute("SELECT id FROM aid_deliveries WHERE unique_key=?",(key,)).fetchone(): raise ValueError("Referensi donor untuk kebutuhan ini sudah tercatat. Periksa laporan yang ada; jangan hitung dua kali.")
        if config.DEMO_MODE and len(con.execute("SELECT id FROM aid_deliveries WHERE id NOT LIKE 'DEMO-%'").fetchall())>=4: raise ValueError("Maksimal empat laporan bantuan tambahan di demo.")
        did="AID-"+uuid.uuid4().hex[:12]
        con.execute("INSERT INTO aid_deliveries (id,need_id,source_type,donor,reference,unique_key,quantity,kind,status,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",(did,nid,src,donor,ref,key,qty,kind,"menunggu",actor,now()))
        result=balance(need,_ship(con,nid))
    return did,result
def review(did,action,actor,note="",ack=False):
    note=str(note or "").strip()
    if len(note)>160: raise ValueError("Catatan maksimal 160 karakter.")
    with db.connect() as con:
        _begin(con)
        row=con.execute("SELECT * FROM aid_deliveries WHERE id=?",(did,)).fetchone()
        if not row: raise ValueError("Laporan bantuan tidak ditemukan.")
        need=_need(con,row["need_id"],True)
        d=dict(con.execute("SELECT * FROM aid_deliveries WHERE id=?",(did,)).fetchone())
        old=d["status"]
        if old=="menunggu" and action=="setujui": new="disetujui" if d["kind"]=="rencana" else "diterima"
        elif old=="disetujui" and action=="terima": new="diterima"
        elif old in ("menunggu","disetujui") and action=="tolak":
            if not note: raise ValueError("Alasan penolakan/pembatalan wajib diisi.")
            new="ditolak"
        else: raise ValueError("Transisi status tidak sah atau laporan sudah diproses.")
        if new in ("diterima","disetujui") and (not ack or not note):
            raise ValueError("Centang konfirmasi pemeriksaan dan isi catatan bukti sebelum memverifikasi.")
        other=[x for x in _ship(con,need["id"]) if x["id"]!=did]
        before=balance(need,other)
        if new in ("diterima","disetujui") and old=="menunggu" and d["quantity"]>before["remaining"]:
            if not ack or not note: raise ValueError("Peringatan overload: jumlah melebihi sisa kebutuhan. Tinjau wilayah lain; jika tetap disetujui, centang konfirmasi dan tulis alasan.")
        con.execute("UPDATE aid_deliveries SET status=?,reviewer=?,reviewed_at=?,note=? WHERE id=? AND status=?",(new,actor,now(),note,did,old))
    return new
def list_board():
    with db.connect() as con:
        needs=[dict(r) for r in con.execute("SELECT * FROM aid_needs ORDER BY incident,provinsi,kabupaten,kecamatan,desa,item").fetchall()]
        for n in needs:
            n["shipments"]=_ship(con,n["id"])
            n.update(balance(n,n["shipments"]))
        for n in needs:
            n["alternatives"]=[x for x in needs if x["id"]!=n["id"] and rules.norm_text(x["incident"])==rules.norm_text(n["incident"]) and x["item"]==n["item"] and x["unit"]==n["unit"] and x["remaining"]>0]
            n["alternatives"]=[{"desa":x["desa"],"kecamatan":x["kecamatan"],"kabupaten":x["kabupaten"],"provinsi":x["provinsi"],"remaining":x["remaining"]} for x in n["alternatives"]]
    return needs
def summary_lines(board):
    if not board: return "Belum ada kebutuhan bantuan terverifikasi admin."
    lines=["BANTUAN (per kejadian/wilayah/jenis/satuan; hanya status terverifikasi dihitung):"]
    for n in board[:15]:
        lines.append(f"- {n['incident']} | {n['desa']}, {n['kecamatan']}, {n['kabupaten']}, {n['provinsi']} | {n['item']}: kebutuhan {n['target']} {n['unit']}; diterima {n['received']}; komitmen {n['committed']}; menunggu verifikasi {n['pending']}; sisa belum teralokasi {n['remaining']}; potensi kelebihan {n['projected_excess']}; {n['state']}.")
    if len(board)>15: lines.append(f"Ditampilkan 15 dari {len(board)} kebutuhan.")
    lines.append("Tidak ada penyaluran otomatis. Admin memeriksa bukti penerimaan dan mengoordinasikan usulan alokasi.")
    return "\n".join(lines)
def seed_demo(con):
    for i,area in enumerate(("Desa Contoh A","Desa Contoh B"),1):
        scope=["Galodo Demo","Sumatera Barat","Kabupaten Solok",f"Wilayah Contoh {'A' if i==1 else 'B'}",area]
        nid=f"DEMO-NEED-{i}"
        con.execute("INSERT OR IGNORE INTO aid_needs (id,incident,provinsi,kabupaten,kecamatan,desa,item,unit,quantity,scope_key,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(nid,*scope,"beras","kg",100,_key(scope+["beras"]),"demo", "2026-11-24"))
        for j,qty,st,kind in ([(1,80,"diterima","realisasi"),(2,40,"menunggu","rencana")] if i==1 else [(1,25,"diterima","realisasi")]):
            did=f"DEMO-AID-{i}-{j}"; donor=f"Komunitas Fiktif {i}-{j}";ref=f"SIM-{i}-{j}"
            con.execute("INSERT OR IGNORE INTO aid_deliveries (id,need_id,source_type,donor,reference,unique_key,quantity,kind,status,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",(did,nid,"komunitas",donor,ref,_key([nid,donor,ref]),qty,kind,st,"demo","2026-11-24"))
