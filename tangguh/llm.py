"""Verified aggregates -> Gemini JSON plan -> deterministic Indonesian summary."""
import base64
import json
import math
import os
import time
from collections import Counter
import requests
from . import config

KAT_LABEL={"ringan":"rusak ringan","sedang":"rusak sedang","berat":"rusak berat","hanyut":"hanyut/hilang"}

def build_facts(reports):
    rows=[r for r in reports if r.get("status")=="terverifikasi" and not r.get("is_archived") and not r.get("duplikat_dari")]
    cat, kec, desa, pen=Counter(),Counter(),{},Counter()
    for r in rows:
        k=str(r.get("kerusakan_final") or "").strip().lower()
        k=k if k in KAT_LABEL else "belum_ditetapkan"
        cat[k]+=1
        a=str(r.get("kecamatan") or "-"); b=str(r.get("desa") or r.get("nagari") or "-")
        scope=", ".join(str(r.get(x) or "-") for x in ("kabupaten","provinsi"))
        kec[f"{a}, {scope}"]+=1
        name=f"{b} ({a}, {scope})"
        d=desa.setdefault(name,{"jumlah":0,**dict.fromkeys(KAT_LABEL,0),"belum_ditetapkan":0})
        d["jumlah"]+=1; d[k]+=1
        pen[str(r.get("penanganan") or "belum ditetapkan")]+=1
    desa=dict(sorted(desa.items(),key=lambda x:(-x[1]["jumlah"],x[0])))
    top=next(iter(desa),None)
    return {"total_terverifikasi":len(rows),"per_kategori":{k:cat[k] for k in KAT_LABEL},"belum_ditetapkan":cat["belum_ditetapkan"],"per_kecamatan":dict(kec),"per_desa":desa,"per_nagari":desa,"penanganan":dict(pen),"wilayah_terbanyak":{"nama":top,"jumlah":desa[top]["jumlah"]} if top else None}

def _category_text(d):
    parts=[f"{d.get(k,0)} {label}" for k,label in KAT_LABEL.items() if d.get(k,0)]
    if d.get("belum_ditetapkan"): parts.append(f"{d['belum_ditetapkan']} kategori belum ditetapkan")
    return ", ".join(parts) or "tidak ada kategori tercatat"

def template_summary(f,order=None):
    if not f["total_terverifikasi"]: return "Belum ada laporan terverifikasi. Ringkasan tidak dapat disusun."
    names=list(f["per_desa"])[:15]
    if order is None: order=list(range(len(names)))
    cats={**f["per_kategori"],"belum_ditetapkan":f.get("belum_ditetapkan",0)}
    lines=[f"RINGKASAN UMUM: Terdapat {f['total_terverifikasi']} rumah dalam laporan terverifikasi ({_category_text(cats)})."]
    if f.get("wilayah_terbanyak"):
        w=f["wilayah_terbanyak"]; lines.append(f"Wilayah dengan laporan terbanyak: {w['nama']} ({w['jumlah']} laporan).")
    lines.append("KONDISI PER WILAYAH:")
    for i in order:
        name=names[i]; d=f["per_desa"][name]; lines.append(f"- {name}: {d['jumlah']} rumah ({_category_text(d)}).")
    if len(f["per_desa"])>len(names): lines.append(f"Ditampilkan {len(names)} dari {len(f['per_desa'])} wilayah.")
    if f["penanganan"]: lines.append("PENANGANAN: "+", ".join(f"{v} {k}" for k,v in f["penanganan"].items())+".")
    lines.append("CATATAN: Hanya data terverifikasi aktif. Ringkasan wajib ditinjau petugas sebelum penggunaan resmi.")
    return "\n".join(lines)

def _prompt(f):
    data=[{"id":i,"jumlah":d["jumlah"],**{k:d.get(k,0) for k in KAT_LABEL}} for i,d in enumerate(list(f["per_desa"].values())[:15])]
    return ('Urutkan ID wilayah untuk tinjauan petugas berdasarkan jumlah berat, sedang, dan total. Kembalikan hanya JSON {"order":[...]}, setiap ID tepat sekali. DATA: '+json.dumps(data)),len(data)

def _parse_plan(text,n):
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d: raise ValueError("duplicate key")
            d[k]=v
        return d
    if not isinstance(text,str) or len(text)>10000: raise ValueError("invalid size")
    x=json.loads(text,object_pairs_hook=unique)
    if type(x) is not dict or set(x)!={"order"} or type(x["order"]) is not list: raise ValueError("invalid schema")
    order=x["order"]
    if any(type(i) is not int for i in order) or sorted(order)!=list(range(n)): raise ValueError("invalid ids")
    return order

