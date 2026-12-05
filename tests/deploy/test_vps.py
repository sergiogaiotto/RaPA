"""O RaPA numa VPS: o ``docker-compose.yml`` da raiz, a imagem de ``deploy/vps`` e o código.

- O compose serve ao Gerenciador Docker da Hostinger (Compose por URL): fica na raiz, cabe no
  limite de 8192 caracteres da API, sobe sem nenhuma variável (a tela não tem onde
  defini-las), sem ``name:`` (o projeto é o do painel) e só com imagens prontas (o painel não
  constrói nada).
- A imagem (``deploy/vps/Dockerfile``) leva os scripts, o Caddyfile e o realm, e o workflow
  ``imagem-vps.yml`` a publica com o nome que o compose baixa.
- O ambiente do serviço ``rapa`` (o da imagem, o do compose e o que o ``ambiente.sh`` de
  verdade exporta a partir dos segredos e do endereço público) passa pelas conferências da
  partida do servidor; como root, o script põe o endereço no ``/etc/hosts`` apontando para o
  Caddy e desce para o 10001.
- O trecho do ``preparar.sh`` que decide o endereço público normaliza e recusa o que deve.
- Keycloak, Caddy e RaPA usam o mesmo endereço; cada arquivo que um contêiner lê está no
  volume que ele monta, e o ``preparar`` o põe lá.
- O realm é o de ``deploy/keycloak/realm-rapa.json``, só com o endereço público e o segredo do
  cliente da interface (lidos pelo Keycloak do ambiente na importação), a troca de senha por
  e-mail desligada (a VPS não tem SMTP) e o tema de login ``rapa``, que a imagem leva e o
  ``preparar`` põe no volume que o Keycloak monta como esse tema.

A interpolação das variáveis é a do Compose: ``${VAR}``, ``${VAR:-padrão}``,
``${VAR:?mensagem}`` e ``$$`` (um ``$`` literal).
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml

from rapa.control.auth import JwtSettings
from rapa.control.backends import StorageKind, VaultKind
from rapa.server import ServerSettings, _check_ports
from tests.deploy.support import REPO

COMPOSE = REPO / "docker-compose.yml"
VPS = REPO / "deploy" / "vps"
DOCKERFILE = VPS / "Dockerfile"
WORKFLOW = REPO / ".github" / "workflows" / "imagem-vps.yml"
REALM = REPO / "deploy" / "keycloak" / "realm-rapa.json"
TEMA = VPS / "tema-keycloak"
IMAGEM = "ghcr.io/sergiogaiotto/rapa-vps:${RAPA_VERSAO:-main}"
#: O ``content`` de um projeto na API do Gerenciador Docker da Hostinger (maxLength).
LIMITE_HOSTINGER = 8192
#: O mesmo endereço do realm de exemplo: o realm da imagem tem de ser igual a ele.
DOMINIO = "rapa.exemplo.test"

_INTERPOLACAO = re.compile(r"\$\$|\$\{(\w+)(?::([-?])([^}]*))?\}")
_ETC_RAPA = re.compile(r"/etc/rapa/([\w.-]+)")


def _interpola(texto: str, variaveis: Mapping[str, str] | None = None) -> str:
    variaveis = variaveis or {}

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


def _arquivo(nome: str) -> str:
    return (VPS / nome).read_text(encoding="utf-8")


@cache
def _dockerfile() -> list[str]:
    """As instruções do Dockerfile, com as continuações de linha juntadas e sem comentários."""
    texto = re.sub(r"\\\n", " ", DOCKERFILE.read_text(encoding="utf-8"))
    return [linha.strip() for linha in texto.splitlines() if linha.strip()[:1] not in ("", "#")]


def _instrucao(nome: str) -> str:
    [linha] = [i for i in _dockerfile() if i.split()[0] == nome]
    return linha[len(nome) :].strip()


def _ambiente_da_imagem() -> dict[str, str]:
    return dict(item.split("=", 1) for item in shlex.split(_instrucao("ENV")))


def _copiados() -> list[str]:
    """O que a imagem copia para /etc/rapa: arquivos e pastas (uma pasta com o próprio nome)."""
    copiados: list[str] = []
    for linha in _dockerfile():
        if linha.split()[0] != "COPY":
            continue
        *origens, destino = linha.removeprefix("COPY").split()
        if destino == "/etc/rapa/":
            # Uma pasta aqui teria só o conteúdo copiado, solto em /etc/rapa.
            assert all((VPS / origem).is_file() for origem in origens), linha
        else:
            assert origens == [destino.removeprefix("/etc/rapa/").rstrip("/")], linha
        copiados += origens
    return copiados


def _montagens(servico: str) -> dict[str, str]:
    """Pasta no contêiner → volume nomeado (só os volumes do compose)."""
    volumes = set(_compose()["volumes"])
    saida: dict[str, str] = {}
    for item in _servico(servico).get("volumes", []):
        origem, destino = item.split(":")[:2]
        if origem in volumes:
            saida[destino] = origem
    return saida


def _volume_de(servico: str, caminho: str) -> str:
    """O volume que guarda ``caminho`` no contêiner do serviço (a montagem mais longa)."""
    montagens = _montagens(servico)
    pastas = [p for p in montagens if caminho.startswith(p + "/")]
    assert pastas, f"{servico} não monta nada que guarde {caminho}"
    return montagens[max(pastas, key=len)]


def _scripts(servico: str) -> list[str]:
    """Os arquivos de /etc/rapa que o serviço roda: o ponto de entrada (o da imagem, se o
    compose não o troca), o comando e o que esses scripts chamam."""
    dados = _servico(servico)
    if dados["image"] != IMAGEM:
        return []
    entrada = dados.get("entrypoint", json.loads(_instrucao("ENTRYPOINT")))
    pendentes = _ETC_RAPA.findall(json.dumps([entrada, dados.get("command")]))
    nomes: list[str] = []
    while pendentes:
        nome = pendentes.pop(0)
        if nome not in nomes:
            nomes.append(nome)
            pendentes += _ETC_RAPA.findall(_arquivo(nome))
    return nomes


def _gerados() -> dict[str, set[str]]:
    """Volume → arquivos que o ``preparar`` põe nele."""
    script = _arquivo("preparar.sh")
    gerados: dict[str, set[str]] = {}
    for nome, destinos in re.findall(r"^garante (\w+) (.+)$", script, re.M):
        for destino in destinos.split():
            gerados.setdefault(_volume_de("preparar", f"{destino}/{nome}"), set()).add(nome)
    for linha in script.splitlines():
        escrita = re.search(r"(?:> |install -m \d+ \S+ )(/[\w/.-]+)\s*$", linha)
        if escrita:
            nome = escrita[1].rsplit("/", 1)[1]
            gerados.setdefault(_volume_de("preparar", escrita[1]), set()).add(nome)
    return gerados


def _roda_ambiente(
    tmp_path: Path,
    comando: str,
    extra: Mapping[str, str] | None = None,
    endereco: str | None = None,
) -> tuple[str, Path]:
    """Executa o ``ambiente.sh`` de verdade com o ambiente do serviço ``rapa`` (o da imagem e o
    do compose) e segredos e endereço de mentira. Sem ``endereco``, só o nome, como gravava o
    ``preparar`` de antes do ``RAPA_PORTA_HTTP``."""
    segredos, publico, dono = tmp_path / "segredos", tmp_path / "publico", tmp_path / "dono"
    for pasta in (segredos, publico, dono):
        pasta.mkdir()
    for nome in ("app", "despachante", "oidc", "webhooks"):
        (segredos / nome).write_text("ab" * 32 + "\n", encoding="utf-8")
    (dono / "dono").write_text("cd" * 32 + "\n", encoding="utf-8")
    dominio = urlsplit(endereco).hostname if endereco else DOMINIO
    (publico / "dominio").write_text(f"{dominio}\n", encoding="utf-8")
    if endereco:
        (publico / "endereco").write_text(f"{endereco}\n", encoding="utf-8")
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1\tlocalhost\n", encoding="utf-8")
    script = tmp_path / "ambiente.sh"
    shutil.copyfile(VPS / "ambiente.sh", script)
    for pasta in (tmp_path, segredos, publico, dono):
        pasta.chmod(0o755)
    for arquivo in (*segredos.iterdir(), *publico.iterdir(), *dono.iterdir(), script):
        arquivo.chmod(0o644)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        **_ambiente_da_imagem(),
        **_ambiente("rapa"),
        "RAPA_SEGREDOS": str(segredos),
        "RAPA_PUBLICO": str(publico),
        "RAPA_SEGREDOS_DONO": str(dono),
        "RAPA_ARQUIVO_HOSTS": str(hosts),
        **(extra or {}),
    }
    saida = subprocess.run(  # noqa: S603 - o sh do PATH com o script do repositório
        ["sh", str(script), "sh", "-c", comando],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return saida.stdout, hosts


def _exportado(
    tmp_path: Path, extra: Mapping[str, str] | None = None, endereco: str | None = None
) -> dict[str, str]:
    saida, _ = _roda_ambiente(tmp_path, "env -0", extra, endereco)
    return dict(linha.split("=", 1) for linha in saida.split("\0") if "=" in linha)


def test_cabe_na_hostinger_e_sobe_sem_variaveis_nem_nome_de_projeto() -> None:
    texto = COMPOSE.read_text(encoding="utf-8")
    assert len(texto.encode("utf-8")) < LIMITE_HOSTINGER
    assert ":?" not in texto
    _interpola(texto)
    assert "name" not in _compose()


def test_so_imagens_prontas() -> None:
    assert "configs" not in _compose()
    servicos = _compose()["services"]
    for nome, servico in servicos.items():
        assert "build" not in servico, nome
        assert servico.get("pull_policy", "missing") == "missing", nome
    assert {n for n, s in servicos.items() if s["image"] == IMAGEM} == {
        "preparar",
        "migracao",
        "rapa",
    }


def _passo(nome: str) -> dict[str, Any]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    [job] = workflow["jobs"].values()
    [passo] = [p for p in job["steps"] if p.get("name") == nome]
    return passo


def _falsos(pasta: Path, comandos: Mapping[str, str]) -> dict[str, str]:
    """Programas falsos no PATH: cada um anota os argumentos em ``chamadas`` e roda o corpo."""
    bin_ = pasta / "bin"
    bin_.mkdir()
    for nome, corpo in comandos.items():
        programa = bin_ / nome
        programa.write_text(
            f'#!/bin/sh\necho "{nome} $*" >> "{pasta}/chamadas"\n{corpo}\n', encoding="utf-8"
        )
        programa.chmod(0o755)
    return {"PATH": f"{bin_}:{os.environ.get('PATH', '/usr/bin:/bin')}"}


def test_o_workflow_publica_a_imagem_que_o_compose_baixa() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # O "on:" vira True no YAML 1.1 do PyYAML.
    gatilhos = workflow[True]
    assert set(gatilhos) == {"workflow_run", "schedule", "workflow_dispatch"}
    # Depois do CI verde de um push ao main deste repositório, nunca de um fork.
    ci = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    assert gatilhos["workflow_run"] == {
        "workflows": [ci["name"]],
        "types": ["completed"],
        "branches": ["main"],
    }
    assert workflow["permissions"] == {
        "actions": "read",
        "contents": "read",
        "packages": "write",
    }
    [job] = workflow["jobs"].values()
    for condicao in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert condicao in job["if"]
    # A fila é do job, depois do if: um run pulado não tira a vez de uma publicação, e um ramo
    # não espera o outro.
    assert "concurrency" not in workflow
    assert job["concurrency"] == {
        "group": "imagem-vps-${{ github.ref_name }}",
        "cancel-in-progress": False,
    }
    assert job["env"]["REVISAO"] == "${{ github.event.workflow_run.head_sha || github.sha }}"
    assert job["steps"][0]["with"]["ref"] == "${{ env.REVISAO }}"
    # Nenhuma action de terceiro recebe o token que escreve na imagem que toda VPS baixa.
    assert [p["uses"] for p in job["steps"] if "uses" in p] == ["actions/checkout@v4"]
    comandos = "\n".join(passo.get("run", "") for passo in job["steps"])
    assert "${{" not in comandos
    assert "--password-stdin" in comandos
    # As duas imagens no construtor padrão (o que enxerga a primeira como base da segunda), e a
    # conferência de deploy/ci/testar-vps.sh antes de publicar, a mesma do CI.
    construir = _passo("Construir e conferir")["run"]
    assert "--target controle" in construir and "-t rapa-controle " in construir
    assert construir.count("--builder default") == 2
    assert "--build-arg BASE=rapa-controle -t rapa-vps deploy/vps" in construir
    assert construir.rstrip().endswith("deploy/ci/testar-vps.sh rapa-vps")
    [imagens] = [j for j in ci["jobs"].values() if "testar-vps.sh" in str(j)]
    passos_ci = "\n".join(p.get("run", "") for p in imagens["steps"])
    assert "--builder default --build-arg BASE=rapa-controle:ci -t rapa-vps:ci deploy/vps" in (
        passos_ci
    )
    assert "deploy/ci/testar-vps.sh rapa-vps:ci" in passos_ci
    assert IMAGEM.startswith("ghcr.io/sergiogaiotto/rapa-vps:")
    assert _instrucao("FROM") == "${BASE}"


@pytest.mark.parametrize(
    ("evento", "ramo", "verdes", "filtro"),
    [
        ("schedule", "main", "1", "head_sha=abc&status=success&event=push&branch=main&"),
        ("workflow_dispatch", "outro", "1", "head_sha=abc&status=success&per_page"),
        ("schedule", "main", "0", None),
    ],
)
def test_fora_do_workflow_run_so_publica_o_que_o_ci_aprovou(
    tmp_path: Path, evento: str, ramo: str, verdes: str, filtro: str | None
) -> None:
    passo = _passo("Conferir que o CI deste commit passou")
    assert passo["if"] == "github.event_name != 'workflow_run'"
    env = _falsos(tmp_path, {"gh": f"echo {verdes}"})
    env |= {"REVISAO": "abc", "GITHUB_REF_NAME": ramo, "GITHUB_REPOSITORY": "dono/RaPA"}
    saida = subprocess.run(  # noqa: S603 - o passo do workflow do repositório, com gh falso
        ["bash", "-c", passo["run"]],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    chamada = (tmp_path / "chamadas").read_text(encoding="utf-8")
    assert "repos/dono/RaPA/actions/workflows/ci.yml/runs?" in chamada
    if filtro is None:
        assert saida.returncode == 1
        assert "::error::" in saida.stdout
    else:
        assert saida.returncode == 0, saida.stderr
        assert filtro in chamada
        assert ("event=push" in chamada) == (ramo == "main")


@pytest.mark.parametrize("na_ponta", [True, False])
def test_so_a_ponta_do_ramo_move_a_etiqueta_dele(tmp_path: Path, na_ponta: bool) -> None:
    revisao = "0a6ce47" + "1" * 33
    ponta = revisao if na_ponta else "f" * 40
    env = _falsos(
        tmp_path,
        {
            "git": f'printf "{ponta}\\trefs/heads/main\\n"',
            "date": "echo 20261203",
            "docker": 'if [ "$1" = login ]; then cat >> "$(dirname "$0")/../token"; fi',
        },
    )
    resumo = tmp_path / "resumo"
    env |= {
        "REVISAO": revisao,
        "GITHUB_REF_NAME": "main",
        "GITHUB_REPOSITORY_OWNER": "SergioGaiotto",
        "GITHUB_ACTOR": "robo",
        "GH_TOKEN": "segredo",
        "GITHUB_STEP_SUMMARY": str(resumo),
    }
    saida = subprocess.run(  # noqa: S603 - o passo do workflow do repositório, com docker falso
        ["bash", "-c", _passo("Publicar")["run"]],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert saida.returncode == 0, saida.stderr
    chamadas = (tmp_path / "chamadas").read_text(encoding="utf-8").splitlines()
    imagem = "ghcr.io/sergiogaiotto/rapa-vps"
    publicadas = [c.removeprefix("docker push ") for c in chamadas if c.startswith("docker push")]
    fixa = f"{imagem}:sha-0a6ce47-20261203"
    assert publicadas == ([fixa, f"{imagem}:main"] if na_ponta else [fixa])
    assert f"docker tag rapa-vps {fixa}" in chamadas
    assert ("::warning::" in saida.stdout) != na_ponta
    # O token entra pela entrada padrão, nunca na linha de comando.
    assert "docker login ghcr.io -u robo --password-stdin" in chamadas
    assert (tmp_path / "token").read_text(encoding="utf-8").strip() == "segredo"
    assert all("segredo" not in c for c in chamadas)
    assert chamadas.index("docker login ghcr.io -u robo --password-stdin") < chamadas.index(
        f"docker push {fixa}"
    )
    assert chamadas[-1] == "docker logout ghcr.io"
    assert resumo.read_text(encoding="utf-8").count("Publicada:") == len(publicadas)


def test_a_imagem_leva_todo_arquivo_que_alguem_usa() -> None:
    copiados = _copiados()
    for nome in copiados:
        assert (VPS / nome).exists(), nome
    arquivos = [nome for nome in copiados if (VPS / nome).is_file()]
    usados = set(_ETC_RAPA.findall(COMPOSE.read_text(encoding="utf-8")))
    usados |= set(_ETC_RAPA.findall(DOCKERFILE.read_text(encoding="utf-8")))
    for nome in arquivos:
        usados |= set(_ETC_RAPA.findall(_arquivo(nome)))
    assert usados <= set(copiados)
    assert json.loads(_instrucao("ENTRYPOINT"))[:2] == ["/bin/sh", "/etc/rapa/ambiente.sh"]
    # Root só para atualizar os pacotes do Debian: quem não pede user: no compose (a migracao)
    # roda como o 10001 da imagem de controle.
    usuarios = [linha.split(maxsplit=1)[1] for linha in _dockerfile() if linha.startswith("USER ")]
    assert usuarios[-1] == "10001:10001"
    assert "user" not in _servico("migracao")
    assert "apt-get -y upgrade" in DOCKERFILE.read_text(encoding="utf-8")
    for nome in arquivos:
        if nome.endswith(".sh"):
            subprocess.run(  # noqa: S603 - só a sintaxe
                ["sh", "-n", str(VPS / nome)],  # noqa: S607
                check=True,
                timeout=30,
            )


def test_o_servidor_aceita_o_ambiente_da_vps(tmp_path: Path) -> None:
    env = _exportado(tmp_path)
    settings = ServerSettings.from_env(env)
    _check_ports(settings, 8000)
    assert settings.public_url == f"https://{DOMINIO}"
    assert settings.jwt_issuer == f"https://{DOMINIO}/sso/realms/rapa"
    assert settings.jwks_url == f"{settings.jwt_issuer}/protocol/openid-connect/certs"
    assert settings.oidc_redirect_uri == f"https://{DOMINIO}/auth/oidc/retorno"
    assert settings.executor == "local"
    assert settings.sessions_runner == "local"
    assert settings.dispatcher_database_url is not None
    assert settings.webhook_key is not None
    assert settings.cookie_secure
    assert not settings.dev
    assert "RAPA_OWNER_DATABASE_URL" not in env
    como_dono = tmp_path / "como-dono"
    como_dono.mkdir()
    dono = _exportado(como_dono, {"RAPA_COMO_DONO": "1"})["RAPA_OWNER_DATABASE_URL"]
    assert dono == f"postgresql://rapa_owner:{'cd' * 32}@banco:5432/rapa"
    # Uma máquina só: sem OpenBao, artefatos e pastas no volume /dados, o Chromium da imagem
    # sem o sandbox dele e sem a porta das métricas.
    assert settings.backends.vault is VaultKind.NONE
    assert settings.backends.storage is StorageKind.LOCAL
    for pasta in (settings.work_dir, settings.artifacts_dir, settings.files_dir):
        assert pasta is not None and pasta.parent == Path("/dados")
    assert settings.sessions_dir == Path("/dados/sessoes")
    assert settings.chromium == "/usr/bin/chromium"
    assert "--no-sandbox" in settings.browser_args
    assert settings.metrics_port == 0
    comando = json.loads(_instrucao("CMD"))
    assert comando[:3] == ["python", "-m", "rapa.server"] and comando[-1] == "8000"
    assert "http://127.0.0.1:8000/saude" in _instrucao("HEALTHCHECK")


@pytest.mark.parametrize(
    "endereco",
    [f"https://{DOMINIO}", "http://vps.exemplo.com.br:8082", "http://203.0.113.7:8082"],
)
def test_o_servidor_aceita_o_endereco_gravado(tmp_path: Path, endereco: str) -> None:
    settings = ServerSettings.from_env(_exportado(tmp_path, endereco=endereco))
    assert settings.public_url == endereco
    assert settings.jwt_issuer == f"{endereco}/sso/realms/rapa"
    assert settings.oidc_redirect_uri == f"{endereco}/auth/oidc/retorno"
    assert settings.jwt_audience is not None and settings.jwks_url is not None
    # Sem HTTPS: o cookie sem Secure (o navegador não o guardaria) e as chaves direto do
    # serviço keycloak, pela rede interna; com HTTPS, pelo endereço público.
    sem_tls = endereco.startswith("http://")
    assert settings.cookie_secure is not sem_tls
    if sem_tls:
        servico = _servico("keycloak")["environment"]["KC_HTTP_RELATIVE_PATH"]
        chaves = f"http://keycloak:8080{servico}/realms/rapa/protocol/openid-connect/certs"
        assert settings.jwks_url == chaves
    else:
        assert settings.jwks_url == f"{settings.jwt_issuer}/protocol/openid-connect/certs"
    JwtSettings(
        issuer=settings.jwt_issuer, audience=settings.jwt_audience, jwks_url=settings.jwks_url
    )


@pytest.mark.skipif(
    os.geteuid() != 0 or shutil.which("setpriv") is None, reason="precisa de root e setpriv"
)
@pytest.mark.parametrize(
    ("endereco", "nome"),
    [("http://vps.exemplo.com.br:8082", "vps.exemplo.com.br"), ("http://203.0.113.7:8082", None)],
)
def test_com_porta_http_o_nome_vai_para_o_hosts_e_o_ip_nao(
    tmp_path: Path, endereco: str, nome: str | None
) -> None:
    _, hosts = _roda_ambiente(tmp_path, "true", endereco=endereco)
    linhas = hosts.read_text(encoding="utf-8").splitlines()
    # Um nome cai no Caddy, na porta dele dentro da rede; um IP vai pela VPS.
    esperado = f"{_ambiente('rapa')['CADDY_IP']} {nome}" if nome else "127.0.0.1\tlocalhost"
    assert linhas[-1] == esperado


@pytest.mark.skipif(
    os.geteuid() != 0 or shutil.which("setpriv") is None, reason="precisa de root e setpriv"
)
def test_como_root_poe_o_endereco_no_hosts_e_desce_de_usuario(tmp_path: Path) -> None:
    # O root do contêiner tem HOME=/root (um .bashrc plantado em /tmp não roda como root); o
    # RaPA, já como 10001, volta para /tmp.
    assert _ambiente("rapa")["HOME"] == "/root"
    saida, hosts = _roda_ambiente(tmp_path, 'id -u; echo "$HOME"')
    assert saida.split() == ["10001", "/tmp"]
    linha = f"{_ambiente('rapa')['CADDY_IP']} {DOMINIO}"
    assert hosts.read_text(encoding="utf-8").splitlines()[-1] == linha
    # Uma segunda subida não repete a linha.
    subprocess.run(  # noqa: S603 - o sh do PATH com o script do repositório
        ["sh", str(tmp_path / "ambiente.sh"), "true"],  # noqa: S607
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "CADDY_IP": _ambiente("rapa")["CADDY_IP"],
            "RAPA_SEGREDOS": str(tmp_path / "segredos"),
            "RAPA_PUBLICO": str(tmp_path / "publico"),
            "RAPA_ARQUIVO_HOSTS": str(hosts),
        },
        check=True,
        timeout=30,
    )
    assert hosts.read_text(encoding="utf-8").count(linha) == 1


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("https://Rapa.Exemplo.com.br/", "rapa.exemplo.com.br"),
        ("rapa.exemplo.com.br:443", "rapa.exemplo.com.br"),
        ("rapa.exemplo.com.br.", "rapa.exemplo.com.br"),
        ("srv123456.hstgr.cloud\n", "srv123456.hstgr.cloud"),
        ("srv123456", None),
        ("", None),
        ("1.2.3.4", None),
        ("exemplo..com", None),
        ("a_b.com", None),
    ],
)
@pytest.mark.parametrize("origem", ["variavel", "hostname"])
def test_preparar_decide_o_endereco(
    tmp_path: Path, valor: str, esperado: str | None, origem: str
) -> None:
    assert "/etc/hostname:/host/hostname:ro" in _servico("preparar")["volumes"]
    script = _arquivo("preparar.sh")
    inicio = script.index("# O endereço público")
    fim = script.index("> /publico/dominio")
    hostname = tmp_path / "hostname"
    hostname.write_text(valor if origem == "hostname" else "", encoding="utf-8")
    trecho = script[inicio:fim].replace("/host/hostname", str(hostname)) + "\n"
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    if origem == "variavel":
        env["RAPA_DOMINIO"] = valor
    saida = subprocess.run(  # noqa: S603 - um trecho do preparar.sh do repositório
        ["sh", "-c", "set -eu\n" + trecho],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if esperado is None:
        assert saida.returncode == 1
        assert "Defina RAPA_DOMINIO" in saida.stderr
    else:
        assert saida.returncode == 0, saida.stderr
        assert saida.stdout.strip() == esperado


def _grava(publico: Path, arquivos: Mapping[str, str]) -> None:
    """Grava os arquivos na ordem dada, cada um um segundo mais novo que o anterior (como
    subidas diferentes); um valor vazio, um arquivo vazio."""
    for segundos, (nome, valor) in enumerate(arquivos.items()):
        (publico / nome).write_text(f"{valor}\n" if valor else "", encoding="utf-8")
        os.utime(publico / nome, (1_700_000_000 + segundos, 1_700_000_000 + segundos))


def _preparar_endereco(
    tmp_path: Path, env: Mapping[str, str], gravados: Mapping[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Roda o trecho do ``preparar.sh`` que decide e grava o endereço público, com o
    ``/publico`` (e o que uma subida anterior gravou nele) numa pasta temporária."""
    script = _arquivo("preparar.sh")
    trecho = script[script.index("# O endereço público") : script.index("chmod 0755 /publico")]
    publico = tmp_path / "publico"
    # Sem gravados, o /publico fica como a subida anterior (se houve uma) o deixou.
    publico.mkdir(exist_ok=True)
    _grava(publico, gravados or {})
    hostname = tmp_path / "hostname"
    hostname.write_text("", encoding="utf-8")
    trecho = trecho.replace("/publico/", f"{publico}/").replace("/host/hostname", str(hostname))
    # O endereco gravado depois de um tique do relógio: a hora dele tem de ser a do dominio.
    gravacao = "printf '%s\\n' \"$endereco\" >"
    assert trecho.count(gravacao) == 1
    trecho = trecho.replace(gravacao, f"sleep 0.05; {gravacao}")
    saida = subprocess.run(  # noqa: S603 - um trecho do preparar.sh do repositório
        ["sh", "-c", "set -eu\n" + trecho],  # noqa: S607
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env},
        capture_output=True,
        text=True,
        timeout=30,
    )
    return saida, publico


