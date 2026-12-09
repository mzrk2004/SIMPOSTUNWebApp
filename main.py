import time
import json
import urllib.error
import urllib.request
import hashlib
import hmac
import os
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
import gzip
from typing import Literal
from xml.parsers.expat import model
from fastapi import FastAPI, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database import (
    SECRET_KEY,
    ActivityLog,
    AnakRecord,
    BalitaRecord,
    SessionLocal,
    User,
    decrypt_password_for_admin,
    encrypt_password_for_admin,
    hash_password,
    init_db,
    verify_password,
)

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MODEL_PATH = BASE_DIR / "ml_models" / "rf_stunting_model.joblib"

app = FastAPI(title="SIMPOS — Sistem Pemantauan Tumbuh Kembang Anak")


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


init_db()

SESSION_COOKIE_NAME = "simpos_session"
ONLINE_WINDOW_MINUTES = 5

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

MODEL_PATH = BASE_DIR / "ml_models" / "rf_stunting_model.json.gz"
if not MODEL_PATH.exists():
    raise FileNotFoundError(f"File model tidak ditemukan di {MODEL_PATH}")

with gzip.open(MODEL_PATH, "rt", encoding="utf-8") as f:
    bundle = json.load(f)

model_trees = bundle["trees"]
model_classes = bundle["classes"]
gender_map = bundle["gender_map"]
inv_label_map = bundle["inv_label_map"]
feature_cols = bundle["feature_cols"]

PERMENKES_MAP = {
    "severely stunted": "Sangat Pendek (Severely Stunted) [<-3 SD]",
    "stunted": "Pendek (Stunted) [-3 SD s.d. <-2 SD]",
    "normal": "Normal [-2 SD s.d. +3 SD]",
    "tinggi": "Tinggi [>+3 SD]",
}

ACTION_LABELS = {
    "login": "Masuk",
    "login_failed": "Gagal Masuk",
    "logout": "Keluar",
    "tambah_anak": "Tambah Anak",
    "edit_anak": "Edit Anak",
    "pengukuran": "Pengukuran ML",
    "tambah_kader": "Tambah Kader",
    "ubah_kader": "Ubah Kader",
    "hapus_kader": "Hapus Kader",
    "ubah_profil": "Ubah Profil",
    "ubah_password": "Ubah Sandi",
    "rekomendasi_ai": "Saran AI",
}

BULAN_ID = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def rapikan_nama(nama: str) -> str:
    return " ".join(nama.strip().split()).title()


def log_activity(
    db: Session,
    action: str,
    detail: str = "",
    user: User | None = None,
    username_fallback: str = "-",
):
    entry = ActivityLog(
        user_id=user.id if user else None,
        username=user.username if user else username_fallback,
        nama_lengkap=user.nama_lengkap if user else username_fallback,
        role=user.role if user else "tamu",
        action=action,
        detail=detail,
        created_at=datetime.now(),
    )
    db.add(entry)
    db.commit()


