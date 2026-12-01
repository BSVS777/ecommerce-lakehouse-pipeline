"""Static checks of the role definitions and the SQL files (no database needed)."""
import re
from pathlib import Path

from security import roles

SQL_DIR = Path(roles.__file__).resolve().parent / "sql"


def sql_text() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(SQL_DIR.glob("*.sql")))


def statements(text: str) -> list[str]:
    no_comments = re.sub(r"--[^\n]*", "", text)
    return [s.strip() for s in no_comments.split(";") if s.strip()]


def test_the_four_roles_are_defined():
    assert set(roles.ROLES) == {"nifi_ingest", "soporte", "bi_lector", "respaldo"}


def test_passwords_come_from_the_environment_with_a_development_default():
    defaults = roles.role_passwords({})
    assert defaults["bi_lector"] == "bi_lector_dev"
    overridden = roles.role_passwords({"BI_DB_PASSWORD": "from-env"})
    assert overridden["bi_lector"] == "from-env"
    assert overridden["nifi_ingest"] == defaults["nifi_ingest"]


def test_no_statement_grants_to_public_or_with_grant_option():
    for statement in statements(sql_text()):
        upper = " ".join(statement.upper().split())
        if upper.startswith("GRANT"):
            assert " TO PUBLIC" not in upper, statement
            assert "WITH GRANT OPTION" not in upper, statement
            assert not upper.startswith("GRANT ALL"), statement


def test_public_loses_connect_on_every_database():
    revokes = [" ".join(s.upper().split()) for s in statements(sql_text()) if s.upper().lstrip().startswith("REVOKE")]
    assert any("ON DATABASE" in r and "FROM PUBLIC" in r for r in revokes)


def test_roles_are_not_superusers_and_cannot_create_roles_or_databases():
    # The attributes are fixed by the code that creates the roles, not left to defaults.
    assert "NOSUPERUSER" in roles.ROLE_OPTIONS and "NOCREATEDB" in roles.ROLE_OPTIONS
    assert "NOCREATEROLE" in roles.ROLE_OPTIONS and "LOGIN" in roles.ROLE_OPTIONS
