from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.config import BULAN_ID
from core.security import get_db, require_login
from database import AnakRecord, BalitaRecord, User

router = APIRouter(prefix="/api", tags=["Statistik Stunting"])


def _classify_status_key(status_gizi: str | None) -> str:
    s = (status_gizi or "").strip().lower()
    if "severe" in s:
        return "severely_stunted"
    if "stunted" in s:
        return "stunted"
    if "tinggi" in s:
        return "tinggi"
    return "normal"


def _record_date_str(rec: BalitaRecord) -> str:
    if rec.tanggal_pengukuran and len(rec.tanggal_pengukuran.strip()) >= 10:
        return rec.tanggal_pengukuran.strip()[:10]
    if rec.created_at:
        return rec.created_at.strftime("%Y-%m-%d")
    return "1970-01-01"


@router.get("/kader/stunting-stats")
def get_kader_stunting_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    all_anak = db.query(AnakRecord).all()
    anak_map = {a.id: a for a in all_anak}
    total_anak = len(all_anak)

    all_records = db.query(BalitaRecord).all()
    # Urutkan dari yang paling lama ke paling baru agar nilai terakhir menimpa nilai lama per anak
    sorted_records = sorted(all_records, key=lambda r: (_record_date_str(r), r.id))

    # 1. Status pengukuran terakhir saat ini per anak unik
    latest_by_child: dict[str, BalitaRecord] = {}
    for rec in sorted_records:
        child_key = (
            f"id:{rec.anak_id}"
            if rec.anak_id is not None
            else f"nm:{rec.nama.strip().lower()}|{rec.jenis_kelamin}"
        )
        latest_by_child[child_key] = rec

    counts = {
        "severely_stunted": 0,
        "stunted": 0,
        "normal": 0,
        "tinggi": 0,
    }
    daftar_stunting = []

    for rec in latest_by_child.values():
        cat = _classify_status_key(rec.status_gizi)
        counts[cat] += 1

        if cat in ("severely_stunted", "stunted"):
            anak_obj = anak_map.get(rec.anak_id)
            daftar_stunting.append({
                "anak_id": rec.anak_id,
                "nama": anak_obj.nama if anak_obj else rec.nama,
                "jenis_kelamin": anak_obj.jenis_kelamin if anak_obj else rec.jenis_kelamin,
                "tanggal_pengukuran": _record_date_str(rec),
                "umur": rec.umur,
                "tinggi_badan": rec.tinggi_badan,
                "berat_badan": rec.berat_badan,
                "status_gizi": rec.status_gizi,
                "keterangan": rec.keterangan or rec.status_gizi,
                "_priority": 0 if cat == "severely_stunted" else 1,
            })

    # Urutkan anak severely stunted paling atas, lalu tanggal pengukuran terbaru
    daftar_stunting.sort(key=lambda item: (item["_priority"], item["tanggal_pengukuran"]), reverse=False)
    daftar_stunting.sort(key=lambda item: item["tanggal_pengukuran"], reverse=True)
    daftar_stunting.sort(key=lambda item: item["_priority"])
    for item in daftar_stunting:
        item.pop("_priority", None)

    sudah_diukur = len(latest_by_child)
    belum_diukur = max(0, total_anak - sudah_diukur)
    total_stunting = counts["severely_stunted"] + counts["stunted"]
    persen_stunting = round((total_stunting / sudah_diukur) * 100, 1) if sudah_diukur > 0 else 0.0

    # 2. Tren 6 bulan terakhir (per anak unik berdasarkan pengukuran terakhir s.d. akhir tiap bulan)
    today = date.today()
    months_list = []
    y, m = today.year, today.month
    for _ in range(6):
        months_list.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months_list.reverse()

    monthly_trend = []
    for yr, mo in months_list:
        ym_key = f"{yr:04d}-{mo:02d}"
        month_latest: dict[str, BalitaRecord] = {}
        for rec in sorted_records:
            if _record_date_str(rec)[:7] <= ym_key:
                child_key = (
                    f"id:{rec.anak_id}"
                    if rec.anak_id is not None
                    else f"nm:{rec.nama.strip().lower()}|{rec.jenis_kelamin}"
                )
                month_latest[child_key] = rec

        m_counts = {"severely_stunted": 0, "stunted": 0, "normal": 0, "tinggi": 0}
        for rec in month_latest.values():
            m_counts[_classify_status_key(rec.status_gizi)] += 1

        m_total_stunting = m_counts["severely_stunted"] + m_counts["stunted"]
        m_total_terukur = len(month_latest)
        m_persen = round((m_total_stunting / m_total_terukur) * 100, 1) if m_total_terukur > 0 else 0.0

        monthly_trend.append({
            "ym": ym_key,
            "label": f"{BULAN_ID[mo - 1]} {yr}",
            "total_stunting": m_total_stunting,
            "stunted": m_counts["stunted"],
            "severely_stunted": m_counts["severely_stunted"],
            "normal": m_counts["normal"],
            "tinggi": m_counts["tinggi"],
            "total_terukur": m_total_terukur,
            "persen_stunting": m_persen,
        })

    return {
        "summary": {
            "total_anak": total_anak,
            "sudah_diukur": sudah_diukur,
            "belum_diukur": belum_diukur,
            "total_stunting": total_stunting,
            "stunted": counts["stunted"],
            "severely_stunted": counts["severely_stunted"],
            "normal": counts["normal"],
            "tinggi": counts["tinggi"],
            "persen_stunting": persen_stunting,
        },
        "monthly_trend": monthly_trend,
        "daftar_stunting": daftar_stunting,
    }
