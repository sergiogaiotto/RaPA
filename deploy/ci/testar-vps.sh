#!/usr/bin/env bash
# A imagem da VPS (deploy/vps/Dockerfile, sobre a de controle), antes de qualquer publicação:
# os arquivos de /etc/rapa e a sintaxe dos scripts, o realm, a descida para o 10001 com o
# setpriv, as importações e o Chromium aberto de verdade pelo Playwright, como o serviço rapa o
# usa: usuário 10001, sem capacidades, com RAPA_CHROMIUM_PATH e RAPA_ARGS_NAVEGADOR da imagem; e
# o Caddyfile interpretado pelo Caddy do compose nos dois modos (https://nome e http://nome:porta).
# Roda no job imagens do CI e no workflow imagem-vps.
#
# Uso: deploy/ci/testar-vps.sh rapa-vps:ci
set -euo pipefail

imagem="$1"

como_root() {
  docker run --rm -i --user 0:0 --cap-drop ALL --cap-add SETUID --cap-add SETGID \
    --shm-size 1g --entrypoint /bin/sh "$imagem" "$@"
}

echo "::group::Arquivos, scripts e realm"
como_root -c '
  set -eu
  for f in preparar.sh ambiente.sh migrar.sh preparar_banco.py Caddyfile realm-rapa.json; do
    test -s "/etc/rapa/$f"
  done
  for s in preparar.sh ambiente.sh migrar.sh; do sh -n "/etc/rapa/$s"; done
  python -m json.tool /etc/rapa/realm-rapa.json > /dev/null
  for c in setpriv tini chromium; do command -v "$c" > /dev/null; done'
echo "::endgroup::"

echo "::group::Descida para o 10001 e importações"
[[ "$(como_root -c 'setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs -- id -u')" == "10001" ]]
como_root -c 'python -c "import psycopg, rapa.server, rapa.control.db.migrate, rapa.control.admin"'
echo "::endgroup::"

echo "::group::Chromium como no serviço rapa"
como_root -c 'exec setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs -- python -' <<'PY'
import os

from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    navegador = playwright.chromium.launch(
        executable_path=os.environ["RAPA_CHROMIUM_PATH"],
        args=os.environ["RAPA_ARGS_NAVEGADOR"].split(),
    )
    pagina = navegador.new_page()
    pagina.set_content("<p id='ok'>ok</p>")
    assert pagina.inner_text("#ok") == "ok"
    print("Chromium", navegador.version)
    navegador.close()
PY
echo "::endgroup::"

echo "::group::Caddyfile no Caddy do compose, com HTTPS e com RAPA_PORTA_HTTP"
compose="$(dirname "$0")/../../docker-compose.yml"
caddy=$(sed -n 's/^ *image: *\(caddy:[^ ]*\) *$/\1/p' "$compose")
pasta=$(mktemp -d)
trap 'rm -rf "$pasta"' EXIT
docker run --rm --entrypoint cat "$imagem" /etc/rapa/Caddyfile > "$pasta/Caddyfile"
chmod 0755 "$pasta" && chmod 0644 "$pasta/Caddyfile"
# A ordem das rotas importa: o /sso sem TLS (sem o IP de quem chama) antes do /sso, e o RaPA
# por último.
conferir='
import json, sys
from urllib.parse import urlsplit

site = urlsplit(sys.argv[1])
servidores = json.load(sys.stdin)["apps"]["http"]["servers"].values()
principal = [s for s in servidores if s["listen"] == [f":{site.port or 443}"]]
assert len(principal) == 1, list(servidores)
(rota,) = principal[0]["routes"]
assert rota["match"] == [{"host": [site.hostname]}], rota
rotas = rota["handle"][0]["routes"]


def proxy(r):
    return r["handle"][0]["routes"][0]["handle"][0]


assert len(rotas) == 4 and rotas[0]["handle"][0]["handler"] == "encode", rotas
assert rotas[1]["match"] == [{"path": ["/sso/*"], "protocol": "http"}], rotas[1]
assert proxy(rotas[1])["upstreams"] == [{"dial": "keycloak:8080"}]
assert proxy(rotas[1])["headers"]["request"]["delete"] == ["X-Forwarded-For"]
assert rotas[2]["match"] == [{"path": ["/sso/*"]}], rotas[2]
assert proxy(rotas[2])["upstreams"] == [{"dial": "keycloak:8080"}]
assert "headers" not in proxy(rotas[2]), rotas[2]
assert "match" not in rotas[3] and proxy(rotas[3])["upstreams"] == [{"dial": "rapa:8000"}]
print("Caddyfile:", sys.argv[1])
'
for site in https://rapa.exemplo.com.br http://rapa.exemplo.com.br:8082; do
  docker run --rm --network none -e RAPA_DOMINIO="$site" -v "$pasta:/c:ro" "$caddy" \
    caddy adapt --config /c/Caddyfile --adapter caddyfile |
    python3 -c "$conferir" "$site"
done
echo "::endgroup::"

echo "imagem da VPS conferida: $imagem"
