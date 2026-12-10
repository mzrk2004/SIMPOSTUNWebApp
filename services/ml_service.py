import joblib
import numpy as np

from core.config import MODEL_PATH, PERMENKES_MAP

if not MODEL_PATH.exists():
    raise FileNotFoundError(f"File model tidak ditemukan di {MODEL_PATH}")

_bundle = joblib.load(MODEL_PATH)
model = _bundle["model"]
gender_map = _bundle["gender_map"]
inv_label_map = _bundle["inv_label_map"]
feature_cols = _bundle["feature_cols"]


def encode_gender(jk: str) -> int:
    jk_clean = jk.strip().lower()
    if jk_clean in gender_map:
        return gender_map[jk_clean]
    for k, v in gender_map.items():
        if str(k).strip().lower() == jk_clean:
            return v
    raise ValueError(f"Jenis kelamin '{jk}' tidak sesuai gender_map: {list(gender_map.keys())}")


def build_feature_array(
    umur: int,
    jk_encoded: int,
    tinggi_badan: float,
    berat_badan: float,
) -> np.ndarray:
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
    return np.array([values], dtype=float)


def predict_status_gizi(
    umur: int,
    jenis_kelamin: str,
    tinggi_badan: float,
    berat_badan: float,
) -> tuple[str, str]:
    jk_encoded = encode_gender(jenis_kelamin)
    X_input = build_feature_array(
        umur=umur,
        jk_encoded=jk_encoded,
        tinggi_badan=tinggi_badan,
        berat_badan=berat_badan,
    )

    raw_pred = model.predict(X_input)[0]
    raw_pred_val = raw_pred.item() if hasattr(raw_pred, "item") else raw_pred
    status_gizi = str(
        inv_label_map.get(raw_pred_val, inv_label_map.get(str(raw_pred_val), raw_pred_val))
    )
    keterangan = PERMENKES_MAP.get(status_gizi.lower(), status_gizi)
    return status_gizi, keterangan
