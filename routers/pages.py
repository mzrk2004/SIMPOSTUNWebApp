from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from core.config import STATIC_DIR
from core.security import get_db, get_logged_in_user

router = APIRouter(tags=["Pages"])


@router.get("/login")
def serve_login(request: Request, db: Session = Depends(get_db)):
    if get_logged_in_user(request, db, touch_last_seen=False):
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(STATIC_DIR / "login.html")


@router.get("/")
@router.get("/dashboard")
def serve_dashboard(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "dashboard.html")


@router.get("/data-anak")
def serve_data_anak(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "data_anak.html")


@router.get("/kelola-pengguna")
def serve_kelola_pengguna(request: Request, db: Session = Depends(get_db)):
    user = get_logged_in_user(request, db, touch_last_seen=True)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user.role != "admin":
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(STATIC_DIR / "kelola_pengguna.html")


@router.get("/pengaturan-akun")
def serve_pengaturan_akun(request: Request, db: Session = Depends(get_db)):
    if not get_logged_in_user(request, db, touch_last_seen=True):
        return RedirectResponse(url="/login", status_code=302)
    return FileResponse(STATIC_DIR / "pengaturan_akun.html")
