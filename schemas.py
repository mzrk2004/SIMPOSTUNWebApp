from typing import Literal

from pydantic import BaseModel, Field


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
