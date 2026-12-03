# RaPA numa VPS (Docker Compose)

O [`docker-compose.yml`](../../docker-compose.yml) da raiz do repositório sobe o RaPA inteiro numa máquina só, com HTTPS, sem nenhuma variável obrigatória e só com imagens prontas: nada é construído na VPS. Serve para o Gerenciador Docker da Hostinger (Compose a partir de URL) ou para qualquer VPS com Docker e o Compose v2.

| Serviço | O que faz |
| --- | --- |
| `preparar` | A cada subida: decide o endereço público (`RAPA_DOMINIO` ou o hostname da VPS), sorteia as senhas que faltam (cada uma só no volume de quem a lê), põe o Caddyfile e o realm do Keycloak nos volumes deles e acerta o dono das pastas de dados. Roda e sai. |
| `banco` (`rapa-banco`) | PostgreSQL 18 com os bancos `rapa` e `keycloak`. |
| `migracao` | Cria ou acerta os papéis `rapa_owner`, `rapa_app`, `rapa_dispatcher` e `keycloak` e aplica as migrações do RaPA. Roda e sai. |
| `rapa` (`rapa`) | `python -m rapa.server`: interface, REST (`/v1`), MCP (`/mcp`) e despachante, com as execuções e as gravações num Chromium dentro do próprio contêiner. Roda como o usuário 10001, sem nenhuma capacidade. |
| `keycloak` (`rapa-keycloak`) | Login e tokens, em `https://DOMINIO/sso` (console em `/sso/admin`). |
| `caddy` | HTTPS automático (Let's Encrypt) nas portas 80 e 443. |

## A imagem

`preparar`, `migracao` e `rapa` usam `ghcr.io/sergiogaiotto/rapa-vps`: a imagem de controle (`deploy/docker/Dockerfile`) com os scripts, o Caddyfile e o realm desta pasta ([Dockerfile](Dockerfile)). O workflow [`.github/workflows/imagem-vps.yml`](../../.github/workflows/imagem-vps.yml) a constrói, confere e publica a cada mudança no `main` (e quando rodado à mão em **Actions** → **imagem-vps** → **Run workflow**), com as etiquetas `main` e `sha-<commit>`.

Na primeira publicação, confira em `https://github.com/sergiogaiotto/RaPA/pkgs/container/rapa-vps` que o pacote é público. Se estiver privado: **Package settings** → **Change visibility** → **Public**. Uma imagem privada a VPS não consegue baixar.

## Requisitos

- VPS com Docker. Na Hostinger, o sistema com Docker (o Gerenciador Docker aparece no painel da VPS).
- 4 GB de memória no mínimo (8 GB recomendados: Chromium, Keycloak e PostgreSQL juntos) e 20 GB de disco livres.
- Portas 80 e 443 livres na VPS (nenhum outro proxy ou site ocupando).
- Um nome DNS que aponte para o IP da VPS. Na Hostinger, o próprio hostname da VPS (`srvNNNNNN.hstgr.cloud`, na Visão geral) já serve e é o padrão. Para um subdomínio seu, crie o registro **A** (por exemplo `rapa.suaempresa.com.br`) e defina `RAPA_DOMINIO`. Sem DNS, o Caddy não consegue o certificado e o login não funciona.

## Variáveis (todas opcionais)

| Variável | O que é |
| --- | --- |
| `RAPA_DOMINIO` | Outro nome DNS para o endereço público, sem `https://` e sem barra (padrão: o hostname da VPS). |
| `RAPA_ADMIN_SENHA` | Senha inicial do `admin` do console do Keycloak. Só vale na primeira subida; sem ela, a senha é sorteada. |
| `RAPA_VERSAO` | Etiqueta da imagem (padrão `main`; `sha-<commit>` fixa uma versão). |
| `RAPA_CONCORRENCIA` | Execuções de robôs ao mesmo tempo (padrão 2). |
| `RAPA_SESSOES_POR_EMPRESA`, `RAPA_SESSOES_MAX` | Gravações abertas ao mesmo tempo por empresa (padrão 1) e no total (padrão 2). |
| `RAPA_DOCS_API` | `1` liga o Swagger em `/v1/docs` (padrão 0). |

As senhas internas (banco, papéis, segredo do cliente OIDC, chave dos webhooks) são sorteadas na primeira subida e ficam nos volumes `segredos_banco`, `segredos_rapa` e `segredos_keycloak`. Não apague esses volumes sem apagar também o volume `banco`: as senhas do banco e do Keycloak nasceram deles.

O endereço público é decidido de novo a cada subida. Se você usa `RAPA_DOMINIO`, ela tem de estar em todas as subidas (no painel da Hostinger, fica guardada no `.env` do projeto); sem ela, o endereço volta a ser o hostname.

## 1. Publicar pelo Gerenciador Docker da Hostinger

1. Confira que a imagem está publicada e pública (seção "A imagem").
2. Se uma tentativa anterior falhou, apague o projeto dela na lista do Gerenciador Docker.
3. Painel da VPS → **Gerenciador Docker** → **Compose** → **URL**. Cole o endereço do arquivo cru:

   ```
   https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/docker-compose.yml
   ```

   O link `https://github.com/.../blob/...` é uma página HTML, não o YAML. Outra forma: **Compose manual**, colando o conteúdo do `docker-compose.yml`.
4. **Nome do projeto**: de 3 a 64 caracteres, só letras, números, `-` e `_` (por exemplo `rapa_rpa`).
5. **Implantar**. A primeira subida baixa as imagens e leva alguns minutos.
6. Opcional: para um domínio seu, abra o projeto → **Gerenciar** → **Variáveis de ambiente (.env)**, defina `RAPA_DOMINIO` e use **Salvar e implantar**.

### Fora da Hostinger

Em qualquer VPS com Docker, numa pasta vazia:

```bash
curl -fsSLO https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/docker-compose.yml
```

Para um domínio seu (o `.env` mantém o valor nas próximas subidas):

```bash
printf 'RAPA_DOMINIO=rapa.suaempresa.com.br\n' > .env
```

```bash
docker compose -p rapa up -d
```

## 2. Conferir

```bash
docker ps -a --format 'table {{.Names}}\t{{.Status}}'
```

`rapa` e `rapa-banco` devem ficar `healthy`, `rapa-keycloak` e o `caddy` `Up`; `preparar` e `migracao` saem com `Exited (0)`. O log do `preparar` diz o endereço público (troque `rapa_rpa` pelo nome do projeto):

```bash
docker logs rapa_rpa-preparar-1
```

A senha do `admin` do Keycloak:

```bash
docker exec rapa-keycloak cat /segredos/admin
```

Abra `https://DOMINIO/saude`: responde `{"estado":"ok",...}`. Os logs:

```bash
docker logs --tail 50 rapa
```

```bash
docker logs --tail 50 rapa-keycloak
```

## 3. Primeiro acesso: a organização no Keycloak

A empresa de cada pessoa vem da Organização dela no Keycloak; os papéis vêm do banco do RaPA. Em `https://DOMINIO/sso/admin`, entre com `admin` e a senha acima e troque para o realm **rapa** (seletor no alto, à esquerda).

1. **Organizations** → **Create organization**: nome (por exemplo `Minha Empresa`), **Alias** (por exemplo `minha-empresa`; é por ele que o RaPA liga a empresa) e o domínio dos e-mails (por exemplo `suaempresa.com.br`).
2. **Users** → **Create new user**: usuário, e-mail, nome e sobrenome, **Email verified** ligado → **Create**. Na aba **Credentials** → **Set password**, com **Temporary** desligado. Copie o **ID** do usuário (o `sub`).
3. **Organizations** → `minha-empresa` → **Members** → **Add member** → **Add realm user** → escolha a pessoa. Uma pessoa pertence a uma organização só.
4. Recomendado: no realm **master**, crie um administrador definitivo (Users → Create, Role mapping → `admin`) e apague o `admin` temporário, que o Keycloak 26 marca como provisório.

O login pede o usuário (ou e-mail) numa tela e a senha na seguinte: é o fluxo das Organizations do Keycloak 26. O realm não tem envio de e-mail configurado, então "esqueci a senha" fica desligado; a senha é trocada pelo console.

## 4. A empresa no RaPA

No **Console web** da VPS (ou por SSH), com o ID copiado no passo 3.2:

```bash
docker exec rapa sh /etc/rapa/ambiente.sh python -m rapa.control.admin empresa criar "Minha Empresa" --organizacao minha-empresa --admin ID_DO_USUARIO --nome-admin "Nome da pessoa" --area "Fiscal" --vagas 2 --por admin
```

O comando imprime o identificador da empresa. A ligação vale em até 60 segundos, sem reiniciar. Abra `https://DOMINIO`, clique em **Entrar com a conta corporativa** e entre com o usuário do passo 3: a pessoa entra como administradora da empresa e dá os papéis aos outros na tela **Empresa**. Quem entrar pela primeira vez depois aparece sem papel.

Outros comandos de administração (`consumo`, `area`, `usuario`) usam o mesmo prefixo `docker exec rapa sh /etc/rapa/ambiente.sh`. Os que mexem na empresa como dona das tabelas (`congelar`, `descongelar`, `exportar`, `apagar`) precisam também de `-e RAPA_COMO_DONO=1` logo depois de `docker exec` (veja [docs/OPERACAO.md](../../docs/OPERACAO.md)).

## API REST e MCP

Os tokens da REST (`/v1`) e do MCP (`/mcp`) são os do Keycloak, com a audiência `rapa-api` e a claim `organization`. Para um agente ou outro sistema, crie no realm `rapa` um cliente próprio seguindo "Outros clientes da API" em [deploy/keycloak/README.md](../keycloak/README.md).

## Atualizar

Cada mudança no `main` publica uma imagem nova com a etiqueta `main`. Na Hostinger, use **Atualizar** no projeto (baixa as imagens de novo e recria os contêineres). Pelo console, na pasta do projeto (na Hostinger, `/docker/<projeto>`):

```bash
docker compose pull
```

```bash
docker compose up -d
```

A migração do banco roda sozinha antes de o RaPA subir. O painel guarda o compose importado: se o próprio `docker-compose.yml` mudar, cole o novo no editor do projeto e use **Salvar e implantar**.

## Backup

O que importa está nos volumes: o banco (`banco`), os artefatos das execuções (`dados`) e as senhas internas (`segredos_banco`, `segredos_rapa` e `segredos_keycloak`). Um dump completo (RaPA e Keycloak):

```bash
docker exec rapa-banco pg_dumpall -U postgres | gzip > rapa-$(date +%F).sql.gz
```

As senhas internas (troque `rapa_rpa` pelo nome do projeto; `docker volume ls` mostra os volumes):

```bash
docker run --rm --user 0:0 --entrypoint tar -v rapa_rpa_segredos_banco:/s/banco:ro -v rapa_rpa_segredos_rapa:/s/rapa:ro -v rapa_rpa_segredos_keycloak:/s/keycloak:ro -v "$PWD":/b ghcr.io/sergiogaiotto/rapa-vps:main czf /b/rapa-segredos-$(date +%F).tgz -C /s .
```

## O que muda em relação ao Kubernetes

O compose é a forma de rodar o RaPA numa máquina só. O deploy de produção do projeto continua sendo o chart de `deploy/helm` no EKS do AWS Outposts, e esta forma abre mão de três coisas:

- **Isolamento das execuções**: cada robô roda num Chromium dentro do contêiner `rapa` (com `--no-sandbox`, porque o perfil seccomp padrão do Docker recusa os namespaces do sandbox do Chromium), não num pod de uso único no gVisor. A guarda de saída do RaPA continua recusando a própria máquina, o metadata da nuvem e as redes internas.
- **Cofre**: sem OpenBao (`RAPA_COFRE=nenhum`). Robôs que digitam credenciais do cofre (login em portal, certificado A1) falham sem digitar nada; robôs que só recebem entradas funcionam.
- **Armazenamento**: os artefatos (telas, vídeos de falha, downloads) ficam no volume `dados`, sem S3 nem cifra por execução.

O hub de LLM também fica desligado: a revisão da gravação e o conserto mostram só as sugestões das regras.

## Problemas comuns

- **"Docker project not found" ou "Implantação falhou"** ao implantar pelo painel: nenhum contêiner chegou a subir. O motivo está no log do painel (troque `rapa_rpa` pelo nome do projeto):

  ```bash
  cat /docker/rapa_rpa/.build.log
  ```

  As causas conhecidas: o link `github.com/.../blob/...` em vez do arquivo cru; a imagem `rapa-vps` ainda não publicada ou privada (`denied`, `unauthorized` ou `manifest unknown` no log); um compose com mais de 8192 caracteres, variáveis obrigatórias, `name:` no topo ou `build:` (o deste repositório não tem nada disso); um projeto anterior com o mesmo nome em estado quebrado (apague e recrie).
- **"Too small: expected string to have >=3 characters"** no nome do projeto: o nome precisa de pelo menos 3 caracteres.
- **`preparar` sai com "ERRO: endereço público inválido"**: o hostname da VPS não é um nome DNS completo. Defina `RAPA_DOMINIO` e implante de novo.
- **O site não abre ou o certificado falha**: o DNS ainda não aponta para a VPS, ou outra coisa ocupa as portas 80 e 443. `docker logs <contêiner do caddy>` mostra o motivo.
- **"Sua conta não tem acesso ao RaPA"** depois do login: a pessoa não é membro da organização (passo 3.3), ou a empresa não foi criada no RaPA com `--organizacao` igual ao alias (passo 4), ou foi criada há menos de 60 segundos. Pela REST, o mesmo caso responde "o token não informa a empresa do usuário" quando falta a organização.
- **"O provedor de identidade não confirmou o login"**: o RaPA não alcançou o Keycloak pelo endereço público (certificado ainda não emitido, ou o Keycloak ainda subindo). Veja `docker logs rapa-keycloak` e o log do Caddy.
- **`migracao` sai com erro de senha do `postgres`**: os volumes de segredos foram apagados e o `banco` não. Restaure o backup dos segredos ou apague todos esses volumes (perde os dados).
- **Mudar o domínio depois**: o realm já foi importado com o domínio antigo. Depois de mudar `RAPA_DOMINIO`, no console do Keycloak, em Clients → `rapa-interface`, troque os **Valid redirect URIs**, **Web origins** e **Valid post logout redirect URIs** para o domínio novo.
