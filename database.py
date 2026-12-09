import base64
import hashlib
import hmac
import os
import secrets
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey, Text, text

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./SIMPOS.db")
SECRET_KEY = os.getenv("SECRET_KEY", "simpos-kunci-rahasia-lokal-ganti-saat-deploy")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    connect_args = {"prepare_threshold": None}
    if "sslmode=" not in DATABASE_URL:
        connect_args["sslmode"] = "require"
    engine = create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        connect_args=connect_args,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    password_enc = Column(String(255), nullable=True)
    nama_lengkap = Column(String(100), nullable=False)
    role = Column(String(20), nullable=False, default="kader")    # "admin" atau "kader"
    status = Column(String(20), nullable=False, default="aktif")  # "aktif" atau "nonaktif"
    last_login = Column(DateTime, nullable=True)
    last_seen = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    username = Column(String(50), nullable=False)
    nama_lengkap = Column(String(100), nullable=True)
    role = Column(String(20), nullable=True)
    action = Column(String(50), nullable=False, index=True)
    detail = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.now, index=True)


class AnakRecord(Base):
    __tablename__ = "anak"

    id = Column(Integer, primary_key=True, index=True)
    nama = Column(String(100), nullable=False, index=True)
    jenis_kelamin = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.now)


class BalitaRecord(Base):
    __tablename__ = "data_balita"

    id = Column(Integer, primary_key=True, index=True)
    anak_id = Column(Integer, ForeignKey("anak.id"), nullable=True, index=True)
    nama = Column(String(100), nullable=False)
    jenis_kelamin = Column(String(20), nullable=False)
    tanggal_pengukuran = Column(String(20), nullable=True)
    umur = Column(Integer, nullable=False)
    tinggi_badan = Column(Float, nullable=False)
    berat_badan = Column(Float, nullable=False)
    status_gizi = Column(String(50), nullable=False)
    keterangan = Column(String(100), nullable=True)
    rekomendasi_ai = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, key_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), key_hex)


def _derive_keystream(secret: str, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(secret.encode("utf-8") + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_password_for_admin(password: str) -> str:
    nonce = secrets.token_bytes(16)
    pt = password.encode("utf-8")
    ks = _derive_keystream(SECRET_KEY, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    return base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_password_for_admin(token: str | None) -> str:
    if not token:
        return ""
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        nonce, ct = raw[:16], raw[16:]
        ks = _derive_keystream(SECRET_KEY, nonce, len(ct))
        pt = bytes(a ^ b for a, b in zip(ct, ks))
        return pt.decode("utf-8")
    except Exception:
        return ""


def ensure_schema_updates():
    if DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            user_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()]
            if user_cols:
                if "role" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'kader'"))
                if "status" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'aktif'"))
                if "password_enc" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN password_enc VARCHAR(255)"))
                if "last_login" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN last_login DATETIME"))
                if "last_seen" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN last_seen DATETIME"))

            balita_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(data_balita)")).fetchall()]
            if balita_cols:
                if "anak_id" not in balita_cols:
                    conn.execute(text("ALTER TABLE data_balita ADD COLUMN anak_id INTEGER"))
                if "tanggal_pengukuran" not in balita_cols:
                    conn.execute(text("ALTER TABLE data_balita ADD COLUMN tanggal_pengukuran VARCHAR(20)"))
                if "rekomendasi_ai" not in balita_cols:
                    conn.execute(text("ALTER TABLE data_balita ADD COLUMN rekomendasi_ai TEXT"))


def migrate_existing_children():
    db = SessionLocal()
    try:
        orphan_records = db.query(BalitaRecord).filter(BalitaRecord.anak_id.is_(None)).all()
        for rec in orphan_records:
            anak = (
                db.query(AnakRecord)
                .filter(
                    AnakRecord.nama.ilike(rec.nama.strip()),
                    AnakRecord.jenis_kelamin == rec.jenis_kelamin,
                )
                .first()
            )
            if not anak:
                anak = AnakRecord(nama=rec.nama.strip(), jenis_kelamin=rec.jenis_kelamin)
                db.add(anak)
                db.flush()
            rec.anak_id = anak.id
            if not rec.tanggal_pengukuran and rec.created_at:
                rec.tanggal_pengukuran = rec.created_at.strftime("%Y-%m-%d")
        db.commit()
    finally:
        db.close()


def seed_default_users():
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.username == "admin").first()
        if not admin:
            db.add(User(
                username="admin",
                password_hash=hash_password("admin123"),
                password_enc=encrypt_password_for_admin("admin123"),
                nama_lengkap="Admin",
                role="admin",
                status="aktif",
            ))
        else:
            admin.role = "admin"
            if not admin.status:
                admin.status = "aktif"

        kader = db.query(User).filter(User.username == "kader").first()
        if not kader:
            db.add(User(
                username="kader",
                password_hash=hash_password("posyandu123"),
                password_enc=encrypt_password_for_admin("posyandu123"),
                nama_lengkap="Ibu Tuti",
                role="kader",
                status="aktif",
            ))
        else:
            if kader.nama_lengkap == "Kader Posyandu":
                kader.nama_lengkap = "Ibu Tuti"
            kader.role = "kader"
            if not kader.status:
                kader.status = "aktif"
            if not kader.password_enc and verify_password("posyandu123", kader.password_hash):
                kader.password_enc = encrypt_password_for_admin("posyandu123")

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    finally:
        db.close()


def init_db():
    Base.metadata.create_all(bind=engine)
    ensure_schema_updates()
    migrate_existing_children()
    seed_default_users()