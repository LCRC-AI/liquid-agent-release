from __future__ import annotations

from pathlib import Path

from liquidbiopsy_agent.config import Config
from liquidbiopsy_agent.pipeline.pipeline import build_pipeline


def test_bed_cohort_pipeline_accepts_plain_bed_directory(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "sample_A.bed").write_text(
        "chr1\t100\t180\tfrag_a\t1\n"
        "chr1\t240\t310\tfrag_b\t1\n"
        "chr2\t500\t610\tfrag_c\t1\n",
        encoding="utf-8",
    )

    cfg = Config.load(Path("configs/default.yaml"))
    pipeline = build_pipeline(input_dir, tmp_path / "runs", cfg, instruction="pytest smoke")
    records = pipeline.run()

    assert all(record.status == "SUCCESS" for record in records.values())
    assert (pipeline.run_dir / "features" / "merged" / "features_table.parquet").exists()
    assert (pipeline.run_dir / "analysis" / "cohort_summary.json").exists()
    assert (pipeline.run_dir / "reports" / "report.html").exists()
