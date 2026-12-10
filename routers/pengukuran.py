import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.security import get_db, log_activity, rapikan_nama, require_login
from database import AnakRecord, BalitaRecord, User
from schemas import BalitaInput
from services.ai_service import generate_clinical_recommendation, parse_json_safe
from services.ml_service import predict_status_gizi

router = APIRouter(prefix="/api", tags=["Pengukuran ML & Saran AI"])


@router.post("/prediksi")
def prediksi_dan_simpan(
    data: BalitaInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    try:
        anak = None
        if data.anak_id:
            anak = db.query(AnakRecord).filter(AnakRecord.id == data.anak_id).first()
        if not anak:
            anak = (
                db.query(AnakRecord)
                .filter(
                    func.lower(AnakRecord.nama) == data.nama.strip().lower(),
                    AnakRecord.jenis_kelamin == data.jenis_kelamin,
                )
                .first()
            )
        if not anak:
            anak = AnakRecord(nama=rapikan_nama(data.nama), jenis_kelamin=data.jenis_kelamin)
            db.add(anak)
            db.flush()

        tanggal_str = (data.tanggal_pengukuran or "").strip() or date.today().isoformat()

        status_gizi, keterangan = predict_status_gizi(
            umur=data.umur,
            jenis_kelamin=anak.jenis_kelamin,
            tinggi_badan=data.tinggi_badan,
            berat_badan=data.berat_badan,
        )

        record = BalitaRecord(
            anak_id=anak.id,
            nama=anak.nama,
            jenis_kelamin=anak.jenis_kelamin,
            tanggal_pengukuran=tanggal_str,
            umur=data.umur,
            tinggi_badan=data.tinggi_badan,
            berat_badan=data.berat_badan,
            status_gizi=status_gizi,
            keterangan=keterangan,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        log_activity(
            db,
            "pengukuran",
            f"Pengukuran '{anak.nama}' ({data.umur} bln, TB {data.tinggi_badan} cm) → {status_gizi.upper()}",
            user=current_user,
        )

        return {
            "id": record.id,
            "anak_id": record.anak_id,
            "nama": record.nama,
            "jenis_kelamin": record.jenis_kelamin,
            "tanggal_pengukuran": record.tanggal_pengukuran,
            "umur": record.umur,
            "tinggi_badan": record.tinggi_badan,
            "berat_badan": record.berat_badan,
            "status_gizi": record.status_gizi,
            "keterangan": record.keterangan,
            "created_at": record.created_at.strftime("%Y-%m-%d %H:%M"),
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal memproses prediksi: {str(e)}")


@router.get("/riwayat")
def ambil_riwayat(
    anak_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    query = db.query(BalitaRecord)
    if anak_id is not None:
        query = query.filter(BalitaRecord.anak_id == anak_id)

    records = query.order_by(BalitaRecord.tanggal_pengukuran.desc(), BalitaRecord.id.desc()).all()
    return [
        {
            "id": r.id,
            "anak_id": r.anak_id,
            "nama": r.nama,
            "jenis_kelamin": r.jenis_kelamin,
            "tanggal_pengukuran": r.tanggal_pengukuran or r.created_at.strftime("%Y-%m-%d"),
            "umur": r.umur,
            "tinggi_badan": r.tinggi_badan,
            "berat_badan": r.berat_badan,
            "status_gizi": r.status_gizi,
            "keterangan": r.keterangan,
            "has_rekomendasi": bool(r.rekomendasi_ai),
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M"),
        }
        for r in records
    ]


@router.post("/rekomendasi-ai/{record_id}")
def ambil_atau_buat_rekomendasi_ai(
    record_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    record = db.query(BalitaRecord).filter(BalitaRecord.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Data pengukuran tidak ditemukan.")

    if not force and record.rekomendasi_ai:
        cached = parse_json_safe(record.rekomendasi_ai)
        if cached:
            return {"record_id": record.id, "cached": True, "rekomendasi": cached}

    prev_records = (
        db.query(BalitaRecord)
        .filter(BalitaRecord.anak_id == record.anak_id, BalitaRecord.id != record.id)
        .order_by(BalitaRecord.tanggal_pengukuran.desc(), BalitaRecord.id.desc())
        .limit(3)
        .all()
    )

    rekomendasi = generate_clinical_recommendation(record, prev_records)
    record.rekomendasi_ai = json.dumps(rekomendasi, ensure_ascii=False)
    db.commit()

    log_activity(
        db,
        "rekomendasi_ai",
        f"Membuat saran lanjutan AI untuk '{record.nama}' ({record.status_gizi.upper()})",
        user=current_user,
    )
    return {"record_id": record.id, "cached": False, "rekomendasi": rekomendasi}
