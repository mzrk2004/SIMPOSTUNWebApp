from fastapi import FastAPI, Request

from database import init_db
from routers import admin, anak, auth, pages, pengukuran, stats

app = FastAPI(title="SIMPOS — Sistem Pemantauan Tumbuh Kembang Anak")


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


init_db()

app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(stats.router)
app.include_router(anak.router)
app.include_router(pengukuran.router)
