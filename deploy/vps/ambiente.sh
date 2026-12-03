# Ponto de entrada da imagem da VPS: monta as URLs do banco e do Keycloak e as chaves a partir
# dos segredos (/segredos; o do dono, só com RAPA_COMO_DONO=1, de /segredos-dono) e do endereço
# público (/publico), e executa o comando. Como root (o serviço rapa), põe o endereço público
# no /etc/hosts apontando para o Caddy e desce para o usuário 10001. Também serve para a linha
# de comando de administração:
#   docker exec rapa sh /etc/rapa/ambiente.sh python -m rapa.control.admin ...
set -eu
s=${RAPA_SEGREDOS:-/segredos}
p=${RAPA_PUBLICO:-/publico}
d=${RAPA_SEGREDOS_DONO:-/segredos-dono}
export RAPA_DATABASE_URL="postgresql://rapa_app:$(cat "$s/app")@banco:5432/rapa"
export RAPA_DISPATCHER_DATABASE_URL="postgresql://rapa_dispatcher:$(cat "$s/despachante")@banco:5432/rapa"
export RAPA_OIDC_CLIENT_SECRET="$(cat "$s/oidc")"
export RAPA_CHAVE_WEBHOOKS="$(cat "$s/webhooks")"
if [ "${RAPA_COMO_DONO:-0}" = "1" ]; then
  export RAPA_OWNER_DATABASE_URL="postgresql://rapa_owner:$(cat "$d/dono")@banco:5432/rapa"
fi
dominio=
if [ -s "$p/dominio" ]; then
  read -r dominio < "$p/dominio"
  # O endereço inteiro (http:// e a porta, com RAPA_PORTA_HTTP); um preparar antigo só grava
  # o nome.
  endereco="https://$dominio"
  if [ -s "$p/endereco" ]; then read -r endereco < "$p/endereco"; fi
  export RAPA_PUBLIC_URL="$endereco"
  export RAPA_JWT_ISSUER="$endereco/sso/realms/rapa"
  export RAPA_JWKS_URL="$RAPA_JWT_ISSUER/protocol/openid-connect/certs"
  export RAPA_OIDC_REDIRECT_URI="$endereco/auth/oidc/retorno"
  case $endereco in
    http://*)
      # Sem HTTPS: o cookie da sessão sem Secure (o navegador recusaria) e as chaves dos
      # tokens direto do Keycloak, pela rede interna.
      export RAPA_COOKIE_SEGURO=0
      export RAPA_JWKS_URL="http://keycloak:8080/sso/realms/rapa/protocol/openid-connect/certs"
      ;;
  esac
fi
if [ "$(id -u)" = "0" ]; then
  # O RaPA chama o Keycloak pelo nome público (emissor, JWKS e troca do código):
  # dentro da rede, o nome cai direto no Caddy, com o mesmo certificado. Um IP (só com
  # RAPA_PORTA_HTTP) vai pela VPS.
  hosts=${RAPA_ARQUIVO_HOSTS:-/etc/hosts}
  if [ -n "$dominio" ] && [ -n "${CADDY_IP:-}" ] && [ "${dominio#*[a-z]}" != "$dominio" ] &&
    ! grep -qxF "$CADDY_IP $dominio" "$hosts"; then
    printf '%s %s\n' "$CADDY_IP" "$dominio" >> "$hosts"
  fi
  # O root do contêiner tem HOME=/root (compose); o RaPA, a pasta gravável de sempre.
  export HOME=/tmp
  exec setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs -- "$@"
fi
exec "$@"