HTTPS = "https://vps.exemplo.com.br"


@pytest.mark.parametrize(
    ("dominio", "porta", "esperado", "avisa"),
    [
        ("vps.exemplo.com.br", "8082", "http://vps.exemplo.com.br:8082", False),
        ("http://VPS.Exemplo.com.br:8082/", " 8082\n", "http://vps.exemplo.com.br:8082", False),
        ("203.0.113.7", "8082", "http://203.0.113.7:8082", False),
        ("vps.exemplo.com.br", "80", "http://vps.exemplo.com.br", False),
        ("http://vps.exemplo.com.br:80", "80", "http://vps.exemplo.com.br", False),
        ("vps.exemplo.com.br", "65535", "http://vps.exemplo.com.br:65535", False),
        ("vps.exemplo.com.br", "", HTTPS, False),
        ("https://vps.exemplo.com.br:443/", "", HTTPS, False),
        # Sem RAPA_PORTA_HTTP, o esquema e a porta ficam de fora, como antes dela: só um aviso.
        ("http://vps.exemplo.com.br:8082", "", HTTPS, True),
        ("http://vps.exemplo.com.br", "", HTTPS, True),
        ("vps.exemplo.com.br:8082", "", HTTPS, True),
        ("https://vps.exemplo.com.br:8443/", "", HTTPS, True),
        ("203.0.113.7", "", "endereço público inválido", False),
        ("256.0.113.7", "8082", "endereço público inválido", False),
        ("https://vps.exemplo.com.br", "8082", "outro esquema", False),
        ("vps.exemplo.com.br:8083", "8082", "outro esquema", False),
        ("vps.exemplo.com.br", "443", "RAPA_PORTA_HTTP inválida", False),
        ("vps.exemplo.com.br", "65536", "RAPA_PORTA_HTTP inválida", False),
        ("vps.exemplo.com.br", "08082", "RAPA_PORTA_HTTP inválida", False),
        ("vps.exemplo.com.br", "8o82", "RAPA_PORTA_HTTP inválida", False),
    ],
)
def test_preparar_decide_o_esquema_e_a_porta(
    tmp_path: Path, dominio: str, porta: str, esperado: str, avisa: bool
) -> None:
    saida, publico = _preparar_endereco(
        tmp_path, {"RAPA_DOMINIO": dominio, "RAPA_PORTA_HTTP": porta}
    )
    assert ("AVISO" in saida.stdout) == avisa, saida.stdout
    if avisa:
        assert "defina RAPA_PORTA_HTTP" in saida.stdout
    if esperado.startswith(("http://", "https://")):
        assert saida.returncode == 0, saida.stderr
        assert (publico / "endereco").read_text(encoding="utf-8") == f"{esperado}\n"
        nome = urlsplit(esperado).hostname
        assert (publico / "dominio").read_text(encoding="utf-8") == f"{nome}\n"
        # Com a mesma hora: o caddy e o keycloak só usam um endereco tão novo quanto o nome.
        dominio_mtime = (publico / "dominio").stat().st_mtime_ns
        assert (publico / "endereco").stat().st_mtime_ns == dominio_mtime
    else:
        assert saida.returncode == 1
        assert esperado in saida.stderr
        assert not (publico / "endereco").exists()


