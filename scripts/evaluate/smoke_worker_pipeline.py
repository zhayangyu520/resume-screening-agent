"""离线 Worker 全链路冒烟：真实 WP-01 数据 -> WP-02/03 -> WP-04/05 -> 数据库落库。"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.models import Base
from app.models.job import Job, JobVersion
from app.models.resume import ResumeBatch, StoredFile
from app.models.screening import Evidence, ScreeningResult
from app.schemas.contracts import ScreeningTaskCreate, UserRole
from app.services.auth import create_user
from app.services.jd import parse_jd
from app.services.screening_runner import execute_screening_task
from app.services.screening_tasks import create_task, list_task_results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    args = parser.parse_args()
    data_dir: Path = args.data_dir
    jd_path = data_dir / "jds" / "jd_01_java_backend.md"
    jd_raw = jd_path.read_text(encoding="utf-8")

    settings.task_dispatch_enabled = False
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        user = create_user(db, "smoke_recruiter", "StrongPass123", UserRole.RECRUITER)
        job_code = "JOB-SMOKE-001"
        parsed_jd = parse_jd(jd_raw, job_id=jd_path.stem.upper(), version_no=1)
        job = Job(job_code=job_code, title="Java 后端开发工程师", created_by=user.id)
        db.add(job)
        db.flush()
        job_version = JobVersion(
            job_id=job.id,
            version_no=1,
            jd_raw=jd_raw,
            parsed_jd_json=parsed_jd.model_dump(mode="json"),
            rule_version="rules-v1",
            is_active=True,
            created_by=user.id,
        )
        batch = ResumeBatch(
            batch_code="BATCH-SMOKE-001",
            job_id=job.id,
            created_by=user.id,
            status="created",
        )
        db.add_all([job_version, batch])
        db.flush()

        resume_dir = data_dir / "resumes"
        paths = sorted(
            p for p in resume_dir.iterdir() if p.suffix.lower() in {".pdf", ".docx", ".md"}
        )
        contents: dict[str, bytes] = {}
        for index, path in enumerate(paths, start=1):
            object_key = f"smoke/{path.name}"
            contents[object_key] = path.read_bytes()
            db.add(
                StoredFile(
                    file_code=f"FILE-SMOKE-{index:03d}",
                    batch_id=batch.id,
                    original_name=path.name,
                    object_key=object_key,
                    sha256=f"{index:064x}",
                    size_bytes=len(contents[object_key]),
                    mime_type="application/octet-stream",
                    upload_status="stored",
                    uploaded_by=user.id,
                )
            )
        db.commit()

        task = create_task(
            db,
            ScreeningTaskCreate(
                job_code=job_code,
                job_version_no=1,
                batch_code=batch.batch_code,
                weight_profile_id="weights-v1",
                idempotency_key="smoke-worker-0001",
            ),
            user.id,
        )
        summary = execute_screening_task(
            db,
            task.id,
            file_reader=contents.__getitem__,
        )
        page = list_task_results(db, task.task_code, page_size=100)
        statuses = Counter(item.eligibility.value for item in page.items)
        evidence_count = int(db.scalar(select(func.count()).select_from(Evidence)) or 0)
        result_count = int(db.scalar(select(func.count()).select_from(ScreeningResult)) or 0)
        print(
            "WORKER_SMOKE",
            f"task={summary.task_code}",
            f"status={summary.status}",
            f"files={summary.total}",
            f"results={result_count}",
            f"evidence_rows={evidence_count}",
            f"eligibility={dict(statuses)}",
        )
        for item in page.items[:3]:
            score = item.scores.total_score if item.scores else None
            print(
                "TOP",
                item.candidate_code,
                item.eligibility.value,
                f"score={score}",
                f"coverage={item.evidence_coverage}",
            )
        assert summary.status == "completed"
        assert summary.total == len(paths)
        assert result_count == len(paths)
        assert evidence_count > 0
        assert page.items and page.items[0].scores is not None
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


if __name__ == "__main__":
    main()