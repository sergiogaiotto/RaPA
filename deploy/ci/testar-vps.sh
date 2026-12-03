#!/usr/bin/env bash
# A imagem da VPS (deploy/vps/Dockerfile, sobre a de controle), antes de qualquer publicação:
# os arquivos de /etc/rapa e a sintaxe dos scripts, o realm, a descida para o 10001 com o
# setpriv, as importações e o Chromium aberto de verdade pelo Playwright, como o serviço rapa o
# usa: usuário 10001, sem capacidades, com RAPA_CHROMIUM_PATH e RAPA_ARGS_NAVEGADOR da imagem.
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

echo "imagem da VPS conferida: $imagem"