@pytest.mark.parametrize(
    ("gravados", "porta", "avisa"),
    [
        ({}, "", False),
        # De um preparar de antes do RAPA_PORTA_HTTP: só o nome.
        ({"dominio": DOMINIO}, "", False),
        ({"dominio": "x.test"}, "", True),
        ({"dominio": DOMINIO, "endereco": f"https://{DOMINIO}"}, "", False),
        ({"dominio": DOMINIO, "endereco": f"https://{DOMINIO}"}, "8082", True),
        ({"dominio": DOMINIO, "endereco": f"http://{DOMINIO}:8082"}, "8082", False),
        ({"dominio": DOMINIO, "endereco": f"http://{DOMINIO}:8082"}, "8083", True),
        # Um endereco mais velho que o dominio é de antes de uma volta de RAPA_VERSAO (o
        # preparar antigo só regrava o nome): vale https://nome.
        ({"endereco": f"http://{DOMINIO}:8082", "dominio": DOMINIO}, "", False),
        ({"endereco": f"https://{DOMINIO}", "dominio": "x.test"}, "", True),
    ],
)
def test_preparar_avisa_quando_o_endereco_muda(
    tmp_path: Path, gravados: dict[str, str], porta: str, avisa: bool
) -> None:
    env = {"RAPA_DOMINIO": DOMINIO, "RAPA_PORTA_HTTP": porta}
    saida, publico = _preparar_endereco(tmp_path, env, gravados)
    assert saida.returncode == 0, saida.stderr
    assert ("AVISO" in saida.stdout) == avisa
    if avisa:
        assert "docker compose restart rapa keycloak caddy" in saida.stdout
    assert (publico / "dominio").read_text(encoding="utf-8") == f"{DOMINIO}\n"


