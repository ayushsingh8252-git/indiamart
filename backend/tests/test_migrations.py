import subprocess


def test_models_match_migrations():
    result = subprocess.run(["alembic", "check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_downgrade_and_upgrade():
    subprocess.run(["alembic", "downgrade", "base"], check=True)
    subprocess.run(["alembic", "upgrade", "head"], check=True)
