# RaPA numa VPS (Docker Compose)

`docker-compose.yml` sobe o RaPA inteiro numa máquina só, com HTTPS, a partir de um arquivo autocontido: a imagem é construída direto deste repositório no GitHub, e os scripts, o realm do Keycloak e o Caddyfile vão embutidos. Serve para o Gerenciador Docker da Hostinger (Compose a partir de URL) ou para qualquer VPS com Docker e Compose 2.23 ou mais novo.

| Serviço | O que faz |
| --- | --- |
| `preparar` | Gera as senhas internas no volume `segredos` (só na primeira subida) e acerta o dono das pastas de dados. Roda e sai. |
| `banco` (`rapa-banco`) | PostgreSQL 18 com os bancos `rapa` e `keycloak`. |
| `migracao` | Cria ou acerta os papéis `rapa_owner`, `rapa_app`, `rapa_dispatcher` e `keycloak` e aplica as migrações do RaPA. Roda e sai. |
| `rapa` (`rapa`) | `python -m rapa.server`: interface, REST (`/v1`), MCP (`/mcp`) e despachante, com as execuções e as gravações num Chromium dentro do próprio contêiner. |
| `keycloak` (`rapa-keycloak`) | Login e tokens, em `https://DOMINIO/sso` (console em `/sso/admin`). |
| `caddy` | HTTPS automático (Let's Encrypt) nas portas 80 e 443. |

## Requisitos

- VPS com Docker. Na Hostinger, o sistema com Docker (o Gerenciador Docker aparece no painel da VPS).
- 4 GB de memória no mínimo (8 GB recomendados: Chromium, Keycloak e PostgreSQL juntos) e 20 GB de disco livres.
- Portas 80 e 443 livres na VPS (nenhum outro proxy ou site ocupando).
- Um nome DNS apontando para o IP da VPS: um subdomínio seu com registro **A** (por exemplo `rapa.suaempresa.com.br`) ou o nome que a Hostinger dá à VPS (`srvNNNNNN.hstgr.cloud`, na Visão geral da VPS). Sem isso, o Caddy não consegue o certificado e o login não funciona.

## Variáveis

| Variável | Obrigatória | O que é |
| --- | --- | --- |
| `RAPA_DOMINIO` | sim | O nome DNS acima, sem `https://` e sem barra. |
| `RAPA_ADMIN_SENHA` | sim | Senha do usuário `admin` do console do Keycloak. Use uma senha forte. |
| `RAPA_VERSAO` | não | Ramo ou tag do repositório de onde a imagem é construída (padrão `main`). |
| `RAPA_CONCORRENCIA` | não | Execuções de robôs ao mesmo tempo (padrão 2). |
| `RAPA_SESSOES_POR_EMPRESA`, `RAPA_SESSOES_MAX` | não | Gravações abertas ao mesmo tempo por empresa (padrão 1) e no total (padrão 2). |
| `RAPA_DOCS_API` | não | `1` liga o Swagger em `/v1/docs` (padrão 0). |

As demais senhas (banco, papéis, segredo do cliente OIDC, chave dos webhooks) são geradas sozinhas na primeira subida e ficam no volume `segredos`. Não apague esse volume sem apagar também o volume `banco`: as senhas do banco e do Keycloak nasceram dele.

## 1. Publicar pelo Gerenciador Docker da Hostinger

1. Aponte o DNS (registro A do domínio para o IP da VPS) e espere propagar, ou use o `srvNNNNNN.hstgr.cloud`.
2. Painel da VPS → **Gerenciador Docker** → **Compose** → **URL**. Cole:

   ```
   https://github.com/sergiogaiotto/RaPA/blob/main/deploy/vps/docker-compose.yml
   ```

   Se o painel recusar o link do GitHub, use o arquivo cru: `https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/deploy/vps/docker-compose.yml`.
3. **Nome do projeto**: `rapa`. O aviso "expected string to have >=3 characters" aparece enquanto o campo está sendo digitado; com o URL preenchido, `rapa` vale. Se insistir, use `rapa-vps`.
4. Nas variáveis de ambiente do projeto, defina `RAPA_DOMINIO` e `RAPA_ADMIN_SENHA` (e as opcionais que quiser).
5. **Implantar**. A primeira subida demora de 5 a 15 minutos: a imagem do RaPA é construída na VPS (Python, dependências, Chromium e ffmpeg do Debian).

Se o painel não oferecer as variáveis de ambiente, abra o **Console web** da VPS, ache a pasta do projeto pela coluna CONFIG FILES de `docker compose ls`, crie nela o arquivo `.env` e suba de novo:

```bash
docker compose ls
```

```bash
cd /docker/rapa && printf 'RAPA_DOMINIO=rapa.suaempresa.com.br\nRAPA_ADMIN_SENHA=TROQUE-ESTA-SENHA\n' > .env && chmod 600 .env
```

```bash
docker compose up -d
```

(Troque `/docker/rapa` pela pasta que `docker compose ls` mostrar.)

### Fora da Hostinger

Em qualquer VPS com Docker, na mesma pasta do `docker-compose.yml` e do `.env`:

```bash
docker compose up -d
```

## 2. Conferir

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}'
```

`rapa` deve ficar `healthy`, `rapa-banco` `healthy` e `rapa-keycloak` e o `caddy` `Up`; `preparar` e `migracao` saem com `Exited (0)`. Os logs:

```bash
docker logs --tail 50 rapa
```

```bash
docker logs --tail 50 rapa-keycloak
```

Abra `https://DOMINIO/saude`: responde `{"estado":"ok",...}`.