def summarize(facts,caller=None,oidc_token=None):
    fallback=template_summary(facts)
    def fail(note): return {"text":fallback,"source":"template","note":note,"order":None}
    if not facts["total_terverifikasi"]: return fail("Tanpa data terverifikasi.")
    prompt,n=_prompt(facts)
    try:
        if caller is not None: raw=caller(prompt)
        elif not config.GEMINI_API_KEY:
            token=(oidc_token or os.getenv("VERCEL_OIDC_TOKEN")) if os.getenv("TANGGUH_GATEWAY")=="1" else None
            if not token: return fail("API key belum tersedia; ringkasan template digunakan.")
            r=requests.post("https://ai-gateway.vercel.sh/v1/chat/completions",headers={"Authorization":"Bearer "+token},json={"model":"google/gemini-3.1-flash-lite","messages":[{"role":"user","content":prompt}],"temperature":0,"max_tokens":512,"response_format":{"type":"json_object"}},timeout=15)
            r.raise_for_status(); raw=r.json()["choices"][0]["message"]["content"]
        else:
            url=f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
            r=requests.post(url,headers={"x-goog-api-key":config.GEMINI_API_KEY},json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"temperature":0,"responseMimeType":"application/json","maxOutputTokens":512}},timeout=15)
            r.raise_for_status(); raw=r.json()["candidates"][0]["content"]["parts"][0]["text"]
        order=_parse_plan(raw,n)
    except requests.HTTPError as e:
        status=e.response.status_code if e.response is not None else "unknown"
        # Report status only; never expose upstream response, auth header, token or prompt.
        return fail(f"Gemini API HTTP {status}; ringkasan template digunakan.")
    except Exception as e: return fail(f"Rencana Gemini gagal atau tidak valid ({type(e).__name__}); ringkasan template digunakan.")
    return {"text":template_summary(facts,order),"order":order,"source":"gemini","note":"Gemini menyusun urutan wilayah; fakta dirender dari database. Wajib tinjauan petugas."}


def build_view(facts, wilayah_stats=None, order=None):
    """Data siap tampil untuk halaman Ringkasan (hanya angka agregat, tanpa data pribadi)."""
    stats = {}
    for w in (wilayah_stats or []):
        stats[(str(w.get("desa","")).strip().lower(), str(w.get("kecamatan","")).strip().lower())] = w
    names = list(facts["per_desa"])
    rank = {}
    if order:
        for pos, idx in enumerate(order):
            if idx < len(names): rank[idx] = pos + 1
    merged = {}  # wilayah yang sama dengan huruf besar/kecil berbeda digabung jadi satu baris
    for i, name in enumerate(names):
        d = facts["per_desa"][name]
        desa, _, rest = name.partition(" (")
        kec = rest.rstrip(")").split(",")[0].strip()
        key = (desa.strip().lower(), kec.lower())
        m = merged.setdefault(key, {"desa": desa.title() if desa.isupper() else desa, "kec": kec.title() if kec.isupper() else kec,
                                    "d": {"jumlah": 0, **dict.fromkeys(KAT_LABEL, 0), "belum_ditetapkan": 0}, "rank": None})
        for k in m["d"]: m["d"][k] += d.get(k, 0)
        if rank.get(i) and (m["rank"] is None or rank[i] < m["rank"]): m["rank"] = rank[i]
    rows = []
    for key, m in merged.items():
        d = m["d"]; cov = stats.get(key)
        total = max(d["jumlah"], 1)
        segs = [(k, d.get(k, 0)) for k in KAT_LABEL] + [("none", d.get("belum_ditetapkan", 0))]
        rows.append({
            "desa": m["desa"], "kecamatan": m["kec"], "jumlah": d["jumlah"], "rank": m["rank"],
            "segs": [{"k": k, "n": n, "pct": round(n * 100 / total, 1), "label": KAT_LABEL.get(k, "belum ditetapkan")} for k, n in segs if n],
            "berat_hanyut": d.get("berat", 0) + d.get("hanyut", 0),
            "bantuan": cov["status_wilayah_label"] if cov else None,
            "bantuan_badge": cov["status_wilayah_badge"] if cov else "",
            "bantuan_status": cov["status_wilayah"] if cov else "",
            "mendesak": cov["mendesak_belum_dibantu"] if cov else 0,
        })
    rows.sort(key=lambda r: (-r["jumlah"], r["desa"]))
    if order:
        rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0))
    cats = facts["per_kategori"]
    total = max(facts["total_terverifikasi"], 1)
    top_kat = max(cats, key=lambda k: cats[k]) if facts["total_terverifikasi"] else None
    belum = [r for r in rows if r["bantuan_status"] == "perlu_dibantu"]
    sorot = []
    if facts.get("wilayah_terbanyak"):
        w = facts["wilayah_terbanyak"]; sorot.append(("Wilayah terbanyak laporan", f"{w['nama'].partition(' (')[0]} ({w['jumlah']} rumah)"))
    if top_kat and cats[top_kat]:
        sorot.append(("Kerusakan paling banyak", f"{KAT_LABEL[top_kat].capitalize()} ({cats[top_kat]} rumah, {round(cats[top_kat]*100/total)}%)"))
    if wilayah_stats is not None:
        sorot.append(("Wilayah belum dibantu", f"{len(belum)} wilayah belum menerima bantuan terkonfirmasi" if belum else "Semua wilayah sudah menerima bantuan"))
    return {"rows": rows, "sorot": sorot, "kat": [{"k": k, "label": KAT_LABEL[k], "n": cats[k], "pct": round(cats[k]*100/total, 1)} for k in KAT_LABEL]}


