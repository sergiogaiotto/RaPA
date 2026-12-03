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
  export RAPA_PUBLIC_URL="https://$dominio"
  export RAPA_JWT_ISSUER="https://$dominio/sso/realms/rapa"
  export RAPA_JWKS_URL="https://$dominio/sso/realms/rapa/protocol/openid-connect/certs"
  export RAPA_OIDC_REDIRECT_URI="https://$dominio/auth/oidc/retorno"
fi
if [ "$(id -u)" = "0" ]; then
  # O RaPA chama o Keycloak pelo nome público (emissor, JWKS e troca do código):
  # dentro da rede, o nome cai direto no Caddy, com o mesmo certificado.
  hosts=${RAPA_ARQUIVO_HOSTS:-/etc/hosts}
  if [ -n "$dominio" ] && [ -n "${CADDY_IP:-}" ] &&
    ! grep -qxF "$CADDY_IP $dominio" "$hosts"; then
    printf '%s %s\n' "$CADDY_IP" "$dominio" >> "$hosts"
  fi
  # O root do contêiner tem HOME=/root (compose); o RaPA, a pasta gravável de sempre.
  export HOME=/tmp
  exec setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs -- "$@"
fi
exec "$@"
