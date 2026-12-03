"""O compose da VPS (``deploy/vps/docker-compose.yml``) e o código concordam.

O ambiente do serviço ``rapa`` (com o que ``ambiente.sh`` exporta a partir dos segredos)
passa pelas conferências da partida do servidor; o Keycloak, o Caddy e o RaPA usam o mesmo
endereço público; todo segredo lido é um segredo gerado; e o realm embutido é o de
``deploy/keycloak/realm-rapa.json``, só com o endereço público, o segredo do cliente da
interface e a troca de senha por e-mail desligada (a VPS não tem SMTP).

A interpolação das variáveis é a do Compose: ``${VAR}``, ``${VAR:-padrão}``,
``${VAR:?mensagem}`` e ``$$`` (um ``$`` literal).
"""

import json
import re
from collections.abc import Mapping
from functools import cache
from typing import Any

import pytest
import yaml

from rapa.server import ServerSettings, _check_ports
from tests.deploy.support import REPO

COMPOSE = REPO / "deploy" / "vps" / "docker-compose.yml"
REALM = REPO / "deploy" / "keycloak" / "realm-rapa.json"
#: O mesmo endereço do realm de exemplo: o realm embutido tem de ser igual a ele.
DOMINIO = "rapa.exemplo.test"
VARIAVEIS = {"RAPA_DOMINIO": DOMINIO, "RAPA_ADMIN_SENHA": "senha-de-mentira"}

_INTERPOLACAO = re.compile(r"\$\$|\$\{(\w+)(?::([-?])([^}]*))?\}")


def _interpola(texto: str, variaveis: Mapping[str, str] = VARIAVEIS) -> str:
    def troca(m: re.Match[str]) -> str:
        if m[0] == "$$":
            return "$"
        valor = variaveis.get(m[1], "")
        if not valor and m[2] == "?":
            raise AssertionError(f"{m[1]} é obrigatória: {m[3]}")
        return valor or (m[3] if m[2] == "-" else "")

    return _INTERPOLACAO.sub(troca, texto)


@cache
def _compose() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return data


def _servico(nome: str) -> dict[str, Any]:
    servico: dict[str, Any] = _compose()["services"][nome]
    return servico


def _ambiente(nome: str) -> dict[str, str]:
    return {k: _interpola(str(v)) for k, v in (_servico(nome).get("environment") or {}).items()}


def _config(nome: str) -> str:
    return _interpola(_compose()["configs"][nome]["content"])


def _segredos_gerados() -> set[str]:
    laco = re.search(r"for nome in ([\w ]+); do", _config("preparar"))
    assert laco is not None
    return set(laco[1].split())


def _exportados() -> dict[str, str]:
    """O que ``ambiente.sh`` exporta para o processo, com segredos de mentira."""
    script = _config("ambiente")
    nomes = set(re.findall(r"export (\w+)=", script))
    assert nomes == {
        "RAPA_DATABASE_URL",
        "RAPA_DISPATCHER_DATABASE_URL",
        "RAPA_OIDC_CLIENT_SECRET",
        "RAPA_CHAVE_WEBHOOKS",
        "RAPA_OWNER_DATABASE_URL",
    }
    segredo = "ab" * 32
    return {
        "RAPA_DATABASE_URL": f"postgresql://rapa_app:{segredo}@banco:5432/rapa",
        "RAPA_DISPATCHER_DATABASE_URL": f"postgresql://rapa_dispatcher:{segredo}@banco:5432/rapa",
        "RAPA_OIDC_CLIENT_SECRET": segredo,
        "RAPA_CHAVE_WEBHOOKS": segredo,
    }


def test_variaveis_obrigatorias() -> None:
    with pytest.raises(AssertionError, match="RAPA_DOMINIO"):
        _interpola(COMPOSE.read_text(encoding="utf-8"), {"RAPA_ADMIN_SENHA": "x"})
    with pytest.raises(AssertionError, match="RAPA_ADMIN_SENHA"):
        _interpola(COMPOSE.read_text(encoding="utf-8"), {"RAPA_DOMINIO": DOMINIO})