# --- Gemini Vision: rekomendasi visual awal, bukan keputusan final.
MEDIC_MODEL_LABEL = "Gemini Vision · referensi severity MEDIC"
MEDIC_TO_TANGGUH = {"mild": "sedang", "severe": "berat"}


def _vision_failure(note):
    return {
        "status": "error", "label": None, "confidence": None,
        "probs": {}, "classes": list(MEDIC_TO_TANGGUH.values()),
        "model_name": MEDIC_MODEL_LABEL, "note": note,
    }


def _normalise_vision_result(payload):
    if not isinstance(payload, dict):
        raise ValueError("Hasil visual bukan objek JSON.")

    severity = str(payload.get("damage_severity", "")).strip().lower()
    allowed = {"little_or_none", "mild", "severe", "uncertain", "not_applicable"}
    if severity not in allowed:
        raise ValueError("Label severity visual tidak dikenal.")

    relevant = payload.get("relevant_structure_visible")
    if type(relevant) is not bool:
        raise ValueError("Status relevansi visual tidak valid.")

    confidence = payload.get("confidence")
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence)) or not 0 <= float(confidence) <= 1):
        raise ValueError("Skor keyakinan visual tidak valid.")
    confidence = float(confidence)

    evidence = payload.get("visual_evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    evidence = [
        "".join(ch for ch in item.strip() if ch.isprintable())[:140]
        for item in evidence if isinstance(item, str) and item.strip()
    ][:3]

    raw_note = payload.get("note")
    note = raw_note.strip() if isinstance(raw_note, str) else ""

    if not relevant or severity in {"little_or_none", "uncertain", "not_applicable"}:
        if not note:
            note = (
                "Foto belum memberikan bukti kerusakan bangunan/infrastruktur yang cukup jelas; "
                "perlu pemeriksaan manual."
            )
        if severity == "little_or_none":
            note += (
                " Label MEDIC little_or_none tidak otomatis disamakan dengan Rusak Ringan."
            )
        if evidence:
            note += " Bukti visual: " + "; ".join(evidence)
        return {
            "status": "tidak_yakin", "label": None, "confidence": confidence,
            "probs": {}, "classes": list(MEDIC_TO_TANGGUH.values()),
            "model_name": MEDIC_MODEL_LABEL, "note": note[:650],
        }

    label = MEDIC_TO_TANGGUH[severity]
    if severity == "mild":
        mapping = "MEDIC mild dipetakan secara perkiraan ke rekomendasi Rusak Sedang"
    else:
        mapping = "MEDIC severe dipetakan secara perkiraan ke rekomendasi Rusak Berat"
    note_parts = [
        mapping + "; pemetaan MEDIC bukan standar penilaian resmi Indonesia."
    ]
    if evidence:
        note_parts.append("Bukti visual: " + "; ".join(evidence))
    if note:
        note_parts.append(note)
    note_parts.append("Keputusan akhir tetap ditetapkan oleh petugas/admin.")
    status = "ok" if confidence >= 0.60 else "tidak_yakin"
    if status == "tidak_yakin":
        note_parts.append("Keyakinan estimatif di bawah 60%; wajib diperiksa manual.")

    return {
        "status": status, "label": label, "confidence": confidence,
        "probs": {}, "classes": list(MEDIC_TO_TANGGUH.values()),
        "model_name": MEDIC_MODEL_LABEL, "note": " ".join(note_parts)[:650],
    }


def _vision_error_note(response):
    status = response.status_code if response is not None else None
    if status == 401:
        return "Autentikasi Gemini gagal (HTTP 401). Periksa konfigurasi API Key Production."
    if status == 403:
        return "Akses Gemini ditolak (HTTP 403). Periksa status API Key, izin model, dan pembatasan API."
    if status == 429:
        return "Kuota atau batas permintaan Gemini tercapai (HTTP 429). Coba lagi setelah jeda."
    if status == 503:
        return "Gemini sedang sibuk atau kapasitas model tidak tersedia (HTTP 503). Coba analisis ulang."
    if status in (500, 502, 504):
        return f"Layanan Gemini mengalami gangguan sementara (HTTP {status}). Coba analisis ulang."
    return f"Analisis Gemini gagal diproses (HTTP {status or 'unknown'}). Foto tetap dapat diperiksa manual."