@pytest.mark.parametrize(
    ("primeira", "segunda", "avisa"),
    [
        ("", "", False),
        ("8082", "8082", False),
        ("", "8082", True),
        ("8082", "", True),
        ("8082", "8083", True),
    ],
)
def test_preparar_le_o_endereco_do_preparar_anterior(
    tmp_path: Path, primeira: str, segunda: str, avisa: bool
) -> None:
    """O preparar de agora grava o dominio e o endereco com a mesma hora: na subida seguinte,
    o endereco gravado vale (não é tomado por um de antes de uma volta de RAPA_VERSAO)."""
    saida, _ = _preparar_endereco(tmp_path, {"RAPA_DOMINIO": DOMINIO, "RAPA_PORTA_HTTP": primeira})
    assert saida.returncode == 0, saida.stderr
    assert "AVISO: o endereço público mudou" not in saida.stdout
    saida, _ = _preparar_endereco(tmp_path, {"RAPA_DOMINIO": DOMINIO, "RAPA_PORTA_HTTP": segunda})
    assert saida.returncode == 0, saida.stderr
    assert ("AVISO: o endereço público mudou" in saida.stdout) == avisa, saida.stdout


@pytest.mark.parametrize(
    ("porta", "publicadas"),
    [("", {"80:80", "443:443", "443:443/udp"}), ("8082", {"8082:8082", "8082:8082/udp"})],
)
def test_com_porta_http_o_caddy_publica_so_ela(porta: str, publicadas: set[str]) -> None:
    variaveis = {"RAPA_PORTA_HTTP": porta}
    assert {_interpola(p, variaveis) for p in _servico("caddy")["ports"]} == publicadas
    assert _ambiente("preparar")["RAPA_PORTA_HTTP"] == ""
    assert _servico("preparar")["environment"]["RAPA_PORTA_HTTP"] == "${RAPA_PORTA_HTTP:-}"


