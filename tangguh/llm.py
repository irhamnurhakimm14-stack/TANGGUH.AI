"""Verified aggregates -> Gemini JSON plan -> deterministic Indonesian summary."""
import json
import math
import os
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
    def fail(note): return {"text":fallback,"source":"template","note":note}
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
        # Never expose upstream response bodies, authorization headers, tokens, or prompts.
        note = _safe_ai_http_error_note(e.response, service="Vercel AI Gateway" if not config.GEMINI_API_KEY else "Gemini API")
        return fail(note + " Ringkasan berbasis template tetap digunakan.")
    except Exception as e: return fail(f"Rencana Gemini gagal atau tidak valid ({type(e).__name__}); ringkasan template digunakan.")
    return {"text":template_summary(facts,order),"source":"gemini","note":"Gemini menyusun urutan wilayah; fakta dirender dari database. Wajib tinjauan petugas."}


# --- Analisis foto berbasis multimodal (Gemini Vision) ---
# Taksonomi severity MEDIC dipakai sebagai referensi visual, bukan klaim bahwa
# model Gemini telah di-fine-tune menggunakan arsip foto ZIP milik pengguna.

import base64


MEDIC_TO_TANGGUH = {
    "mild": "sedang",
    "severe": "berat",
}
MEDIC_MODEL_LABEL = "Gemini Vision · referensi severity MEDIC"


def _safe_ai_http_error_note(response, service="layanan AI"):
    """Petakan error HTTP menjadi pesan aman tanpa menampilkan body/header rahasia."""
    status = getattr(response, "status_code", None)
    payload = {}
    try:
        value = response.json()
        if isinstance(value, dict):
            payload = value.get("error", value)
            if not isinstance(payload, dict):
                payload = {"message": str(payload)}
    except Exception:
        payload = {}

    code = " ".join(str(payload.get(k, "")) for k in ("code", "type", "status", "message")).lower()
    if ("customer_verification_required" in code
            or "add a credit card" in code
            or "valid payment method" in code):
        return (
            "Vercel AI Gateway memerlukan verifikasi pembayaran sebelum kredit AI gratis dapat digunakan. "
            "Admin tim perlu menambahkan metode pembayaran di Vercel → AI Gateway. "
            "Setelah itu, coba analisis foto kembali."
        )
    if status == 403:
        return (
            f"Akses {service} ditolak (HTTP 403). Periksa aktivasi AI Gateway, izin project, "
            "dan verifikasi billing/metode pembayaran tim Vercel. Foto tetap dapat diperiksa manual."
        )
    if status == 401:
        return (
            f"Autentikasi {service} gagal (HTTP 401). Periksa token OIDC atau API key pada konfigurasi server. "
            "Foto tetap dapat diperiksa manual."
        )
    return f"{service.capitalize()} gagal diproses (HTTP {status or 'unknown'}). Foto tetap dapat diperiksa manual."



def normalise_medic_severity(payload):
    """Validasi output terstruktur model dan petakan kelas MEDIC secara eksplisit."""
    if not isinstance(payload, dict):
        raise ValueError("Respons model bukan objek JSON.")

    severity = str(payload.get("damage_severity", "")).strip().lower()
    allowed = {"little_or_none", "mild", "severe", "uncertain", "not_applicable"}
    if severity not in allowed:
        raise ValueError("Label severity tidak dikenal.")

    relevant = payload.get("relevant_structure_visible")
    if type(relevant) is not bool:
        raise ValueError("Status relevansi visual tidak valid.")

    confidence = payload.get("confidence")
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence)) or not 0.0 <= float(confidence) <= 1.0):
        raise ValueError("Skor keyakinan harus berupa angka finite antara 0 dan 1.")
    confidence = float(confidence)

    evidence = payload.get("visual_evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    evidence = [
        "".join(ch for ch in item.strip() if ch.isprintable())[:160]
        for item in evidence if isinstance(item, str) and item.strip()
    ][:3]

    if not relevant or severity in {"little_or_none", "uncertain", "not_applicable"}:
        if severity == "little_or_none":
            raw_note = payload.get("note")
            note = raw_note.strip() if isinstance(raw_note, str) and raw_note.strip() else (
                "MEDIC menunjukkan sedikit atau tidak ada kerusakan. Kelas ini tidak otomatis disamakan dengan Rusak Ringan; perlu verifikasi manual."
            )
            if "tidak otomatis disamakan" not in note.lower():
                note += " Label MEDIC little_or_none tidak otomatis disamakan dengan Rusak Ringan; perlu verifikasi manual."
        else:
            raw_note = payload.get("note")
            note = raw_note.strip() if isinstance(raw_note, str) and raw_note.strip() else (
                "Foto belum memperlihatkan kerusakan bangunan/infrastruktur secara cukup jelas; perlu pemeriksaan manual."
            )
        if evidence:
            note += " Bukti visual: " + "; ".join(evidence)
        return {
            "status": "tidak_yakin",
            "label": None,
            "confidence": confidence,
            "probs": {},
            "classes": list(MEDIC_TO_TANGGUH.values()),
            "model_name": MEDIC_MODEL_LABEL,
            "note": note[:700],
        }

    label = MEDIC_TO_TANGGUH[severity]
    severity_text = {
        "mild": "MEDIC: kerusakan ringan",
        "severe": "MEDIC: kerusakan berat",
    }[severity]
    mapping_note = {
        "mild": "dipetakan secara perkiraan ke rekomendasi Rusak Sedang",
        "severe": "dipetakan secara perkiraan ke rekomendasi Rusak Berat",
    }[severity]
    note = f"{severity_text}; {mapping_note}. Pemetaan MEDIC tidak identik dengan standar penilaian resmi Indonesia."
    if evidence:
        note += " Bukti visual: " + "; ".join(evidence)
    note += " Keputusan akhir tetap pada petugas/admin."
    status = "ok" if confidence >= 0.60 else "tidak_yakin"
    if status == "tidak_yakin":
        note += " Skor keyakinan estimatif di bawah 60%; wajib diperiksa manual."

    return {
        "status": status,
        "label": label,
        "confidence": confidence,
        "probs": {},
        "classes": list(MEDIC_TO_TANGGUH.values()),
        "model_name": MEDIC_MODEL_LABEL,
        "note": note[:700],
    }


