from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.config import ACTION_LABELS, BULAN_ID, ONLINE_WINDOW_MINUTES
from core.security import get_db, log_activity, require_admin
from database import (
    ActivityLog,
    User,
    decrypt_password_for_admin,
    encrypt_password_for_admin,
    hash_password,
)
from schemas import KaderCreateInput, KaderUpdateInput

router = APIRouter(prefix="/api", tags=["Admin & Manajemen Kader"])


def serialize_kader(u: User) -> dict:
    return {
        "id": u.id,
        "nama_lengkap": u.nama_lengkap,
        "username": u.username,
        "password": decrypt_password_for_admin(u.password_enc),
        "status": u.status,
        "created_at": u.created_at.strftime("%Y-%m-%d %H:%M") if u.created_at else "-",
    }


@router.get("/admin/traffic")
def get_admin_traffic(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    now = datetime.now()
    today_start = datetime(now.year, now.month, now.day)
    online_cutoff = now - timedelta(minutes=ONLINE_WINDOW_MINUTES)

    # 1. Data grafik 7 hari terakhir
    start_7d = today_start - timedelta(days=6)
    logs_7d = (
        db.query(ActivityLog)
        .filter(ActivityLog.created_at >= start_7d)
        .all()
    )

    daily_buckets = {}
    for offset in range(6, -1, -1):
        day_dt = today_start - timedelta(days=offset)
        iso_key = day_dt.strftime("%Y-%m-%d")
        daily_buckets[iso_key] = {
            "date": iso_key,
            "label": f"{day_dt.day} {BULAN_ID[day_dt.month - 1]}",
            "login_sukses": 0,
            "login_gagal": 0,
            "aktivitas": 0,
        }

    logins_today = 0
    failed_logins_today = 0
    activities_today = 0
    today_iso = today_start.strftime("%Y-%m-%d")

    for log in logs_7d:
        if not log.created_at:
            continue
        key = log.created_at.strftime("%Y-%m-%d")
        bucket = daily_buckets.get(key)
        if not bucket:
            continue

        if log.action == "login":
            bucket["login_sukses"] += 1
            if key == today_iso:
                logins_today += 1
        elif log.action == "login_failed":
            bucket["login_gagal"] += 1
            if key == today_iso:
                failed_logins_today += 1
        else:
            bucket["aktivitas"] += 1

        if key == today_iso and log.action != "login_failed":
            activities_today += 1

    # 2. Status online tiap akun (aktif dalam 5 menit terakhir & belum logout sesudahnya)
    all_users = db.query(User).all()
    latest_logout_rows = (
        db.query(ActivityLog.user_id, func.max(ActivityLog.created_at))
        .filter(ActivityLog.action == "logout", ActivityLog.user_id.isnot(None))
        .group_by(ActivityLog.user_id)
        .all()
    )
    latest_logout_map = {uid: ts for uid, ts in latest_logout_rows}

    users_status = []
    online_count = 0
    total_kader = 0
    active_kader = 0

    for u in all_users:
        if u.role == "kader":
            total_kader += 1
            if u.status == "aktif":
                active_kader += 1

        last_logout_ts = latest_logout_map.get(u.id)
        logged_out_after_seen = bool(
            last_logout_ts and u.last_seen and last_logout_ts >= u.last_seen
        )
        is_online = bool(
            u.status == "aktif"
            and u.last_seen
            and u.last_seen >= online_cutoff
            and not logged_out_after_seen
        )
        if is_online:
            online_count += 1

        users_status.append({
            "id": u.id,
            "nama_lengkap": u.nama_lengkap,
            "username": u.username,
            "role": u.role,
            "status": u.status,
            "is_online": is_online,
            "last_login": u.last_login.strftime("%d %b %Y, %H:%M") if u.last_login else "Belum pernah masuk",
            "last_seen": u.last_seen.strftime("%d %b %Y, %H:%M") if u.last_seen else "-",
            "_sort_ts": u.last_seen.timestamp() if u.last_seen else 0,
        })

    users_status.sort(key=lambda item: (item["is_online"], item["_sort_ts"]), reverse=True)
    for item in users_status:
        item.pop("_sort_ts", None)

    # 3. Log aktivitas terbaru (25 entri terakhir)
    recent_logs_rows = (
        db.query(ActivityLog)
        .order_by(ActivityLog.id.desc())
        .limit(25)
        .all()
    )
    recent_logs = [
        {
            "id": r.id,
            "waktu": r.created_at.strftime("%d %b %Y, %H:%M:%S") if r.created_at else "-",
            "nama_lengkap": r.nama_lengkap or r.username,
            "username": r.username,
            "role": r.role or "tamu",
            "action": r.action,
            "action_label": ACTION_LABELS.get(r.action, r.action),
            "detail": r.detail or "-",
        }
        for r in recent_logs_rows
    ]

    return {
        "summary": {
            "online_count": online_count,
            "total_kader": total_kader,
            "active_kader": active_kader,
            "logins_today": logins_today,
            "failed_logins_today": failed_logins_today,
            "activities_today": activities_today,
        },
        "daily_chart": list(daily_buckets.values()),
        "users_status": users_status,
        "recent_logs": recent_logs,
    }


@router.get("/users")
def list_kader(
    q: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(User).filter(User.role == "kader")

    if status in ("aktif", "nonaktif"):
        query = query.filter(User.status == status)

    if q and q.strip():
        kw = f"%{q.strip()}%"
        query = query.filter(
            or_(User.nama_lengkap.ilike(kw), User.username.ilike(kw))
        )

    users = query.order_by(User.id.desc()).all()
    return [serialize_kader(u) for u in users]


@router.post("/users", status_code=201)
def create_kader(
    data: KaderCreateInput,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    username_clean = data.username.strip()
    if " " in username_clean:
        raise HTTPException(status_code=400, detail="Nama pengguna tidak boleh mengandung spasi.")

    existing = db.query(User).filter(func.lower(User.username) == username_clean.lower()).first()
    if existing:
        raise HTTPException(status_code=409, detail="Nama pengguna sudah terdaftar.")

    new_user = User(
        nama_lengkap=" ".join(data.nama_lengkap.strip().split()),
        username=username_clean,
        password_hash=hash_password(data.password),
        password_enc=encrypt_password_for_admin(data.password),
        role="kader",
        status=data.status,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    log_activity(
        db,
        "tambah_kader",
        f"Menambah akun kader '{new_user.nama_lengkap}' ({new_user.username})",
        user=admin,
    )
    return serialize_kader(new_user)


@router.put("/users/{user_id}")
def update_kader(
    user_id: int,
    data: KaderUpdateInput,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id, User.role == "kader").first()
    if not user:
        raise HTTPException(status_code=404, detail="Akun kader tidak ditemukan.")

    username_clean = data.username.strip()
    if " " in username_clean:
        raise HTTPException(status_code=400, detail="Nama pengguna tidak boleh mengandung spasi.")

    duplikat = (
        db.query(User)
        .filter(User.id != user_id, func.lower(User.username) == username_clean.lower())
        .first()
    )
    if duplikat:
        raise HTTPException(status_code=409, detail="Nama pengguna sudah digunakan akun lain.")

    user.nama_lengkap = " ".join(data.nama_lengkap.strip().split())
    user.username = username_clean
    user.status = data.status

    if data.password is not None and data.password != "":
        if len(data.password) < 4:
            raise HTTPException(status_code=400, detail="Password minimal 4 karakter.")
        user.password_hash = hash_password(data.password)
        user.password_enc = encrypt_password_for_admin(data.password)

    db.commit()
    db.refresh(user)
    log_activity(db, "ubah_kader", f"Memperbarui akun '{user.username}' (status: {user.status})", user=admin)
    return serialize_kader(user)


@router.delete("/users/{user_id}")
def delete_kader(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id, User.role == "kader").first()
    if not user:
        raise HTTPException(status_code=404, detail="Akun kader tidak ditemukan.")

    target_label = f"{user.nama_lengkap} ({user.username})"
    db.delete(user)
    db.commit()
    log_activity(db, "hapus_kader", f"Menghapus akun kader {target_label}", user=admin)
    return {"message": "Akun kader berhasil dihapus.", "id": user_id}
