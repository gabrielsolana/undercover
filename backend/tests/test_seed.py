import shutil
from contextlib import closing

from backend import seed
from backend.db import connect


def test_seed_reads_only_the_named_files(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for file_name in seed.SOURCES.values():
        shutil.copy(seed.DATA / file_name, data)
    monkeypatch.setattr(seed, "DATA", data)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))

    with closing(connect()) as db:
        counts = seed.seed(db)

    assert counts == {"customers": 49, "policies": 50, "handlers": 3, "claims": 25}
    assert not any("evals" in name or "security" in name for name in seed.SOURCES)


def test_seed_resets_the_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    with closing(connect()) as db:
        seed.seed(db)
        db.execute("UPDATE claims SET status = 'decided'")
        db.commit()
        seed.seed(db)
        statuses = {row[0] for row in db.execute("SELECT status FROM claims")}
    assert statuses == {"waiting"}


def test_main_reports_what_it_seeded(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    seed.main()
    assert capsys.readouterr().out.startswith(
        "Seeded 25 claims, 50 policies, 49 customers and 3 handlers"
    )