## 3. Primeiro acesso: a organização no Keycloak

A empresa de cada pessoa vem da Organização dela no Keycloak; os papéis vêm do banco do RaPA. Em `https://DOMINIO/sso/admin`, entre com `admin` e `RAPA_ADMIN_SENHA` e troque para o realm **rapa** (seletor no alto, à esquerda).

1. **Organizations** → **Create organization**: nome (por exemplo `Minha Empresa`), **Alias** (por exemplo `minha-empresa`; é por ele que o RaPA liga a empresa) e o domínio dos e-mails (por exemplo `suaempresa.com.br`).
2. **Users** → **Create new user**: usuário, e-mail, nome e sobrenome, **Email verified** ligado → **Create**. Na aba **Credentials** → **Set password**, com **Temporary** desligado. Copie o **ID** do usuário (o `sub`).
3. **Organizations** → `minha-empresa` → **Members** → **Add member** → **Add realm user** → escolha a pessoa. Uma pessoa pertence a uma organização só.
4. Recomendado: no realm **master**, crie um administrador definitivo (Users → Create, Role mapping → `admin`) e apague o `admin` temporário, que o Keycloak 26 marca como provisório.

O login pede o usuário (ou e-mail) numa tela e a senha na seguinte: é o fluxo das Organizations do Keycloak 26. O realm não tem envio de e-mail configurado, então "esqueci a senha" fica desligado; a senha é trocada pelo console.

## 4. A empresa no RaPA

No **Console web** da VPS, com o ID copiado no passo 3.2:

```bash
docker exec rapa sh /etc/rapa/ambiente.sh python -m rapa.control.admin empresa criar "Minha Empresa" --organizacao minha-empresa --admin ID_DO_USUARIO --nome-admin "Nome da pessoa" --area "Fiscal" --vagas 2 --por admin
```

O comando imprime o identificador da empresa. A ligação vale em até 60 segundos, sem reiniciar. Abra `https://DOMINIO`, clique em **Entrar com a conta corporativa** e entre com o usuário do passo 3: a pessoa entra como administradora da empresa e dá os papéis aos outros na tela **Empresa**. Quem entrar pela primeira vez depois aparece sem papel.

