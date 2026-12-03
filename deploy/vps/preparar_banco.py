"""Papéis e bancos do RaPA e do Keycloak, idempotente (serviço migracao).

Cria o que falta e reacerta as senhas a cada subida, com as senhas sorteadas pelo preparar.sh.
"""

import time
from pathlib import Path

import psycopg
from psycopg import sql

PASTAS = {"postgres": "/segredos-banco", "keycloak": "/segredos-keycloak", "dono": "/segredos-dono"}


def senha(nome: str) -> str:
    pasta = PASTAS.get(nome, "/segredos")
    return Path(pasta, nome).read_text(encoding="utf-8").strip()


PAPEIS = (
    ("rapa_owner", "dono", "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"),
    ("rapa_app", "app", "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"),
    ("rapa_dispatcher", "despachante", "NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE"),
    ("keycloak", "keycloak", "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"),
)
BANCOS = (("rapa", "rapa_owner"), ("keycloak", "keycloak"))


def conecta() -> psycopg.Connection:
    """Conecta como postgres; na primeira subida o banco pode ainda estar se preparando."""
    for tentativa in range(30):
        try:
            return psycopg.connect(
                host="banco",
                user="postgres",
                password=senha("postgres"),
                dbname="postgres",
                autocommit=True,
                connect_timeout=5,
            )
        except psycopg.OperationalError:
            if tentativa == 29:
                raise
            time.sleep(2)
    raise AssertionError("inalcançável")


with conecta() as conn:
    for papel, arquivo, atributos in PAPEIS:
        existe = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (papel,)).fetchone()
        verbo = "ALTER" if existe else "CREATE"
        conn.execute(
            sql.SQL(verbo + " ROLE {} LOGIN " + atributos + " PASSWORD {}").format(
                sql.Identifier(papel), sql.Literal(senha(arquivo))
            )
        )
    for banco, dono in BANCOS:
        existe = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (banco,)).fetchone()
        if not existe:
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(banco), sql.Identifier(dono)
                )
            )
print("papéis e bancos conferidos")
