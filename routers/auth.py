import os
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.config import SESSION_COOKIE_NAME
from core.security import (
    create_session_token,
    get_db,
    get_logged_in_user,
    log_activity,
    require_login,
)
from database import User, encrypt_password_for_admin, hash_password, verify_password
from schemas import LoginInput, PasswordUpdateInput, ProfileUpdateInput

router = APIRouter(prefix="/api", tags=["Auth & Akun"])


@router.get("/me")
def get_me(current_user: User = Depends(require_login)):
    return {
        "id": current_user.id,
        "username": current_user.username,
        "nama_lengkap": current_user.nama_lengkap,
        "role": current_user.role,
        "status": current_user.status,
    }


@router.put("/me/profile")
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


@router.put("/me/password")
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


@router.post("/login")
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


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    user = get_logged_in_user(request, db, touch_last_seen=False)
    if user:
        log_activity(db, "logout", "Keluar dari SIMPOS", user=user)
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"message": "Berhasil keluar"}