@pytest.mark.skipif(shutil.which("docker") is None, reason="precisa do docker compose")
@pytest.mark.parametrize(
    ("porta", "publicadas"),
    [
        ("", {("80", 80, "tcp"), ("443", 443, "tcp"), ("443", 443, "udp")}),
        ("8082", {("8082", 8082, "tcp"), ("8082", 8082, "udp")}),
    ],
)
def test_o_compose_publica_cada_porta_uma_vez(
    tmp_path: Path, porta: str, publicadas: set[tuple[str, int, str]]
) -> None:
    """As duas linhas iguais (http e https numa porta só) viram uma: o Docker não tenta
    publicar a mesma porta duas vezes. Do Compose 2.24 em diante; antes, o arquivo é recusado
    com "ports array items[0,1] must be unique" (o README pede o 2.24 com RAPA_PORTA_HTTP)."""
    # O ambiente de quem roda (onde o plugin compose é achado), sem variáveis do RaPA ou do
    # Compose que mudem o arquivo; a pasta vazia do projeto não tem .env.
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("RAPA_", "COMPOSE_", "DOCKER_"))
    }
    env["RAPA_PORTA_HTTP"] = porta
    versao = subprocess.run(
        ["docker", "compose", "version", "--short"],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if versao.returncode != 0:
        pytest.skip("docker sem o plugin compose")
    numeros = re.match(r"v?(\d+)\.(\d+)", versao.stdout.strip())
    assert numeros, versao.stdout
    if porta and (int(numeros[1]), int(numeros[2])) < (2, 24):
        pytest.skip("Compose < 2.24 não junta as linhas de porta iguais (README)")
    opcoes = ["-f", str(COMPOSE), "--project-directory", str(tmp_path), "-p", "teste"]
    saida = subprocess.run(  # noqa: S603 - o docker do PATH com o compose do repositório
        ["docker", "compose", *opcoes, "config", "--format", "json"],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert saida.returncode == 0, saida.stderr
    portas = json.loads(saida.stdout)["services"]["caddy"]["ports"]
    assert len(portas) == len(publicadas)
    assert {(p["published"], p["target"], p["protocol"]) for p in portas} == publicadas


def test_toda_variavel_do_rapa_existe_no_codigo(tmp_path: Path) -> None:
    lidas = {
        nome
        for arquivo in (REPO / "src" / "rapa").rglob("*.py")
        for nome in re.findall(r"RAPA_[A-Z0-9_]+", arquivo.read_text(encoding="utf-8"))
    }
    so_do_script = {
        "RAPA_SEGREDOS",
        "RAPA_PUBLICO",
        "RAPA_SEGREDOS_DONO",
        "RAPA_ARQUIVO_HOSTS",
        "RAPA_COMO_DONO",
    }
    exportadas = _exportado(tmp_path, {"RAPA_COMO_DONO": "1"})
    usadas = {n for n in exportadas if n.startswith("RAPA_")} - so_do_script
    assert usadas - lidas == set()


def test_keycloak_caddy_e_rapa_no_mesmo_endereco() -> None:
    keycloak = _ambiente("keycloak")
    comando_kc = _interpola(" ".join(_servico("keycloak")["command"]))
    assert keycloak["KC_HTTP_RELATIVE_PATH"] == "/sso"
    # O endereço inteiro (https://nome ou http://nome:porta); com o /publico de um preparar
    # de antes do RAPA_PORTA_HTTP, https:// e o nome.
    assert 'export KC_HOSTNAME="$endereco/sso"' in comando_kc
    comando_caddy = " ".join(_servico("caddy")["command"])
    assert "--config /publico/Caddyfile" in comando_caddy
    ambiente = _arquivo("ambiente.sh")
    assert 'endereco="https://$dominio"' in ambiente
    assert 'if [ -s "$p/endereco" ]; then read -r endereco < "$p/endereco"; fi' in ambiente
    assert 'RAPA_JWT_ISSUER="$endereco/sso/realms/rapa"' in ambiente
    caddyfile = _arquivo("Caddyfile")
    assert "{$RAPA_DOMINIO} {" in caddyfile.splitlines()
    assert "handle /sso/* {" in caddyfile
    assert "reverse_proxy keycloak:8080" in caddyfile
    assert "reverse_proxy rapa:8000" in caddyfile
    # Só no http://, o Keycloak não recebe o IP de quem chama (a regra "HTTPS para quem vem
    # de fora" dos realms recusaria o login).
    sem_tls = caddyfile[caddyfile.index("@sso_sem_tls {") : caddyfile.index("handle /sso/* {")]
    assert re.search(r"path /sso/\*\s+protocol http\s+\}", sem_tls)
    assert re.search(r"reverse_proxy keycloak:8080 \{\s+header_up -X-Forwarded-For\s+\}", sem_tls)
    rapa = _ambiente("rapa")
    # Só o Caddy informa o IP e o esquema do cliente, e o nome público cai nele por dentro.
    ip = _servico("caddy")["networks"]["rapa"]["ipv4_address"]
    assert rapa["FORWARDED_ALLOW_IPS"] == rapa["CADDY_IP"] == ip


def _roda_comando(servico: str, shell: str, variavel: str, pasta: Path) -> str:
    """Executa o comando do serviço no compose (até o ``exec``), com ``/publico`` e
    ``/segredos`` numa pasta temporária, e devolve o valor da variável que ele exporta."""
    comando = _interpola(" ".join(_servico(servico)["command"]))
    antes, _, _ = comando.partition(" && exec ")
    antes = antes.replace("/publico/", f"{pasta}/publico/").replace(
        "/segredos/", f"{pasta}/segredos/"
    )
    saida = subprocess.run(  # noqa: S603 - o comando do compose do repositório
        # printenv é outro processo: só vê a variável exportada, como o caddy e o kc.sh.
        [shell, "-c", f"{antes} && printenv {variavel}"],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return saida.stdout.strip()


@pytest.mark.skipif(shutil.which("bash") is None, reason="o comando do keycloak é bash")
@pytest.mark.parametrize(
    ("gravados", "endereco"),
    [
        # De um preparar de antes do RAPA_PORTA_HTTP: só o nome.
        ({"dominio": "vps.exemplo.com.br"}, "https://vps.exemplo.com.br"),
        ({"dominio": "vps.exemplo.com.br", "endereco": ""}, "https://vps.exemplo.com.br"),
        # O preparar de agora: o nome e, tão novo quanto ele, o endereço inteiro.
        (
            {"dominio": "vps.exemplo.com.br", "endereco": "http://vps.exemplo.com.br:8082"},
            "http://vps.exemplo.com.br:8082",
        ),
        # Um preparar antigo (volta de RAPA_VERSAO) regravou só o nome: o endereco ficou velho.
        (
            {"endereco": "http://vps.exemplo.com.br:8082", "dominio": "outro.exemplo.com.br"},
            "https://outro.exemplo.com.br",
        ),
    ],
)
def test_caddy_e_keycloak_leem_o_endereco_que_vale(
    tmp_path: Path, gravados: dict[str, str], endereco: str
) -> None:
    publico, segredos = tmp_path / "publico", tmp_path / "segredos"
    publico.mkdir()
    segredos.mkdir()
    _grava(publico, gravados)
    for nome in ("keycloak", "admin", "oidc"):
        (segredos / nome).write_text("segredo\n", encoding="utf-8")
    # O Caddyfile recebe em RAPA_DOMINIO o site inteiro; https://nome e o nome são o mesmo site.
    site = _roda_comando("caddy", "sh", "RAPA_DOMINIO", tmp_path)
    assert site == (endereco if endereco.startswith("http://") else gravados["dominio"])
    assert _roda_comando("keycloak", "bash", "KC_HOSTNAME", tmp_path) == f"{endereco}/sso"


@pytest.mark.skipif(shutil.which("bash") is None, reason="o comando do keycloak é bash")
@pytest.mark.parametrize(
    ("porta", "endereco"),
    [("", f"https://{DOMINIO}"), ("8082", f"http://{DOMINIO}:8082")],
)
def test_caddy_e_keycloak_leem_o_que_o_preparar_gravou(
    tmp_path: Path, porta: str, endereco: str
) -> None:
    """Com o /publico do preparar de agora (o dominio e o endereco com a mesma hora)."""
    saida, _ = _preparar_endereco(tmp_path, {"RAPA_DOMINIO": DOMINIO, "RAPA_PORTA_HTTP": porta})
    assert saida.returncode == 0, saida.stderr
    segredos = tmp_path / "segredos"
    segredos.mkdir()
    for nome in ("keycloak", "admin", "oidc"):
        (segredos / nome).write_text("segredo\n", encoding="utf-8")
    # O site inteiro, também no HTTPS (https://nome é o mesmo site que o nome).
    assert _roda_comando("caddy", "sh", "RAPA_DOMINIO", tmp_path) == endereco
    assert _roda_comando("keycloak", "bash", "KC_HOSTNAME", tmp_path) == f"{endereco}/sso"


def test_preparar_avisa_quando_o_compose_nao_repassa_a_porta(tmp_path: Path) -> None:
    script = _arquivo("preparar.sh")
    trecho = script[script.index("# O compose de antes do RAPA_PORTA_HTTP") :]
    caminho = os.environ.get("PATH", "/usr/bin:/bin")
    for env, avisa in (({}, True), ({"RAPA_PORTA_HTTP": ""}, False)):
        saida = subprocess.run(  # noqa: S603 - um trecho do preparar.sh do repositório
            ["sh", "-c", "set -eu\n" + trecho],  # noqa: S607
            env={"PATH": caminho, **env},
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        assert ("AVISO" in saida.stdout) == avisa
    # O compose deste repositório sempre a repassa ao preparar (vazia no HTTPS).
    assert "RAPA_PORTA_HTTP" in _ambiente("preparar")


def test_cada_arquivo_lido_esta_no_volume_montado() -> None:
    gerados = _gerados()
    leituras: dict[str, set[str]] = {}
    for servico in _compose()["services"]:
        if servico == "preparar":
            continue
        scripts = _scripts(servico)
        texto = "\n".join([_interpola(json.dumps(_servico(servico))), *map(_arquivo, scripts)])
        caminhos = set(re.findall(r"(/segredos(?:-\w+)?|/publico)/([\w.]+)", texto))
        caminhos |= {("/segredos", n) for n in re.findall(r'\$s/(\w+)"', texto)}
        # O ambiente.sh só lê a senha do dono com RAPA_COMO_DONO=1.
        if _ambiente(servico).get("RAPA_COMO_DONO") == "1":
            caminhos |= {("/segredos-dono", n) for n in re.findall(r'\$d/(\w+)"', texto)}
        montagens = _montagens(servico)
        # O ambiente.sh só lê o endereço público se ele estiver montado ([ -s "$p/dominio" ]).
        if "/publico" in montagens:
            caminhos |= {("/publico", n) for n in re.findall(r'\$p/(\w+)"', texto)}
        if "preparar_banco.py" in scripts:
            banco = _arquivo("preparar_banco.py")
            pastas = dict(re.findall(r'"(\w+)": "(/segredos[-\w]*)"', banco))
            nomes = re.findall(r'senha\("(\w+)"\)', banco)
            nomes += re.findall(r'\("\w+", "(\w+)", "[A-Z ]+"\)', banco)
            caminhos |= {(pastas.get(n, "/segredos"), n) for n in nomes}
        for pasta, nome in caminhos:
            assert pasta in montagens, f"{servico} lê {pasta}/{nome} sem montar {pasta}"
            volume = montagens[pasta]
            assert nome in gerados.get(volume, set()), f"{servico}: {volume} não tem {nome}"
            leituras.setdefault(servico, set()).add(f"{volume}/{nome}")
    assert leituras["banco"] == {"segredos_banco/postgres"}
    assert leituras["caddy"] == {"publico/dominio", "publico/endereco", "publico/Caddyfile"}
    assert {"segredos_dono/dono", "segredos_banco/postgres"} <= leituras["migracao"]
    assert leituras["rapa"] == {
        "publico/dominio",
        "publico/endereco",
        "segredos_rapa/app",
        "segredos_rapa/despachante",
        "segredos_rapa/oidc",
        "segredos_rapa/webhooks",
    }
    assert leituras["keycloak"] == {
        "publico/dominio",
        "publico/endereco",
        "segredos_keycloak/admin",
        "segredos_keycloak/keycloak",
        "segredos_keycloak/oidc",
    }
    # O dono das tabelas fica longe do contêiner que atende o tráfego e roda o Chromium; uma
    # instalação antiga, com a senha dele no volume do rapa, a perde na próxima subida.
    assert "rm -f /segredos/rapa/dono" in _arquivo("preparar.sh")
    # Cada contêiner monta só os volumes de segredos dele (o caddy, nenhum).
    segredos = {
        servico: {v for v in _montagens(servico).values() if v.startswith("segredos_")}
        for servico in _compose()["services"]
    }
    assert segredos == {
        "preparar": {"segredos_banco", "segredos_dono", "segredos_rapa", "segredos_keycloak"},
        "banco": {"segredos_banco"},
        "migracao": {"segredos_banco", "segredos_dono", "segredos_rapa", "segredos_keycloak"},
        "rapa": {"segredos_rapa"},
        "keycloak": {"segredos_keycloak"},
        "caddy": set(),
    }
    # O realm: o preparar o instala no volume que o Keycloak monta na pasta de importação.
    assert _montagens("keycloak")["/opt/keycloak/data/import"] == "importacao"
    assert "realm-rapa.json" in gerados["importacao"]
    assert "/etc/rapa/realm-rapa.json /importacao/realm-rapa.json" in _arquivo("preparar.sh")


def test_o_realm_da_vps_e_o_do_keycloak() -> None:
    realm = json.loads(_arquivo("realm-rapa.json"))
    exemplo = json.loads(REALM.read_text(encoding="utf-8"))
    assert realm.pop("resetPasswordAllowed") is False
    exemplo.pop("resetPasswordAllowed")
    # O tema de login vem na imagem da VPS; no cluster, o Keycloak é o da instalação.
    assert realm.pop("loginTheme") == "rapa"
    assert "loginTheme" not in exemplo
    interface = {c["clientId"]: c for c in realm["clients"]}["rapa-interface"]
    assert interface.pop("secret") == "${RAPA_OIDC_SEGREDO}"
    # Os endereços do cliente são relativos à origem do Keycloak (https://DOMINIO): o realm é
    # importado uma vez só, e trocar o domínio depois não pede mexer nele.
    assert interface.pop("redirectUris") == ["/auth/oidc/retorno"]
    assert interface.pop("webOrigins") == ["+"]
    assert interface["attributes"].pop("post.logout.redirect.uris") == "/"
    original = {c["clientId"]: c for c in exemplo["clients"]}["rapa-interface"]
    assert original.pop("redirectUris") == ["https://rapa.exemplo.test/auth/oidc/retorno"]
    assert original.pop("webOrigins") == ["https://rapa.exemplo.test"]
    assert original["attributes"].pop("post.logout.redirect.uris") == "https://rapa.exemplo.test/"
    for cliente in (*realm["clients"], *exemplo["clients"]):
        cliente.pop("description")
    assert realm == exemplo


def test_um_preparar_novo_reinicia_quem_le_o_que_ele_grava() -> None:
    """Outro RAPA_DOMINIO ou outra imagem recriam o preparar; quem lê o domínio, o Caddyfile
    ou os segredos na partida é reiniciado junto (depends_on com restart, Compose 2.17+)."""
    for servico in ("rapa", "keycloak", "caddy"):
        preparar = _servico(servico)["depends_on"]["preparar"]
        assert preparar == {"condition": "service_completed_successfully", "restart": True}
    assert _servico("banco")["depends_on"]["preparar"]["condition"] == (
        "service_completed_successfully"
    )
    teste = _servico("banco")["healthcheck"]["test"]
    # Por TCP: o servidor temporário da primeira inicialização do postgres só ouve o socket.
    assert "pg_isready -h 127.0.0.1" in teste[1]
    assert "conecta()" in _arquivo("preparar_banco.py")


def _tema() -> dict[str, str]:
    texto = (TEMA / "login" / "theme.properties").read_text(encoding="utf-8")
    linhas = [linha for linha in texto.splitlines() if linha.strip()[:1] not in ("", "#")]
    return dict(linha.split("=", 1) for linha in linhas)


def test_o_keycloak_usa_o_tema_de_login_da_imagem() -> None:
    nome = json.loads(_arquivo("realm-rapa.json"))["loginTheme"]
    assert "tema-keycloak" in _copiados()
    # O preparar escreve no volume; o Keycloak o lê como o tema do realm, sem poder mudá-lo.
    assert _montagens("preparar")["/tema-keycloak"] == "tema_keycloak"
    assert _montagens("keycloak")[f"/opt/keycloak/themes/{nome}"] == "tema_keycloak"
    assert f"tema_keycloak:/opt/keycloak/themes/{nome}:ro" in _servico("keycloak")["volumes"]
    for servico in set(_compose()["services"]) - {"preparar", "keycloak"}:
        assert "tema_keycloak" not in _montagens(servico).values(), servico
    tema = _tema()
    # O keycloak.v2 (o padrão do Keycloak 26) só no claro, com o CSS dele e o nosso por cima.
    assert tema["parent"] == "keycloak.v2"
    assert tema["darkMode"] == "false"
    estilos = tema["styles"].split()
    assert estilos[0] == "css/styles.css"
    assert not (TEMA / "login" / "resources" / estilos[0]).exists()
    for estilo in estilos[1:]:
        assert (TEMA / "login" / "resources" / estilo).is_file(), estilo


def _trecho_do_tema(volume: Path) -> str:
    """O bloco do preparar.sh que copia o tema, com os caminhos trocados pelos do teste."""
    script = _arquivo("preparar.sh")
    inicio = script.index("if [ -d /tema-keycloak ]")
    fim = script.index("\nfi\n", inicio) + len("\nfi")
    return (
        script[inicio:fim]
        .replace("/etc/rapa/tema-keycloak", "@origem@")
        .replace("/tema-keycloak", str(volume))
        .replace("@origem@", str(TEMA))
    )


def _roda_trecho(trecho: str) -> str:
    saida = subprocess.run(  # noqa: S603 - o sh do PATH com o trecho do script do repositório
        ["sh", "-euc", f"umask 022\n{trecho}"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return saida.stdout


def test_preparar_troca_o_tema_inteiro(tmp_path: Path) -> None:
    """O bloco do preparar.sh que copia o tema: o da imagem substitui o do volume (um arquivo
    que saiu da imagem sai do volume) e fica legível para o usuário do Keycloak."""
    volume = tmp_path / "volume"
    (volume / "login" / "velho").mkdir(parents=True)
    (volume / "login" / "velho" / "apagado.css").write_text("x", encoding="utf-8")
    (volume / ".escondido").write_text("x", encoding="utf-8")
    assert _roda_trecho(_trecho_do_tema(volume)) == ""
    copiados = sorted(p.relative_to(volume) for p in volume.rglob("*"))
    assert copiados == sorted(p.relative_to(TEMA) for p in TEMA.rglob("*"))
    for caminho in (volume, *volume.rglob("*")):
        modo = caminho.stat().st_mode & 0o777
        assert modo == (0o755 if caminho.is_dir() else 0o644), (caminho, oct(modo))


def test_preparar_sobe_com_o_compose_de_antes_do_tema(tmp_path: Path) -> None:
    """Atualizar só a imagem (o painel guarda o compose antigo, sem o volume do tema) não pode
    derrubar a pilha: o preparar avisa e segue."""
    saida = _roda_trecho(_trecho_do_tema(tmp_path / "sem-volume"))
    assert "anterior ao tema" in saida
    assert not (tmp_path / "sem-volume").exists()


def test_o_css_do_tema_tem_o_hash_do_conteudo_no_nome() -> None:
    """O Keycloak serve os recursos do tema com cache de 30 dias, numa URL que só muda com a
    versão dele, e guarda o gzip em data/tmp: um CSS mudado com o mesmo nome não chegaria."""
    for estilo in _tema()["styles"].split()[1:]:
        caminho = TEMA / "login" / "resources" / estilo
        esperado = f"rapa-{hashlib.sha256(caminho.read_bytes()).hexdigest()[:8]}.css"
        assert caminho.name == esperado, (
            f"renomeie {estilo} para css/{esperado}, também no theme.properties"
        )