def test_o_servidor_aceita_o_ambiente_do_compose() -> None:
    env = {**_ambiente("rapa"), **_exportados()}
    settings = ServerSettings.from_env(env)
    _check_ports(settings, 8000)
    assert settings.public_url == f"https://{DOMINIO}"
    assert settings.jwt_issuer == f"https://{DOMINIO}/sso/realms/rapa"
    assert settings.oidc_redirect_uri == f"https://{DOMINIO}/auth/oidc/retorno"
    assert settings.executor == "local"
    assert settings.sessions_runner == "local"
    assert settings.dispatcher_database_url is not None
    assert settings.webhook_key is not None
    assert settings.cookie_secure
    assert not settings.dev
    assert _servico("rapa")["command"][-1] == "8000"


def test_toda_variavel_do_rapa_existe_no_codigo() -> None:
    lidas = {
        nome
        for arquivo in (REPO / "src" / "rapa").rglob("*.py")
        for nome in re.findall(r"RAPA_[A-Z0-9_]+", arquivo.read_text(encoding="utf-8"))
    }
    usadas = {nome for nome in {**_ambiente("rapa"), **_exportados()} if nome.startswith("RAPA_")}
    assert usadas - lidas == set()


def test_keycloak_caddy_e_rapa_no_mesmo_endereco() -> None:
    rapa, keycloak = _ambiente("rapa"), _ambiente("keycloak")
    assert keycloak["KC_HOSTNAME"] == f"https://{DOMINIO}{keycloak['KC_HTTP_RELATIVE_PATH']}"
    assert rapa["RAPA_JWT_ISSUER"] == f"{keycloak['KC_HOSTNAME']}/realms/rapa"
    assert rapa["RAPA_JWKS_URL"].startswith(f"{rapa['RAPA_JWT_ISSUER']}/")
    caddyfile = _config("caddyfile")
    assert f"handle {keycloak['KC_HTTP_RELATIVE_PATH']}/* {{" in caddyfile
    assert "reverse_proxy keycloak:8080" in caddyfile
    assert "reverse_proxy rapa:8000" in caddyfile
    rede = _servico("caddy")["networks"]["rapa"]
    # Só o Caddy informa o IP e o esquema do cliente, e o nome público cai nele por dentro.
    assert rapa["FORWARDED_ALLOW_IPS"] == rede["ipv4_address"]
    assert [_interpola(a) for a in rede["aliases"]] == [DOMINIO]


def test_todo_segredo_lido_e_gerado() -> None:
    lidos: set[str] = set()
    for nome in ("ambiente", "preparar_banco"):
        lidos |= set(re.findall(r"\$s/(\w+)", _config(nome)))
        lidos |= set(re.findall(r'senha\("(\w+)"\)', _config(nome)))
        lidos |= set(re.findall(r'"(\w+)",\s*"[A-Z ]+"\)', _config(nome)))
    for servico in ("banco", "keycloak"):
        texto = json.dumps(_servico(servico))
        lidos |= set(re.findall(r"/segredos/(\w+)", texto))
    assert lidos
    assert lidos <= _segredos_gerados()


def test_realm_embutido_e_o_do_keycloak() -> None:
    embutido = json.loads(_config("realm"))
    exemplo = json.loads(REALM.read_text(encoding="utf-8"))
    assert embutido.pop("resetPasswordAllowed") is False
    exemplo.pop("resetPasswordAllowed")
    clientes = {c["clientId"]: c for c in embutido["clients"]}
    interface = clientes["rapa-interface"]
    # O Keycloak troca ${RAPA_OIDC_SEGREDO} pelo ambiente na importação.
    assert interface.pop("secret") == "${RAPA_OIDC_SEGREDO}"
    for cliente in (*embutido["clients"], *exemplo["clients"]):
        cliente.pop("description")
    assert embutido == exemplo
