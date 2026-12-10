# SIMPOSTUN — Sistem Screening Stunting pada Balita

**SIMPOSTUN** adalah aplikasi web berbasis *Machine Learning* dan *Artificial Intelligence* yang dirancang untuk membantu kader Posyandu dan tenaga kesehatan dalam memantau tumbuh kembang balita (usia 0–60 bulan), mendeteksi dini risiko *stunting*, serta memberikan rekomendasi medis lanjutan secara cepat dan terstruktur.

## Fitur Utama

* **Klasifikasi Status Gizi (*Machine Learning*):** Memprediksi status gizi balita (TB/U) berdasarkan umur, jenis kelamin, tinggi badan, dan berat badan menggunakan model *Random Forest* (`rf_stunting_model.joblib`, dengan opsi format ringan `rf_stunting_model.json.gz` untuk kebutuhan *serverless* dengan batas ukuran *bundle*).
* **Implikasi Lanjutan & Saran Medis (Gemini AI):** Menghasilkan ringkasan klinis, tingkat prioritas (*Rutin*, *Perlu Pemantauan*, *Segera Rujuk*), tindakan segera, saran gizi harian, dan tanda bahaya berbasis pedoman **Permenkes No. 2 Tahun 2020** dan **KIA Kemenkes RI**. Hasil rekomendasi tersimpan otomatis di database.
* **Grafik Pertumbuhan KIA Interaktif:** Visualisasi kurva pertumbuhan tinggi/panjang badan balita berdasarkan jenis kelamin dan usia menggunakan Chart.js.
* **Manajemen Data Balita & Riwayat Pemeriksaan:** Pencatatan profil anak, pencarian cerdas (*exact*, *partial*, dan *fuzzy matching*), riwayat pengukuran berkala, serta akses cepat ke saran AI yang telah tersimpan.
* **Dashboard Monitoring & Manajemen Pengguna:** Pemantauan trafik pengguna, status *online*, log aktivitas sistem, statistik tren stunting 6 bulan terakhir, serta pengelolaan akun berbasis peran (*Admin* dan *Kader*).

## Arsitektur & Teknologi

| Komponen | Teknologi |
| :--- | :--- |
| **Backend** | Python, FastAPI (modular dengan `APIRouter`), SQLAlchemy, Pydantic |
| **Frontend** | HTML5, Tailwind CSS, Vanilla JavaScript, Chart.js |
| **Database** | PostgreSQL (Supabase — *Transaction Pooler* port `6543`) / SQLite (Lokal) |
| **Machine Learning** | Random Forest (`scikit-learn` + `joblib` / `numpy`, atau inferensi Python murni `.json.gz`) |
| **AI Engine** | Google Gemini API (`gemini-2.5-flash` dengan *fallback* otomatis ke `gemini-2.5-flash-lite` & `gemini-2.0-flash`) |
| **Deployment** | Vercel (*Serverless Python*) |

## Struktur Proyek

```text
web_app-ml/
├── core/
│   ├── __init__.py
│   ├── config.py                   # Path dasar, konstanta sesi, pemetaan Permenkes & label
│   └── security.py                 # Koneksi DB (get_db), autentikasi cookie HMAC, hak akses & log
├── routers/
│   ├── __init__.py
│   ├── pages.py                    # Route halaman HTML (/login, /, /data-anak, dll.)
│   ├── auth.py                     # Endpoint autentikasi, profil, & ubah kata sandi (/api/login, /api/me)
│   ├── admin.py                    # Monitoring trafik & CRUD akun kader (/api/admin/traffic, /api/users)
│   ├── stats.py                    # Statistik & tren stunting balita (/api/kader/stunting-stats)
│   ├── anak.py                     # Manajemen & pencarian profil anak (/api/anak)
│   └── pengukuran.py               # Prediksi ML, riwayat pengukuran, & saran AI (/api/prediksi, /api/riwayat)
├── services/
│   ├── __init__.py
│   ├── ml_service.py               # Pemuatan model Random Forest & inferensi status gizi
│   └── ai_service.py               # Integrasi Gemini API untuk rekomendasi klinis
├── ml_models/
│   └── rf_stunting_model.joblib    # Model Random Forest terlatih (atau rf_stunting_model.json.gz)
├── static/
│   ├── login.html                  # Halaman masuk
│   ├── dashboard.html              # Dashboard monitoring & trafik
│   ├── data_anak.html              # Form pengukuran, grafik KIA, ML & Saran AI
│   ├── kelola_pengguna.html        # Manajemen akun kader (khusus Admin)
│   └── pengaturan_akun.html        # Pengaturan profil & kata sandi
├── main.py                         # Entrypoint FastAPI, middleware no-cache, & registrasi router
├── database.py                     # Konfigurasi SQLAlchemy, model tabel ORM, enkripsi, & seeding
├── schemas.py                      # Skema validasi request Pydantic
├── requirements.txt                # Daftar dependensi Python
├── vercel.json                     # Konfigurasi routing & bundle Vercel
├── .env                            # Variabel lingkungan lokal (tidak di-push ke Git)
└── .gitignore
```