def analyze_damage_images(image_bytes_list):
    """Analisis 1–4 foto sekaligus; hanya byte foto yang dikirim, tanpa identitas/lokasi."""
    images = list(image_bytes_list or [])
    if not images:
        return []
    if len(images) > 4:
        return [_vision_failure("Maksimal empat foto dapat dianalisis dalam satu laporan.") for _ in images]
    if not config.GEMINI_API_KEY:
        return [{
            "status": "model_tidak_tersedia", "label": None, "confidence": None,
            "probs": {}, "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": "GEMINI_API_KEY belum tersedia pada environment server.",
        } for _ in images]

    for data in images:
        if not isinstance(data, (bytes, bytearray)) or not data:
            return [_vision_failure("Foto tidak dapat dibaca untuk analisis visual.") for _ in images]
        if len(data) > 3 * 1024 * 1024:
            return [_vision_failure("Foto melebihi batas aman analisis visual (3 MB).") for _ in images]

    prompt = (
        "Anda membantu asesmen visual pascabencana. Nilai hanya kerusakan yang benar-benar tampak "
        "pada bangunan atau infrastruktur permanen. Jangan mengarang kerusakan. Untuk setiap foto "
        "yang ditandai FOTO 1, FOTO 2, dan seterusnya, kembalikan satu hasil sesuai urutan. "
        "Gunakan taksonomi severity MEDIC: little_or_none, mild, severe, uncertain, not_applicable. "
        "Jika foto bukan bangunan/infrastruktur, tidak relevan, kabur, atau bukti tidak cukup, "
        "gunakan not_applicable atau uncertain serta relevant_structure_visible=false. "
        "Kembalikan JSON saja dengan skema: "
        '{"results":[{"index":0,"damage_severity":"little_or_none|mild|severe|uncertain|not_applicable",'
        '"relevant_structure_visible":true,"confidence":0.0,'
        '"visual_evidence":["bukti visual singkat"],"note":"catatan singkat"}]}. '
        "Jumlah hasil harus sama dengan jumlah foto dan index harus berurutan mulai dari 0. "
        "Confidence adalah estimasi model, bukan probabilitas terkalibrasi. Nilai foto saja; "
        "jangan meminta atau menyimpulkan identitas maupun lokasi."
    )

    parts = [{"text": prompt}]
    for index, data in enumerate(images):
        parts.append({"text": f"FOTO {index + 1}"})
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(bytes(data)).decode("ascii"),
            }
        })

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{config.GEMINI_MODEL}:generateContent"
    )
    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "maxOutputTokens": 1200,
        },
    }

    response = None
    for attempt in range(3):
        try:
            response = requests.post(
                url,
                headers={"x-goog-api-key": config.GEMINI_API_KEY},
                json=body,
                timeout=24,
            )
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.6 * (attempt + 1))
                continue
            response.raise_for_status()
            raw = response.json()["candidates"][0]["content"]["parts"][0]["text"]
            if not isinstance(raw, str) or len(raw) > 12000:
                raise ValueError("Respons Gemini tidak valid atau terlalu besar.")
            payload = json.loads(raw.strip())
            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list) or len(results) != len(images):
                raise ValueError("Jumlah hasil Gemini tidak sesuai jumlah foto.")
            output = []
            for index, item in enumerate(results):
                if not isinstance(item, dict) or item.get("index") != index:
                    raise ValueError("Urutan hasil Gemini tidak sesuai.")
                output.append(_normalise_vision_result(item))
            return output
        except requests.HTTPError:
            if response is not None and response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(0.6 * (attempt + 1))
                continue
            note = _vision_error_note(response)
            return [_vision_failure(note) for _ in images]
        except requests.RequestException:
            if attempt < 2:
                time.sleep(0.6 * (attempt + 1))
                continue
            return [_vision_failure("Koneksi ke Gemini gagal. Coba analisis ulang.") for _ in images]
        except Exception as exc:
            return [_vision_failure(
                f"Respons Gemini tidak dapat diproses ({type(exc).__name__}). Foto tetap dapat diperiksa manual."
            ) for _ in images]

    return [_vision_failure(_vision_error_note(response)) for _ in images]


def analyze_damage_image(image_bytes, mime_type="image/jpeg"):
    """Kompatibilitas untuk pemanggilan satu foto."""
    return analyze_damage_images([image_bytes])[0]
