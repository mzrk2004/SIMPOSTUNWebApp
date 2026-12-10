import json
import os
import time
import urllib.error
import urllib.request

from fastapi import HTTPException

from database import BalitaRecord


def parse_json_safe(raw_text: str | None) -> dict | None:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
        cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def generate_clinical_recommendation(record: BalitaRecord, prev_records: list[BalitaRecord]) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="GEMINI_API_KEY belum diatur di file .env.",
        )

    if prev_records:
        riwayat_lines = [
            f"- {r.tanggal_pengukuran or r.created_at.strftime('%Y-%m-%d')}: "
            f"Umur {r.umur} bln, TB {r.tinggi_badan} cm, BB {r.berat_badan} kg ({r.status_gizi})"
            for r in prev_records
        ]
        riwayat_text = "\n".join(riwayat_lines)
    else:
        riwayat_text = "- Belum ada riwayat pengukuran sebelumnya."

    system_prompt = (
        "Anda adalah asisten klinis pediatrik dan gizi anak yang mendampingi kader Posyandu di Indonesia "
        "berdasarkan pedoman Permenkes No. 2 Tahun 2020 dan panduan KIA Kemenkes RI. "
        "Berikan rekomendasi dalam bahasa Indonesia yang jelas, empatik, praktis, dan terstruktur. "
        "Jika ada angka antropometri yang tampak tidak wajar atau ekstrem dibanding usia (misal kesalahan ukur/ketik), "
        "sebutkan dengan sopan pada ringkasan klinis agar kader melakukan pengukuran ulang. "
        "Selalu balas HANYA dalam format JSON valid dengan persis 6 kunci berikut:\n"
        "{\n"
        '  "ringkasan_klinis": "2-3 kalimat interpretasi status gizi saat ini dan tren pertumbuhan.",\n'
        '  "tingkat_prioritas": "Rutin | Perlu Pemantauan | Segera Rujuk",\n'
        '  "tindakan_segera": ["poin 1", "poin 2", "poin 3"],\n'
        '  "saran_gizi_harian": ["poin 1", "poin 2", "poin 3"],\n'
        '  "tanda_bahaya": ["poin 1", "poin 2"],\n'
        '  "catatan_medis": "1 kalimat penegasan bahwa saran AI bersifat pendampingan awal dan bukan pengganti pemeriksaan dokter."\n'
        "}"
    )

    user_prompt = (
        f"Data Pengukuran Terbaru Balita:\n"
        f"- Nama: {record.nama}\n"
        f"- Jenis Kelamin: {record.jenis_kelamin}\n"
        f"- Tanggal Pengukuran: {record.tanggal_pengukuran or '-'}\n"
        f"- Umur: {record.umur} bulan\n"
        f"- Tinggi/Panjang Badan: {record.tinggi_badan} cm\n"
        f"- Berat Badan: {record.berat_badan} kg\n"
        f"- Hasil Klasifikasi ML (TB/U): {record.status_gizi} ({record.keterangan or record.status_gizi})\n\n"
        f"Riwayat Pengukuran Sebelumnya (maksimal 3 terakhir):\n{riwayat_text}\n\n"
        f"Susun implikasi lanjutan dan rekomendasi dokter untuk kader dan orang tua balita."
    )

    # Urutan model: model utama di .env, lalu model cadangan jika server sedang padat (503/429)
    candidate_models = []
    for m in [model_name, "gemini-2.5-flash-lite", "gemini-2.0-flash"]:
        if m and m not in candidate_models:
            candidate_models.append(m)

    resp_data = None
    last_error_detail = "Layanan AI sedang sibuk. Silakan coba lagi beberapa saat."

    for idx, active_model in enumerate(candidate_models):
        url = "https://" + f"generativelanguage.googleapis.com/v1beta/models/{active_model}:generateContent"

        gen_config = {
            "temperature": 0.35,
            "maxOutputTokens": 1024,
            "responseMimeType": "application/json",
        }
        # thinkingConfig hanya dipakai untuk keluarga Gemini 2.5
        if "2.5" in active_model:
            gen_config["thinkingConfig"] = {"thinkingBudget": 0}

        body = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_config,
        }

        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
                print(f"[GEMINI OK] Berhasil menggunakan model: {active_model}")
                break
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            print(f"[GEMINI HTTP {e.code} | {active_model}] {err_body}")
            last_error_detail = f"Model {active_model} sedang sibuk (HTTP {e.code})."

            if e.code in (404, 429, 500, 503) and idx < len(candidate_models) - 1:
                time.sleep(1.0)
                continue
            if e.code == 429:
                raise HTTPException(
                    status_code=429,
                    detail="Kuota/batas permintaan API AI sementara penuh. Coba lagi sebentar.",
                )
            if e.code == 503:
                raise HTTPException(
                    status_code=503,
                    detail="Server AI sedang sangat padat. Silakan klik 'Coba Lagi' beberapa detik lagi.",
                )
            raise HTTPException(status_code=502, detail=f"Gagal menghubungi AI (HTTP {e.code}): {err_body[:220]}")
        except Exception as e:
            print(f"[GEMINI ERROR | {active_model}] {type(e).__name__}: {e}")
            last_error_detail = f"Koneksi ke {active_model} gagal: {type(e).__name__}: {str(e)}"
            if idx < len(candidate_models) - 1:
                time.sleep(1.0)
                continue
            raise HTTPException(status_code=502, detail=last_error_detail)

    if not resp_data:
        raise HTTPException(status_code=503, detail=last_error_detail)

    try:
        text_output = resp_data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        raise HTTPException(status_code=502, detail="Respons dari layanan AI kosong atau tidak sesuai format.")

    parsed = parse_json_safe(text_output)
    if not parsed:
        parsed = {
            "ringkasan_klinis": text_output.strip(),
            "tingkat_prioritas": "Perlu Pemantauan",
            "tindakan_segera": ["Evaluasi kembali hasil pengukuran dan jadwalkan pemantauan rutin di Posyandu."],
            "saran_gizi_harian": ["Berikan makanan bergizi seimbang dengan protein hewani setiap hari."],
            "tanda_bahaya": ["Berat badan tidak naik 2 bulan berturut-turut atau anak tampak lemas/sering sakit."],
            "catatan_medis": "Rekomendasi ini dihasilkan oleh AI sebagai pendampingan awal dan bukan pengganti diagnosis dokter.",
        }

    return parsed