def _parse_model_json(raw):
    """Terima hanya satu objek JSON valid; tolak key duplikat dan konstanta non-finite."""
    if not isinstance(raw, str) or len(raw) > 12000:
        raise ValueError("Konten respons AI tidak valid atau terlalu besar.")
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3].strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Key JSON duplikat.")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("Konstanta JSON non-finite tidak diizinkan.")

    payload = json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    if type(payload) is not dict:
        raise ValueError("Respons AI harus berupa objek JSON.")
    return payload


def analyze_damage_image(image_bytes, oidc_token=None, mime_type="image/jpeg"):
    """Analisis gambar saja; tidak mengirim NIK, nama, alamat, atau koordinat ke model."""
    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        return {
            "status": "error", "label": None, "confidence": None, "probs": {},
            "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": "Berkas foto tidak dapat dibaca untuk analisis AI.",
        }
    if len(image_bytes) > 3 * 1024 * 1024:
        return {
            "status": "error", "label": None, "confidence": None, "probs": {},
            "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": "Foto melebihi batas aman analisis visual (3 MB).",
        }
    if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
        mime_type = "image/jpeg"

    gateway_enabled = os.getenv("TANGGUH_GATEWAY") == "1"
    token = (oidc_token or os.getenv("VERCEL_OIDC_TOKEN")) if gateway_enabled else None
    if not config.GEMINI_API_KEY and not token:
        return {
            "status": "model_tidak_tersedia", "label": None, "confidence": None,
            "probs": {}, "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": "Layanan AI visual belum dikonfigurasi. Petugas/admin tetap dapat menilai foto secara manual.",
        }

    prompt = (
        "Anda membantu asesmen visual pascabencana. Nilai hanya kerusakan yang benar-benar tampak "
        "pada bangunan atau infrastruktur permanen (misalnya rumah, gedung, jalan, jembatan, atau utilitas). "
        "Jangan mengarang kerusakan yang tidak terlihat. Gunakan taksonomi severity MEDIC: "
        "little_or_none = sedikit/tidak ada kerusakan; mild = kerusakan ringan; severe = kerusakan berat. "
        "Jika foto tidak relevan, bukan bangunan/infrastruktur, terlalu kabur, atau bukti tidak cukup, "
        "gunakan not_applicable atau uncertain dan relevant_structure_visible=false. "
        "Kembalikan JSON saja dengan skema: "
        '{"damage_severity":"little_or_none|mild|severe|uncertain|not_applicable",'
        '"relevant_structure_visible":true, "confidence":0.0, '
        '"visual_evidence":["bukti visual singkat"], "note":"catatan singkat"}. '
        "Confidence adalah perkiraan model, bukan probabilitas yang telah dikalibrasi. "
        "Jangan gunakan informasi identitas atau lokasi; nilai foto saja."
    )

    encoded = base64.b64encode(bytes(image_bytes)).decode("ascii")
    try:
        if config.GEMINI_API_KEY:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
            body = {
                "contents": [{"parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": encoded}},
                ]}],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                    "maxOutputTokens": 400,
                },
            }
            response = requests.post(
                url, headers={"x-goog-api-key": config.GEMINI_API_KEY},
                json=body, timeout=18,
            )
            response.raise_for_status()
            raw = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        else:
            data_url = f"data:{mime_type};base64,{encoded}"
            body = {
                "model": "google/gemini-3.1-flash-lite",
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }],
                "temperature": 0.1,
                "max_tokens": 400,
                "response_format": {"type": "json_object"},
            }
            response = requests.post(
                "https://ai-gateway.vercel.sh/v1/chat/completions",
                headers={"Authorization": "Bearer " + token},
                json=body, timeout=18,
            )
            response.raise_for_status()
            raw = response.json()["choices"][0]["message"]["content"]

        result = normalise_medic_severity(_parse_model_json(raw))
        return result
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        return {
            "status": "error", "label": None, "confidence": None, "probs": {},
            "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": _safe_ai_http_error_note(exc.response, service="Vercel AI Gateway" if not config.GEMINI_API_KEY else "Gemini Vision"),
        }
    except Exception as exc:
        return {
            "status": "error", "label": None, "confidence": None, "probs": {},
            "classes": [], "model_name": MEDIC_MODEL_LABEL,
            "note": f"Analisis visual tidak berhasil ({type(exc).__name__}). Foto tetap dapat diperiksa manual.",
        }
