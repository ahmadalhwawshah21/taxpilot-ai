"""Data extraction: routes each uploaded file to the right reader (Phase 3, challenge 01)."""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

REQUIRED_COLUMNS = ["invoice_id", "date", "type", "party", "category", "amount"]
OPTIONAL_COLUMNS = ["party_tax_id", "stated_tax"]

# Accept common header spellings (English / Arabic) and map them to our schema.
COLUMN_ALIASES = {
    "invoice": "invoice_id", "invoice no": "invoice_id", "invoice_no": "invoice_id", "رقم الفاتورة": "invoice_id",
    "التاريخ": "date", "invoice_date": "date",
    "kind": "type", "النوع": "type",
    "customer": "party", "supplier": "party", "الجهة": "party",
    "tax_id": "party_tax_id", "الرقم الضريبي": "party_tax_id",
    "التصنيف": "category",
    "net_amount": "amount", "المبلغ": "amount",
    "tax": "stated_tax", "الضريبة": "stated_tax",
}


class ExtractionError(Exception):
    """Raised when a file cannot be turned into invoice records."""


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename = {}
    for col in df.columns:
        key = str(col).strip().lower()
        rename[col] = COLUMN_ALIASES.get(key, COLUMN_ALIASES.get(str(col).strip(), key))
    df = df.rename(columns=rename)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ExtractionError(f"Missing required columns: {', '.join(missing)}")
    for col in OPTIONAL_COLUMNS:
        if col not in df.columns:
            df[col] = None
    return df[REQUIRED_COLUMNS + OPTIONAL_COLUMNS]


def read_invoices(source, filename: str | None = None) -> pd.DataFrame:
    """Read invoices from a path or uploaded bytes. Chooses the reader by file extension."""
    name = filename or str(source)
    suffix = Path(name).suffix.lower()
    data = source
    if isinstance(source, (bytes, bytearray)):
        data = io.BytesIO(source)
    try:
        if suffix in (".xlsx", ".xls"):
            df = pd.read_excel(data)
        elif suffix == ".csv":
            df = pd.read_csv(data)
        elif suffix == ".json":
            df = pd.read_json(data)
        else:
            raise ExtractionError(
                f"Unsupported file type '{suffix or 'unknown'}'. Upload .xlsx, .csv or .json "
                "(PDF extraction is a remaining task)."
            )
    except ExtractionError:
        raise
    except Exception as exc:  # corrupt file, wrong encoding, empty sheet …
        raise ExtractionError(f"Could not read '{Path(name).name}': {exc}") from exc

    if df.empty:
        raise ExtractionError(f"'{Path(name).name}' contains no rows.")
    df = _normalise_columns(df)
    df["source_file"] = Path(name).name
    return df
