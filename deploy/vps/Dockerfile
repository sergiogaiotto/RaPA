# Imagem do RaPA numa VPS (docker-compose.yml da raiz do repositório): a imagem de controle com
# os scripts desta pasta, o Caddyfile, o realm e o tema de login do Keycloak e a configuração de
# uma máquina só.
# O GitHub Actions a publica em ghcr.io/<dono>/rapa-vps (.github/workflows/imagem-vps.yml); o
# compose só baixa imagens prontas. À mão, da raiz do repositório:
#
#   docker build -f deploy/docker/Dockerfile --target controle -t rapa-controle .
#   docker build --build-arg BASE=rapa-controle -t ghcr.io/sergiogaiotto/rapa-vps:main deploy/vps
#   deploy/ci/testar-vps.sh ghcr.io/sergiogaiotto/rapa-vps:main
#
# O usuário continua o 10001 da imagem de controle. Os serviços que precisam de root (preparar,
# e rapa só para o /etc/hosts) o pedem no compose; o ambiente.sh desce para o 10001 antes de
# rodar o RaPA.

ARG BASE=rapa-controle
FROM ${BASE}
LABEL org.opencontainers.image.title="rapa-vps" \
      org.opencontainers.image.description="RaPA numa VPS só, com Docker Compose (deploy/vps)"
# As correções do Debian do dia, também nos pacotes que já vêm na base (a publicação semanal
# reconstrói a imagem por isso). ATUALIZAR_DEBIAN=0 só para construir sem rede.
ARG ATUALIZAR_DEBIAN=1
USER 0:0
RUN if [ "$ATUALIZAR_DEBIAN" = 1 ]; then \
      apt-get update \
      && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
      && rm -rf /var/lib/apt/lists/*; \
    fi
USER 10001:10001
COPY preparar.sh ambiente.sh migrar.sh preparar_banco.py Caddyfile realm-rapa.json /etc/rapa/
# O tema da tela de login do Keycloak (o preparar o põe no volume que o Keycloak monta).
COPY tema-keycloak /etc/rapa/tema-keycloak/
# Uma máquina só: execuções e gravações num Chromium local (sem o sandbox do Chromium, que o
# seccomp padrão do Docker recusa), sem OpenBao, artefatos no volume /dados e sem métricas.
# O endereço público, as URLs do banco e as chaves vêm do ambiente.sh.
ENV RAPA_JWT_AUDIENCE=rapa-api \
    RAPA_OIDC_CLIENT_ID=rapa-interface \
    RAPA_COOKIE_SEGURO=1 \
    RAPA_EXECUTOR=local \
    RAPA_SESSOES_EXECUTOR=local \
    RAPA_CHROMIUM_PATH=/usr/bin/chromium \
    RAPA_ARGS_NAVEGADOR=--no-sandbox \
    RAPA_COFRE=nenhum \
    RAPA_ARMAZENAMENTO=local \
    RAPA_PASTA_TRABALHO=/dados/trabalho \
    RAPA_PASTA_ARTEFATOS=/dados/artefatos \
    RAPA_PASTA_ARQUIVOS=/dados/arquivos \
    RAPA_PASTA_SESSOES=/dados/sessoes \
    RAPA_METRICAS_PORTA=0 \
    TZ=America/Sao_Paulo
ENTRYPOINT ["/bin/sh", "/etc/rapa/ambiente.sh", "/usr/bin/tini", "--"]
CMD ["python", "-m", "rapa.server", "--host", "0.0.0.0", "--port", "8000"]
# Pelo ambiente.sh: como root (o serviço rapa), a conferência também roda como 10001.
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 \
    CMD ["/bin/sh", "/etc/rapa/ambiente.sh", "python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=5).status == 200 else 1)"]