## Instalasi & Menjalankan di Lokal

### 1. Clone Repository

```powershell
git clone https://github.com/USERNAME_KAMU/NAMA_REPO_KAMU.git
cd NAMA_REPO_KAMU
```

### 2. Buat & Aktifkan Virtual Environment

```powershell
# Windows (PowerShell)
python -m venv venv
.\venv\Scripts\Activate.ps1

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependensi

```powershell
pip install -r requirements.txt
pip install uvicorn
```

### 4. Konfigurasi File `.env`

Buat file `.env` di folder root proyek lalu isi variabel berikut:

```env
# Gunakan SQLite untuk lokal, atau URI Transaction Pooler Supabase untuk PostgreSQL
DATABASE_URL=sqlite:///./SIMPOS.db

# API Key dari Google AI Studio (https://aistudio.google.com/apikey)
GEMINI_API_KEY=masukkan_api_key_gemini_anda
GEMINI_MODEL=gemini-2.5-flash

# Kunci acak untuk enkripsi cookie sesi
SECRET_KEY=ganti_dengan_string_acak_panjang
```

### 5. Jalankan Server Lokal

```powershell
uvicorn main:app --reload
```

Buka browser dan akses **`http://127.0.0.1:8000`** (atau **`http://127.0.0.1:8000/docs`** untuk melihat dokumentasi interaktif API).

## Akun Bawaan (*Default*)

Saat aplikasi pertama kali dijalankan, tabel database dan dua akun bawaan akan dibuat secara otomatis:

| Peran | Username | Password |
| :--- | :--- | :--- |
| **Admin** | `admin` | `admin123` |
| **Kader Posyandu** | `kader` | `posyandu123` |

> **Catatan Keamanan:** Segera ubah kata sandi bawaan melalui menu **Pengaturan Akun** setelah aplikasi dideploy ke publik.

## Panduan Deployment (Supabase + Vercel)

1. **Siapkan Database di Supabase:**
   * Buat proyek baru di [Supabase](https://supabase.com).
   * Salin *Connection String* menggunakan metode **Transaction Pooler** (port `6543`).

2. **Deploy ke Vercel:**
   * Hubungkan repositori GitHub proyek ini ke [Vercel](https://vercel.com).
   * Masuk ke menu **Environment Variables** pada proyek Vercel, lalu tambahkan keempat variabel berikut untuk *Production*:
     * `DATABASE_URL`
     * `GEMINI_API_KEY`
     * `GEMINI_MODEL` (`gemini-2.5-flash`)
     * `SECRET_KEY`
   * Klik **Deploy** (atau **Redeploy** jika variabel ditambahkan setelah *build* pertama).

> **Catatan Ukuran Bundle Vercel:** Jika menggunakan model `.joblib` (`scikit-learn` + `numpy`) menyebabkan ukuran *bundle* melewati batas 500 MB pada *Serverless Function* Vercel, gunakan format model terkompresi (`rf_stunting_model.json.gz`) dan sesuaikan `services/ml_service.py` agar berjalan dengan Python murni tanpa pustaka ML berat.

## Catatan Medis (*Disclaimer*)

Hasil klasifikasi *Machine Learning* dan rekomendasi yang dihasilkan oleh AI pada aplikasi SIMPOS bersifat **pendampingan awal** bagi kader Posyandu dan orang tua, serta **bukan pengganti diagnosis atau pemeriksaan medis langsung oleh dokter/tenaga kesehatan profesional**.