# --- Helper Sesi Login & Hak Akses ---
def create_session_token(username: str) -> str:
    sig = hmac.new(SECRET_KEY.encode("utf-8"), username.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{username}.{sig}"


def verify_session_token(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    username, sig = token.rsplit(".", 1)
    expected = hmac.new(SECRET_KEY.encode("utf-8"), username.encode("utf-8"), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return username
    return None


def get_logged_in_user(request: Request, db: Session, touch_last_seen: bool = True) -> User | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    username = verify_session_token(token)
    if not username:
        return None
    user = db.query(User).filter(User.username == username).first()
    if not user or user.status != "aktif":
        return None

    if touch_last_seen:
        now = datetime.now()
        if not user.last_seen or (now - user.last_seen).total_seconds() >= 30:
            user.last_seen = now
            db.commit()

    return user


def require_login(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_logged_in_user(request, db, touch_last_seen=True)
    if not user:
        raise HTTPException(status_code=401, detail="Silakan masuk terlebih dahulu.")
    return user


def require_admin(current_user: User = Depends(require_login)) -> User:
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Akses khusus Admin.")
    return current_user


# --- Helper Model ML ---
def encode_gender(jk: str) -> int:
    jk_clean = jk.strip().lower()
    if jk_clean in gender_map:
        return gender_map[jk_clean]
    for k, v in gender_map.items():
        if str(k).strip().lower() == jk_clean:
            return v
    raise ValueError(f"Jenis kelamin '{jk}' tidak sesuai gender_map: {list(gender_map.keys())}")


def build_feature_vector(umur: int, jk_encoded: int, tinggi_badan: float, berat_badan: float) -> list[float]:
    values = []
    for col in feature_cols:
        c = col.lower()
        if "umur" in c or "age" in c:
            values.append(float(umur))
        elif "kelamin" in c or "gender" in c or c == "jk":
            values.append(float(jk_encoded))
        elif "tinggi" in c or "height" in c or c == "tb":
            values.append(float(tinggi_badan))
        elif "berat" in c or "weight" in c or c == "bb":
            values.append(float(berat_badan))
        else:
            raise ValueError(f"Kolom fitur '{col}' pada model belum dikenali oleh API")
    return values


def predict_rf_pure(features: list[float]):
    n_classes = len(model_classes)
    sums = [0.0] * n_classes
    for tree in model_trees:
        node = tree
        while len(node) == 4:
            node = node[2] if features[node[0]] <= node[1] else node[3]
        probs = node[0]
        for i in range(n_classes):
            sums[i] += probs[i]
    best_idx = max(range(n_classes), key=lambda i: sums[i])
    return model_classes[best_idx]


# --- Skema Request ---
class LoginInput(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class ProfileUpdateInput(BaseModel):
    nama_lengkap: str = Field(..., min_length=2, max_length=100)


class PasswordUpdateInput(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=4, max_length=100)
    confirm_password: str = Field(..., min_length=4, max_length=100)


class KaderCreateInput(BaseModel):
    nama_lengkap: str = Field(..., min_length=2, max_length=100)
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=4, max_length=100)
    status: Literal["aktif", "nonaktif"] = "aktif"


class KaderUpdateInput(BaseModel):
    nama_lengkap: str = Field(..., min_length=2, max_length=100)
    username: str = Field(..., min_length=3, max_length=50)
    password: str | None = Field(default=None, max_length=100)
    status: Literal["aktif", "nonaktif"] = "aktif"


class AnakInput(BaseModel):
    nama: str = Field(..., min_length=1, max_length=100)
    jenis_kelamin: Literal["laki-laki", "perempuan"]


class BalitaInput(BaseModel):
    anak_id: int | None = None
    nama: str = Field(..., min_length=1)
    jenis_kelamin: Literal["laki-laki", "perempuan"]
    tanggal_pengukuran: str | None = None
    umur: int = Field(..., ge=0, le=60)
    tinggi_badan: float = Field(..., gt=20, le=150)
    berat_badan: float = Field(..., gt=1, le=50)


# --- Route Halaman ---
@app.get("/login")
def serve_login(request: Request, db: Session = Depends(get_db)):
    if get_logged_in_user(request, db, touch_last_seen=False):
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/")
@app.get("/dashboard")
def serve_dashboard(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "dashboard.html")


@app.get("/data-anak")
def serve_data_anak(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "data_anak.html")


@app.get("/kelola-pengguna")
def serve_kelola_pengguna(request: Request, db: Session = Depends(get_db)):
    user = get_logged_in_user(request, db, touch_last_seen=True)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user.role != "admin":
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(STATIC_DIR / "kelola_pengguna.html")


@app.get("/pengaturan-akun")
def serve_pengaturan_akun(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "pengaturan_akun.html")


# --- API Autentikasi & Profil Akun ---
@app.get("/api/me")
def get_me(current_user: User = Depends(require_login)):
    return {
        "id": current_user.id,
        "username": current_user.username,
        "nama_lengkap": current_user.nama_lengkap,
        "role": current_user.role,
        "status": current_user.status,
    }


@app.put("/api/me/profile")
def update_my_profile(
    data: ProfileUpdateInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    nama_baru = " ".join(data.nama_lengkap.strip().split())
    if len(nama_baru) < 2:
        raise HTTPException(status_code=400, detail="Nama tampilan minimal 2 karakter.")

    current_user.nama_lengkap = nama_baru
    db.commit()
    db.refresh(current_user)
    log_activity(db, "ubah_profil", f"Nama tampilan diubah menjadi '{nama_baru}'", user=current_user)

    return {
        "message": "Profil berhasil diperbarui.",
        "id": current_user.id,
        "username": current_user.username,
        "nama_lengkap": current_user.nama_lengkap,
        "role": current_user.role,
    }


@app.put("/api/me/password")
def update_my_password(
    data: PasswordUpdateInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    if not verify_password(data.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Kata sandi saat ini salah.")

    if data.new_password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Konfirmasi kata sandi baru tidak cocok.")

    if data.new_password == data.current_password:
        raise HTTPException(status_code=400, detail="Kata sandi baru tidak boleh sama dengan kata sandi saat ini.")

    current_user.password_hash = hash_password(data.new_password)
    current_user.password_enc = encrypt_password_for_admin(data.new_password)
    db.commit()
    log_activity(db, "ubah_password", "Kata sandi akun berhasil diperbarui", user=current_user)

    return {"message": "Kata sandi berhasil diperbarui."}


@app.post("/api/login")
def login(data: LoginInput, response: Response, db: Session = Depends(get_db)):
    username_input = data.username.strip()
    user = db.query(User).filter(func.lower(User.username) == username_input.lower()).first()

    if not user or not verify_password(data.password, user.password_hash):
        log_activity(
            db,
            "login_failed",
            "Nama pengguna atau kata sandi tidak cocok",
            user=user,
            username_fallback=username_input or "-",
        )
        raise HTTPException(status_code=401, detail="Nama pengguna atau kata sandi salah")

    if user.status != "aktif":
        log_activity(db, "login_failed", "Percobaan masuk dari akun berstatus nonaktif", user=user)
        raise HTTPException(status_code=403, detail="Akun Anda sedang nonaktif. Hubungi Admin.")

    now = datetime.now()
    user.last_login = now
    user.last_seen = now
    db.commit()
    log_activity(db, "login", "Berhasil masuk ke SIMPOS", user=user)

    token = create_session_token(user.username)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=os.getenv("VERCEL") == "1",
        max_age=60 * 60 * 8,
    )
    return {
        "message": "Berhasil masuk",
        "username": user.username,
        "nama_lengkap": user.nama_lengkap,
        "role": user.role,
    }


@app.post("/api/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    user = get_logged_in_user(request, db, touch_last_seen=False)
    if user:
        log_activity(db, "logout", "Keluar dari SIMPOS", user=user)
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"message": "Berhasil keluar"}


# --- API Monitoring Traffic Pengguna (Khusus Admin) ---
@app.get("/api/admin/traffic")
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

# --- API Tren & Ringkasan Stunting Per Anak (Dashboard Kader) ---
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


@app.get("/api/kader/stunting-stats")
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
        child_key = f"id:{rec.anak_id}" if rec.anak_id is not None else f"nm:{rec.nama.strip().lower()}|{rec.jenis_kelamin}"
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
                child_key = f"id:{rec.anak_id}" if rec.anak_id is not None else f"nm:{rec.nama.strip().lower()}|{rec.jenis_kelamin}"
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

# --- API Kelola Akun Pengguna Kader (Khusus Admin) ---
def serialize_kader(u: User) -> dict:
    return {
        "id": u.id,
        "nama_lengkap": u.nama_lengkap,
        "username": u.username,
        "password": decrypt_password_for_admin(u.password_enc),
        "status": u.status,
        "created_at": u.created_at.strftime("%Y-%m-%d %H:%M") if u.created_at else "-",
    }


@app.get("/api/users")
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


@app.post("/api/users", status_code=201)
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
    log_activity(db, "tambah_kader", f"Menambah akun kader '{new_user.nama_lengkap}' ({new_user.username})", user=admin)
    return serialize_kader(new_user)


@app.put("/api/users/{user_id}")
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


@app.delete("/api/users/{user_id}")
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


# --- API Profil Anak ---
@app.get("/api/anak/stats")
def stats_anak(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    total_anak = db.query(AnakRecord).count()
    return {"total_anak": total_anak}


@app.get("/api/anak")
def daftar_anak(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    anak_list = db.query(AnakRecord).order_by(AnakRecord.id.desc()).all()
    return [
        {
            "id": a.id,
            "nama": a.nama,
            "jenis_kelamin": a.jenis_kelamin,
            "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
        }
        for a in anak_list
    ]


@app.get("/api/anak/cari")
def cari_anak(
    nama: str | None = Query(default=None),
    jenis_kelamin: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_login),
):
    nama_clean = " ".join((nama or "").strip().split())
    jk_clean = jenis_kelamin.strip().lower() if jenis_kelamin else None

    if not nama_clean and not jk_clean:
        raise HTTPException(status_code=400, detail="Masukkan nama balita atau pilih jenis kelamin terlebih dahulu.")

    if not nama_clean and jk_clean:
        matches = (
            db.query(AnakRecord)
            .filter(AnakRecord.jenis_kelamin == jk_clean)
            .order_by(AnakRecord.nama.asc())
            .all()
        )
        if not matches:
            raise HTTPException(status_code=404, detail="Data Anak tidak ditemukan")
        return [
            {
                "id": a.id,
                "nama": a.nama,
                "jenis_kelamin": a.jenis_kelamin,
                "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
            }
            for a in matches
        ]

    q_exact = db.query(AnakRecord).filter(func.lower(AnakRecord.nama) == nama_clean.lower())
    if jk_clean:
        q_exact = q_exact.filter(AnakRecord.jenis_kelamin == jk_clean)
    exact_matches = q_exact.all()
    if exact_matches:
        return [
            {
                "id": a.id,
                "nama": a.nama,
                "jenis_kelamin": a.jenis_kelamin,
                "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
            }
            for a in exact_matches
        ]

    q_partial = db.query(AnakRecord).filter(AnakRecord.nama.ilike(f"%{nama_clean}%"))
    if jk_clean:
        q_partial = q_partial.filter(AnakRecord.jenis_kelamin == jk_clean)
    partial_matches = q_partial.order_by(AnakRecord.nama.asc()).all()
    if partial_matches:
        return [
            {
                "id": a.id,
                "nama": a.nama,
                "jenis_kelamin": a.jenis_kelamin,
                "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
            }
            for a in partial_matches
        ]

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
        return [
            {
                "id": a.id,
                "nama": a.nama,
                "jenis_kelamin": a.jenis_kelamin,
                "created_at": a.created_at.strftime("%Y-%m-%d") if a.created_at else "-",
            }
            for _, a in kandidat[:10]
        ]

    raise HTTPException(status_code=404, detail="Data Anak tidak ditemukan")


@app.post("/api/anak", status_code=201)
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
    log_activity(db, "tambah_anak", f"Mendaftarkan balita '{anak_baru.nama}' ({anak_baru.jenis_kelamin})", user=current_user)

    return {
        "id": anak_baru.id,
        "nama": anak_baru.nama,
        "jenis_kelamin": anak_baru.jenis_kelamin,
        "created_at": anak_baru.created_at.strftime("%Y-%m-%d") if anak_baru.created_at else "-",
    }


@app.put("/api/anak/{anak_id}")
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
    log_activity(db, "edit_anak", f"Mengubah data balita menjadi '{anak.nama}' ({anak.jenis_kelamin})", user=current_user)

    return {
        "id": anak.id,
        "nama": anak.nama,
        "jenis_kelamin": anak.jenis_kelamin,
        "created_at": anak.created_at.strftime("%Y-%m-%d") if anak.created_at else "-",
    }


# --- API Pengukuran & ML ---
@app.post("/api/prediksi")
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

        jk_encoded = encode_gender(anak.jenis_kelamin)
        X_input = build_feature_vector(
         umur=data.umur,
         jk_encoded=jk_encoded,
         tinggi_badan=data.tinggi_badan,
         berat_badan=data.berat_badan,
     )

        raw_pred = predict_rf_pure(X_input)
        status_gizi = str(inv_label_map.get(str(raw_pred), raw_pred))

        keterangan = PERMENKES_MAP.get(status_gizi.lower(), status_gizi)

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


@app.get("/api/riwayat")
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


# --- API Implikasi Lanjutan & Saran Medis (Gemini AI) ---
def _parse_json_safe(raw_text: str | None) -> dict | None:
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
    for m in [model_name, "gemini-3.5-flash-lite", "gemini-3.8-flash"]:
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

            # Jika sibuk/padat/model tidak tersedia, jeda sebentar lalu coba model cadangan berikutnya
            if e.code in (404, 429, 500, 503) and idx < len(candidate_models) - 1:
                time.sleep(1.0)
                continue
            if e.code == 429:
                raise HTTPException(status_code=429, detail="Kuota/batas permintaan API AI sementara penuh. Coba lagi sebentar.")
            if e.code == 503:
                raise HTTPException(status_code=503, detail="Server AI sedang sangat padat. Silakan klik 'Coba Lagi' beberapa detik lagi.")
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

    parsed = _parse_json_safe(text_output)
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


@app.post("/api/rekomendasi-ai/{record_id}")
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
        cached = _parse_json_safe(record.rekomendasi_ai)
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