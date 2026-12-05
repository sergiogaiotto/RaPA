# Roda a cada subida, como root, antes de tudo (serviço preparar do docker-compose.yml da raiz):
# sorteia as senhas que faltam, cada uma só nos volumes de quem a lê; decide o endereço público
# (RAPA_DOMINIO ou o hostname da VPS, e RAPA_PORTA_HTTP); põe o Caddyfile, o realm e o tema de
# login do Keycloak nos volumes deles e acerta o dono das pastas de dados.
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

# O endereço público: RAPA_DOMINIO ou o hostname da VPS, com https://; com RAPA_PORTA_HTTP,
# http:// nessa porta (sem HTTPS, para uma VPS com outro proxy nas portas 80 e 443).
dominio=${RAPA_DOMINIO:-}
origem=RAPA_DOMINIO
if [ -z "$dominio" ]; then
  dominio=$(cat /host/hostname 2>/dev/null || true)
  origem="hostname da VPS"
fi
porta=$(printf '%s' "${RAPA_PORTA_HTTP:-}" | tr -d '[:space:]')
if [ -n "$porta" ] && { ! printf '%s' "$porta" | grep -Eq '^[1-9][0-9]{0,4}$' ||
  [ "$porta" -gt 65535 ] || [ "$porta" = 443 ]; }; then
  echo "ERRO: RAPA_PORTA_HTTP inválida ('$porta'): um número de 1 a 65535, fora o 443." >&2
  exit 1
fi
bruto=$(printf '%s' "$dominio" | tr -d '[:space:]' | tr 'A-Z' 'a-z')
dominio=$(printf '%s' "$bruto" | sed -e 's#^https\?://##' -e 's#[/:].*$##' -e 's#\.$##')
# Um esquema ou uma porta em RAPA_DOMINIO: a porta publicada vem de RAPA_PORTA_HTTP (o Compose
# a lê antes do preparar rodar). No HTTPS ficam de fora, como sempre ficaram; com a porta, têm
# de bater com ela.
dada=$(printf '%s' "$bruto" | sed -n -e 's#^https\?://##' -e 's#^[^/:]*:\([^/]*\).*$#\1#p')
case $bruto in
  http://*) esquema=http ;;
  https://*) esquema=https ;;
  *) esquema= ;;
esac
exemplo="RAPA_DOMINIO=vps.suaempresa.com.br e RAPA_PORTA_HTTP=8082"
if [ -z "$porta" ] && { [ "$esquema" = http ] || [ "${dada:-443}" != 443 ]; }; then
  echo "AVISO: o esquema e a porta de RAPA_DOMINIO ('$bruto') ficam de fora: o endereço é" \
    "https://$dominio. Para http:// numa porta, defina RAPA_PORTA_HTTP ($exemplo)."
fi
if [ -n "$porta" ] && { [ "$esquema" = https ] || [ "${dada:-$porta}" != "$porta" ]; }; then
  echo "ERRO: RAPA_DOMINIO ('$bruto') pede outro esquema ou outra porta que RAPA_PORTA_HTTP." >&2
  echo "Defina RAPA_DOMINIO só com o nome e a porta em RAPA_PORTA_HTTP ($exemplo)." >&2
  exit 1
fi
ip='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
if ! printf '%s' "$dominio" |
  grep -Eq '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$' &&
  ! { [ -n "$porta" ] && printf '%s' "$dominio" | grep -Eq "^($ip\.){3}$ip\$"; }; then
  echo "ERRO: endereço público inválido ou ausente ('$dominio', de $origem)." >&2
  echo "Defina RAPA_DOMINIO com o nome DNS que aponta para esta VPS (um IP, só com" \
    "RAPA_PORTA_HTTP) e suba de novo." >&2
  exit 1
fi
if [ -n "$porta" ]; then
  endereco="http://$dominio"
  [ "$porta" = 80 ] || endereco="$endereco:$porta"
else
  endereco="https://$dominio"
fi
# O endereço da subida anterior. Um preparar de antes do RAPA_PORTA_HTTP (uma RAPA_VERSAO
# antiga) só grava o dominio: um endereco mais velho que ele não vale mais (o mesmo teste do
# caddy e do keycloak no compose).
anterior=
if [ -s /publico/endereco ] && ! [ /publico/dominio -nt /publico/endereco ]; then
  anterior=$(cat /publico/endereco)
elif [ -s /publico/dominio ]; then
  anterior="https://$(cat /publico/dominio)"
fi
if [ -n "$anterior" ] && [ "$anterior" != "$endereco" ]; then
  echo "AVISO: o endereço público mudou de $anterior para $endereco. Se rapa, keycloak e caddy" \
    "não reiniciarem nesta implantação, rode na pasta do projeto:" \
    "docker compose restart rapa keycloak caddy"
fi
printf '%s\n' "$dominio" > /publico/dominio
printf '%s\n' "$endereco" > /publico/endereco
# Os dois com a mesma hora: o endereco vale enquanto o dominio não for mais novo que ele.
touch -r /publico/dominio /publico/endereco
chmod 0755 /publico /importacao
chmod 0444 /publico/dominio /publico/endereco
# O Caddyfile e o realm vêm da imagem. O Caddy relê o Caddyfile quando é reiniciado (o compose
# o reinicia quando o preparar muda); o Keycloak só importa o realm se ele ainda não existe.
install -m 0444 /etc/rapa/Caddyfile /publico/Caddyfile
install -m 0444 /etc/rapa/realm-rapa.json /importacao/realm-rapa.json
# O tema da tela de login (o loginTheme do realm): o da imagem, inteiro, no volume que o Keycloak
# monta em /opt/keycloak/themes/rapa; ele o relê quando reinicia. O compose de antes do tema não
# monta o volume: a tela fica a padrão do Keycloak, e o resto sobe.
if [ -d /tema-keycloak ]; then
  find /tema-keycloak -mindepth 1 -delete
  cp -R /etc/rapa/tema-keycloak/. /tema-keycloak/
  chmod -R u=rwX,go=rX /tema-keycloak
else
  echo "AVISO: o docker-compose.yml deste projeto é anterior ao tema da tela de login e não" \
    "monta o volume tema_keycloak. Use o docker-compose.yml novo (deploy/vps/README.md)."
fi

mkdir -p /dados/trabalho /dados/artefatos /dados/arquivos /dados/sessoes
chown 10001:10001 /dados /dados/trabalho /dados/artefatos /dados/arquivos /dados/sessoes

echo "RaPA: $endereco (endereço de $origem)"
echo "Keycloak: $endereco/sso/admin, usuário admin;" \
  "senha: docker exec rapa-keycloak cat /segredos/admin"
if [ -n "$porta" ]; then
  echo "AVISO: sem HTTPS. Senhas, cookies de sessão e as telas das gravações passam abertos" \
    "pela rede até a VPS."
fi
# O compose de antes do RAPA_PORTA_HTTP não a repassa (o deste repositório repassa, vazia).
if [ -z "${RAPA_PORTA_HTTP+x}" ]; then
  echo "AVISO: o docker-compose.yml deste projeto é anterior ao RAPA_PORTA_HTTP e não a repassa." \
    "Para o RaPA em http:// numa porta, use o docker-compose.yml novo (deploy/vps/README.md)."
fi
