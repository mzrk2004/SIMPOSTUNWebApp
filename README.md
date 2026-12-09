# SIMPOS — Sistem Pemantauan Tumbuh Kembang Anak

**SIMPOS** adalah aplikasi web berbasis *Machine Learning* dan *Artificial Intelligence* yang dirancang untuk membantu kader Posyandu dan tenaga kesehatan dalam memantau tumbuh kembang balita (usia 0–60 bulan), mendeteksi dini risiko *stunting*, serta memberikan rekomendasi medis lanjutan secara cepat dan terstruktur.

---

## Fitur Utama

* **Klasifikasi Status Gizi (*Machine Learning*):** Memprediksi status gizi balita (TB/U) menggunakan model *Random Forest* yang telah dioptimalkan ke format ringan (`rf_stunting_model.json.gz`) sehingga dapat berjalan cepat di lingkungan *serverless* tanpa ketergantungan pustaka ML berat.
* **Implikasi Lanjutan & Saran Medis (Gemini AI):** Menghasilkan ringkasan klinis, tingkat prioritas (*Rutin*, *Perlu Pemantauan*, *Segera Rujuk*), tindak lanjut kader/orang tua, saran gizi harian, dan tanda bahaya berbasis pedoman **Permenkes No. 2 Tahun 2020** dan **KIA Kemenkes RI**. Hasil rekomendasi tersimpan otomatis di database.
* **Grafik Pertumbuhan KIA Interaktif:** Visualisasi kurva pertumbuhan tinggi/panjang badan balita berdasarkan jenis kelamin dan usia menggunakan Chart.js.
* **Manajemen Data Balita & Riwayat Pemeriksaan:** Pencatatan profil anak, riwayat pengukuran berkala, serta akses cepat ke saran AI yang telah tersimpan.
* **Dashboard Monitoring & Manajemen Pengguna:** Pemantauan trafik pengguna, status *online*, log aktivitas sistem, serta pengelolaan akun berbasis peran (*Admin* dan *Kader*).

---

## Arsitektur & Teknologi

| Komponen | Teknologi |
| :--- | :--- |
| **Backend** | Python, FastAPI, SQLAlchemy |
| **Frontend** | HTML5, Tailwind CSS, Vanilla JavaScript, Chart.js |
| **Database** | PostgreSQL (Supabase — *Transaction Pooler* port `6543`) / SQLite (Lokal) |
| **Machine Learning** | Random Forest (inferensi Python murni dari `rf_stunting_model.json.gz`) |
| **AI Engine** | Google Gemini API (`gemini-2.5-flash` dengan *fallback* otomatis) |
| **Deployment** | Vercel (*Serverless Python*) |

---

## Struktur Proyek

```text
web_app-ml/
├── ml_models/
│   └── rf_stunting_model.json.gz   # Model Random Forest terkompresi (Python murni)
├── static/
│   ├── login.html                  # Halaman masuk
│   ├── dashboard.html              # Dashboard monitoring & trafik
│   ├── data_anak.html              # Form pengukuran, grafik KIA, ML & Saran AI
│   ├── kelola_pengguna.html        # Manajemen akun (khusus Admin)
│   └── pengaturan_akun.html        # Pengaturan profil & kata sandi
├── database.py                     # Konfigurasi SQLAlchemy, model tabel, & seeding
├── main.py                         # Endpoint FastAPI, inferensi ML, & integrasi Gemini AI
├── requirements.txt                # Daftar dependensi Python
├── vercel.json                     # Konfigurasi routing & bundle Vercel
├── .env                            # Variabel lingkungan lokal (tidak di-push ke Git)
└── .gitignore
```

---

## Instalasi & Menjalankan di Lokal

### 1. Clone Repository
```bash
git clone https://github.com/USERNAME_KAMU/NAMA_REPO_KAMU.git
cd NAMA_REPO_KAMU
```

### 2. Buat & Aktifkan Virtual Environment
```bash
# Windows (PowerShell)
python -m venv venv
.\venv\Scripts\Activate.ps1

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependensi
```bash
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
```bash
uvicorn main:app --reload
```
Buka browser dan akses **`http://127.0.0.1:8000`**.

---

## Akun Bawaan (*Default*)

Saat aplikasi pertama kali dijalankan, tabel database dan dua akun bawaan akan dibuat secara otomatis:

| Peran | Username | Password |
| :--- | :--- | :--- |
| **Admin** | `admin` | `admin123` |
| **Kader Posyandu** | `kader` | `posyandu123` |

> **Catatan Keamanan:** Segera ubah kata sandi bawaan melalui menu **Pengaturan Akun** setelah aplikasi dideploy ke publik.

---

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

---

## Catatan Medis (*Disclaimer*)

Hasil klasifikasi *Machine Learning* dan rekomendasi yang dihasilkan oleh AI pada aplikasi SIMPOS bersifat **pendampingan awal** bagi kader Posyandu dan orang tua, serta **bukan pengganti diagnosis atau pemeriksaan medis langsung oleh dokter/tenaga kesehatan profesional**.