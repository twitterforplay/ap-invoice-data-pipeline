from __future__ import annotations

from pathlib import Path

from src.config import Settings
from src.generate_docs import generate_mock_batch
from src.pipeline import run_pipeline


def test_dry_run_batch_accounting_and_gitkeep_preservation(tmp_path: Path) -> None:
    settings = Settings.from_env(data_dir_override=tmp_path)
    settings.incoming_dir.mkdir(parents=True, exist_ok=True)
    gitkeep = settings.incoming_dir / ".gitkeep"
    gitkeep.write_text("", encoding="utf-8")

    # Option A default: Red SLA Anomaly Batch (18.75% > 15.0%)
    generate_mock_batch(settings.incoming_dir, seed=42, healthy=False)
    summary = run_pipeline(settings, dry_run=True)

    assert gitkeep.exists()
    assert summary["total_files"] == 80
    assert summary["processed_count"] == 62
    assert summary["duplicate_count"] == 3
    assert summary["quarantined_count"] == 15
    assert summary["sla_breached"] is True

    # --healthy mode (< 15.0% SLA)
    generate_mock_batch(settings.incoming_dir, seed=42, healthy=True)
    healthy_summary = run_pipeline(settings, dry_run=True)
    assert healthy_summary["sla_breached"] is False


def test_oversized_file_blocked_by_file_guard(tmp_path: Path) -> None:
    settings = Settings.from_env(data_dir_override=tmp_path)
    settings.incoming_dir.mkdir(parents=True, exist_ok=True)
    oversized = settings.incoming_dir / "huge_payload.json"
    oversized.write_bytes(b"{" + b" " * (settings.max_file_size_bytes + 1) + b"}")

    summary = run_pipeline(settings, dry_run=True)
    assert summary["total_files"] == 1
    assert summary["quarantined_count"] == 1
    assert summary["processed_count"] == 0