Outros comandos de administração (`consumo`, `area`, `usuario`) usam o mesmo prefixo `docker exec rapa sh /etc/rapa/ambiente.sh`. Os que mexem na empresa como dona das tabelas (`congelar`, `descongelar`, `exportar`, `apagar`) precisam também de `-e RAPA_COMO_DONO=1` logo depois de `docker exec` (veja [docs/OPERACAO.md](../../docs/OPERACAO.md)).

## API REST e MCP

Os tokens da REST (`/v1`) e do MCP (`/mcp`) são os do Keycloak, com a audiência `rapa-api` e a claim `organization`. Para um agente ou outro sistema, crie no realm `rapa` um cliente próprio seguindo "Outros clientes da API" em [deploy/keycloak/README.md](../keycloak/README.md).

## Atualizar

A imagem é reconstruída do ramo de `RAPA_VERSAO` a cada subida (`pull_policy: build`). Pelo painel, use **Reimplantar**; pelo console, na pasta do projeto:

```bash
docker compose up -d --build
```

A migração do banco roda sozinha antes de o RaPA subir.

## Backup

O que importa está em dois volumes: o banco (`rapa-banco`) e os artefatos das execuções (volume `dados`). Um dump completo (RaPA e Keycloak):

```bash
docker exec rapa-banco pg_dumpall -U postgres | gzip > rapa-$(date +%F).sql.gz
```

Guarde também o volume `segredos` (as senhas internas), por exemplo com:

```bash
docker run --rm -v rapa_segredos:/s:ro -v "$PWD":/b alpine tar czf /b/rapa-segredos-$(date +%F).tgz -C /s .
```

(O nome do volume leva o nome do projeto na frente; confira com `docker volume ls`.)

## O que muda em relação ao Kubernetes

O compose é a forma de rodar o RaPA numa máquina só. O deploy de produção do projeto continua sendo o chart de `deploy/helm` no EKS do AWS Outposts, e esta forma abre mão de três coisas:

- **Isolamento das execuções**: cada robô roda num Chromium dentro do contêiner `rapa` (com `--no-sandbox`, porque o perfil seccomp padrão do Docker recusa os namespaces do sandbox do Chromium), não num pod de uso único no gVisor. A guarda de saída do RaPA continua recusando a própria máquina, o metadata da nuvem e as redes internas.
- **Cofre**: sem OpenBao (`RAPA_COFRE=nenhum`). Robôs que digitam credenciais do cofre (login em portal, certificado A1) falham sem digitar nada; robôs que só recebem entradas funcionam.
- **Armazenamento**: os artefatos (telas, vídeos de falha, downloads) ficam no volume `dados`, sem S3 nem cifra por execução.

O hub de LLM também fica desligado: a revisão da gravação e o conserto mostram só as sugestões das regras.

## Problemas comuns

- **O site não abre ou o certificado falha**: o DNS ainda não aponta para a VPS, ou outra coisa ocupa as portas 80 e 443. `docker logs <contêiner do caddy>` mostra o motivo.
- **"Sua conta não tem acesso ao RaPA"** depois do login: a pessoa não é membro da organização (passo 3.3), ou a empresa não foi criada no RaPA com `--organizacao` igual ao alias (passo 4), ou foi criada há menos de 60 segundos. Pela REST, o mesmo caso responde "o token não informa a empresa do usuário" quando falta a organização.
- **"O provedor de identidade não confirmou o login"**: o RaPA não alcançou o Keycloak pelo endereço público (certificado ainda não emitido, ou o Keycloak ainda subindo). Veja `docker logs rapa-keycloak` e o log do Caddy.
- **`migracao` sai com erro de senha do `postgres`**: o volume `segredos` foi apagado e o `banco` não. Restaure o backup dos segredos ou apague os dois volumes (perde os dados).
- **Mudar o domínio depois**: o realm já foi importado com o domínio antigo. No console do Keycloak, em Clients → `rapa-interface`, troque os **Valid redirect URIs**, **Web origins** e **Valid post logout redirect URIs** para o domínio novo.
