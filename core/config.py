import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
MODEL_PATH = BASE_DIR / "ml_models" / "rf_stunting_model.joblib"

SESSION_COOKIE_NAME = "simpos_session"
ONLINE_WINDOW_MINUTES = 5

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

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

BULAN_ID = [
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
]
