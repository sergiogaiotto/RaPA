# Roda a cada subida, como root, antes de tudo (serviço preparar do docker-compose.yml da raiz):
# sorteia as senhas que faltam, cada uma só nos volumes de quem a lê; decide o endereço público
# (RAPA_DOMINIO ou o hostname da VPS); põe o Caddyfile e o realm do Keycloak nos volumes deles
# e acerta o dono das pastas de dados.
set -eu
umask 022
sorteia() { python -c 'import secrets; print(secrets.token_hex(32))'; }
# Um segredo nos volumes de quem o lê; sorteado só se não existir em nenhum.
garante() {
  nome=$1; shift
  valor=
  for pasta in "$@"; do
    if [ -s "$pasta/$nome" ]; then valor=$(cat "$pasta/$nome"); break; fi
  done
  if [ -z "$valor" ]; then valor=$(sorteia); echo "segredo $nome sorteado"; fi
  for pasta in "$@"; do
    [ -s "$pasta/$nome" ] || printf '%s\n' "$valor" > "$pasta/$nome"
  done
}
garante postgres /segredos/banco
# A senha do dono das tabelas só na migração (e nos comandos de dono): o rapa não a vê.
garante dono /segredos/dono
rm -f /segredos/rapa/dono
garante app /segredos/rapa
garante despachante /segredos/rapa
garante webhooks /segredos/rapa
garante oidc /segredos/rapa /segredos/keycloak
garante keycloak /segredos/keycloak
# A senha do admin do Keycloak (o usuário provisório do realm master).
if [ ! -s /segredos/keycloak/admin ]; then
  sorteia > /segredos/keycloak/admin
  echo "senha do admin do Keycloak sorteada"
fi
chmod 0755 /segredos/*
chmod 0444 /segredos/*/*

# O endereço público: RAPA_DOMINIO ou o hostname da VPS.
dominio=${RAPA_DOMINIO:-}
origem=RAPA_DOMINIO
if [ -z "$dominio" ]; then
  dominio=$(cat /host/hostname 2>/dev/null || true)
  origem="hostname da VPS"
fi
dominio=$(printf '%s' "$dominio" | tr -d '[:space:]' | tr 'A-Z' 'a-z' |
  sed -e 's#^https\?://##' -e 's#[/:].*$##' -e 's#\.$##')
if ! printf '%s' "$dominio" |
  grep -Eq '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$'; then
  echo "ERRO: endereço público inválido ou ausente ('$dominio', de $origem)." >&2
  echo "Defina RAPA_DOMINIO com o nome DNS que aponta para esta VPS e suba de novo." >&2
  exit 1
fi
anterior=$(cat /publico/dominio 2>/dev/null || true)
if [ -n "$anterior" ] && [ "$anterior" != "$dominio" ]; then
  echo "AVISO: o endereço público mudou de $anterior para $dominio. Se rapa, keycloak e caddy" \
    "não reiniciarem nesta implantação, rode na pasta do projeto:" \
    "docker compose restart rapa keycloak caddy"
fi
printf '%s\n' "$dominio" > /publico/dominio
chmod 0755 /publico /importacao
chmod 0444 /publico/dominio
# O Caddyfile e o realm vêm da imagem. O Caddy relê o Caddyfile quando é reiniciado (o compose
# o reinicia quando o preparar muda); o Keycloak só importa o realm se ele ainda não existe.
install -m 0444 /etc/rapa/Caddyfile /publico/Caddyfile
install -m 0444 /etc/rapa/realm-rapa.json /importacao/realm-rapa.json

mkdir -p /dados/trabalho /dados/artefatos /dados/arquivos /dados/sessoes
chown 10001:10001 /dados /dados/trabalho /dados/artefatos /dados/arquivos /dados/sessoes

echo "RaPA: https://$dominio (endereço de $origem)"
echo "Keycloak: https://$dominio/sso/admin, usuário admin;" \
  "senha: docker exec rapa-keycloak cat /segredos/admin"
