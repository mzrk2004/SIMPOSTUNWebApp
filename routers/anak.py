from difflib import SequenceMatcher

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.security import get_db, log_activity, rapikan_nama, require_login
from database import AnakRecord, BalitaRecord, User
from schemas import AnakInput

router = APIRouter(prefix="/api/anak", tags=["Profil Anak"])


def _serialize_anak(a: AnakRecord) -> dict:
    return {
        "id": a.id,
        "nama": a.nama,
        "jenis_kelamin": a.jenis_kelamin,
        "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
    }


@router.get("/stats")
def stats_anak(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    total_anak = db.query(AnakRecord).count()
    return {"total_anak": total_anak}


@router.get("")
def daftar_anak(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    anak_list = db.query(AnakRecord).order_by(AnakRecord.id.desc()).all()
    return [_serialize_anak(a) for a in anak_list]


@router.get("/cari")
def cari_anak(
    nama: str | None = Query(default=None),
    jenis_kelamin: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    nama_clean = " ".join((nama or "").strip().split())
    jk_clean = jenis_kelamin.strip().lower() if jenis_kelamin else None

    if not nama_clean and not jk_clean:
        raise HTTPException(
            status_code=400,
            detail="Masukkan nama balita atau pilih jenis kelamin terlebih dahulu.",
        )

    if not nama_clean and jk_clean:
        matches = (
            db.query(AnakRecord)
            .filter(AnakRecord.jenis_kelamin == jk_clean)
            .order_by(AnakRecord.nama.asc())
            .all()
        )
        if not matches:
            raise HTTPException(status_code=404, detail="Data Anak tidak ditemukan")
        return [_serialize_anak(a) for a in matches]

    q_exact = db.query(AnakRecord).filter(func.lower(AnakRecord.nama) == nama_clean.lower())
    if jk_clean:
        q_exact = q_exact.filter(AnakRecord.jenis_kelamin == jk_clean)
    exact_matches = q_exact.all()
    if exact_matches:
        return [_serialize_anak(a) for a in exact_matches]

    q_partial = db.query(AnakRecord).filter(AnakRecord.nama.ilike(f"%{nama_clean}%"))
    if jk_clean:
        q_partial = q_partial.filter(AnakRecord.jenis_kelamin == jk_clean)
    partial_matches = q_partial.order_by(AnakRecord.nama.asc()).all()
    if partial_matches:
        return [_serialize_anak(a) for a in partial_matches]

    q_all = db.query(AnakRecord)
    if jk_clean:
        q_all = q_all.filter(AnakRecord.jenis_kelamin == jk_clean)
    kandidat = []
    for a in q_all.all():
        skor = SequenceMatcher(None, nama_clean.lower(), a.nama.lower()).ratio()
        if skor >= 0.70:
            kandidat.append((skor, a))

    kandidat.sort(key=lambda item: item[0], reverse=True)
    if kandidat:
        return [_serialize_anak(a) for _, a in kandidat[:10]]

    raise HTTPException(status_code=404, detail="Data Anak tidak ditemukan")


@router.post("", status_code=201)
def tambah_anak(
    data: AnakInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    nama_clean = rapikan_nama(data.nama)
    existing = (
        db.query(AnakRecord)
        .filter(
            func.lower(AnakRecord.nama) == nama_clean.lower(),
            AnakRecord.jenis_kelamin == data.jenis_kelamin,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="Data anak dengan nama dan jenis kelamin tersebut sudah terdaftar. Silakan klik 'Cari Data Anak'.",
        )

    anak_baru = AnakRecord(nama=nama_clean, jenis_kelamin=data.jenis_kelamin)
    db.add(anak_baru)
    db.commit()
    db.refresh(anak_baru)
    log_activity(
        db,
        "tambah_anak",
        f"Mendaftarkan balita '{anak_baru.nama}' ({anak_baru.jenis_kelamin})",
        user=current_user,
    )
    return _serialize_anak(anak_baru)


@router.put("/{anak_id}")
def update_anak(
    anak_id: int,
    data: AnakInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    anak = db.query(AnakRecord).filter(AnakRecord.id == anak_id).first()
    if not anak:
        raise HTTPException(status_code=404, detail="Data Anak tidak ditemukan")

    nama_baru = rapikan_nama(data.nama)
    duplikat = (
        db.query(AnakRecord)
        .filter(
            AnakRecord.id != anak_id,
            func.lower(AnakRecord.nama) == nama_baru.lower(),
            AnakRecord.jenis_kelamin == data.jenis_kelamin,
        )
        .first()
    )
    if duplikat:
        raise HTTPException(status_code=409, detail="Nama anak dengan jenis kelamin tersebut sudah terdaftar.")

    anak.nama = nama_baru
    anak.jenis_kelamin = data.jenis_kelamin

    db.query(BalitaRecord).filter(BalitaRecord.anak_id == anak_id).update(
        {"nama": nama_baru, "jenis_kelamin": data.jenis_kelamin}
    )
    db.commit()
    db.refresh(anak)
    log_activity(
        db,
        "edit_anak",
        f"Mengubah data balita menjadi '{anak.nama}' ({anak.jenis_kelamin})",
        user=current_user,
    )
    return _serialize_anak(anak)
