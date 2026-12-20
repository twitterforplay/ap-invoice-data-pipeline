from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str
    postgres_port: int
    default_vat_rate: Decimal
    rounding_tolerance: Decimal
    max_file_size_bytes: int
    sla_max_error_rate_pct: Decimal
    sla_max_ms_per_file: int
    data_dir: Path

    @classmethod
    def from_env(cls, data_dir_override: Path | None = None) -> Settings:
        base_dir = data_dir_override or Path(os.getenv("DATA_DIR", "data"))
        return cls(
            postgres_user=os.getenv("POSTGRES_USER", "ap_user"),
            postgres_password=os.getenv("POSTGRES_PASSWORD", "ap_pass_local_only"),
            postgres_db=os.getenv("POSTGRES_DB", "ap_invoices"),
            postgres_host=os.getenv("POSTGRES_HOST", "localhost"),
            postgres_port=int(os.getenv("POSTGRES_PORT", "5433")),
            default_vat_rate=Decimal(os.getenv("DEFAULT_VAT_RATE", "0.0700")),
            rounding_tolerance=Decimal(os.getenv("ROUNDING_TOLERANCE", "0.02")),
            max_file_size_bytes=int(os.getenv("MAX_FILE_SIZE_BYTES", "10485760")),
            sla_max_error_rate_pct=Decimal(os.getenv("SLA_MAX_ERROR_RATE_PCT", "15.0")),
            sla_max_ms_per_file=int(os.getenv("SLA_MAX_MS_PER_FILE", "500")),
            data_dir=base_dir,
        )

    @property
    def conninfo(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} "
            f"dbname={self.postgres_db} user={self.postgres_user} "
            f"password={self.postgres_password}"
        )

    @property
    def incoming_dir(self) -> Path:
        return self.data_dir / "incoming"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def quarantine_dir(self) -> Path:
        return self.data_dir / "quarantine"

    @property
    def duplicates_dir(self) -> Path:
        return self.data_dir / "duplicates"
