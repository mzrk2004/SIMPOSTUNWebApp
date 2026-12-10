import hashlib
import hmac
from datetime import datetime

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from core.config import SESSION_COOKIE_NAME
from database import SECRET_KEY, ActivityLog, SessionLocal, User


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


def create_session_token(username: str) -> str:
    sig = hmac.new(
        SECRET_KEY.encode("utf-8"),
        username.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{username}.{sig}"


def verify_session_token(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    username, sig = token.rsplit(".", 1)
    expected = hmac.new(
        SECRET_KEY.encode("utf-8"),
        username.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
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
