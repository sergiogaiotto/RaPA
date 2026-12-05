# RaPA numa VPS (Docker Compose)

O [`docker-compose.yml`](../../docker-compose.yml) da raiz do repositório sobe o RaPA inteiro numa máquina só, com HTTPS (ou em `http://` numa porta, quando outro proxy já ocupa as portas 80 e 443), sem nenhuma variável obrigatória e só com imagens prontas: nada é construído na VPS. Serve para o Gerenciador Docker da Hostinger (Compose a partir de URL) ou para qualquer VPS x86_64 (amd64) com Docker e o Docker Compose 2.20 ou mais novo (2.24 com `RAPA_PORTA_HTTP`).

| Serviço | O que faz |
| --- | --- |
| `preparar` | A cada subida: decide o endereço público (`RAPA_DOMINIO` ou o hostname da VPS), sorteia as senhas que faltam (cada uma só no volume de quem a lê), põe o Caddyfile e o realm do Keycloak nos volumes deles e acerta o dono das pastas de dados. Roda e sai. Quando ele muda (outro `RAPA_DOMINIO`, outra imagem), o Compose reinicia `rapa`, `keycloak` e `caddy`. |
| `banco` (`rapa-banco`) | PostgreSQL 18 com os bancos `rapa` e `keycloak`. |
| `migracao` | Cria ou acerta os papéis `rapa_owner`, `rapa_app`, `rapa_dispatcher` e `keycloak` e aplica as migrações do RaPA. Roda e sai. Também é por ele que rodam os comandos de administração que precisam do dono das tabelas (passo 4). |
| `rapa` (`rapa`) | `python -m rapa.server`: interface, REST (`/v1`), MCP (`/mcp`) e despachante, com as execuções e as gravações num Chromium dentro do próprio contêiner. Roda como o usuário 10001, sem nenhuma capacidade, e não enxerga a senha do dono das tabelas. |
| `keycloak` (`rapa-keycloak`) | Login e tokens, em `https://DOMINIO/sso` (console em `/sso/admin`; com `RAPA_PORTA_HTTP`, `http://DOMINIO:PORTA/sso`). |
| `caddy` | HTTPS automático (Let's Encrypt) nas portas 80 e 443; com `RAPA_PORTA_HTTP`, `http://` só nessa porta. |

## A imagem

`preparar`, `migracao` e `rapa` usam `ghcr.io/sergiogaiotto/rapa-vps`: a imagem de controle (`deploy/docker/Dockerfile`) com os scripts, o Caddyfile, o realm e o tema da tela de login do Keycloak desta pasta ([Dockerfile](Dockerfile)), só para x86_64. O workflow [`.github/workflows/imagem-vps.yml`](../../.github/workflows/imagem-vps.yml) a constrói, confere (arquivos, scripts, o Chromium aberto como no serviço e a tela de login no Keycloak do compose) e publica:

- depois de cada CI verde de um push ao `main` (o commit que o CI testou);
- toda segunda-feira, com os pacotes do Debian e o Chromium do dia (as correções de segurança), se o CI do commit no `main` passou;
- à mão, em **Actions** → **imagem-vps** → **Run workflow**, se o CI do commit passou.

Cada publicação leva duas etiquetas: `main`, a que o compose baixa (só o commit mais novo do `main` a move), e uma fixa, `sha-<7 primeiros caracteres do commit>-<AAAAMMDD>` (por exemplo `sha-0a6ce47-20261203`), para travar ou voltar de versão. As etiquetas existentes estão na página do pacote, `https://github.com/sergiogaiotto/RaPA/pkgs/container/rapa-vps`.

Na primeira publicação, confira nessa página que o pacote é público. Se estiver privado: **Package settings** → **Change visibility** → **Public**. Uma imagem privada a VPS não consegue baixar.

A reconstrução semanal para sozinha em dois casos: o GitHub desliga a agenda de um repositório público depois de 60 dias sem commits (religue em **Actions** → **imagem-vps** → **Enable workflow**), e um commit no `main` com o CI vermelho ou sem CI suspende as reconstruções até o próximo verde. A data da imagem que a VPS tem:

```bash
docker image inspect --format '{{.Created}}' ghcr.io/sergiogaiotto/rapa-vps:main
```

## Requisitos

- VPS x86_64 com Docker. Na Hostinger, o sistema com Docker (o Gerenciador Docker aparece no painel da VPS).
- 4 GB de memória no mínimo (8 GB recomendados: Chromium, Keycloak e PostgreSQL juntos) e 20 GB de disco livres.
- Portas 80 e 443 livres na VPS (nenhum outro proxy ou site ocupando). Se outro proxy (Traefik, Nginx) já as ocupa, o RaPA sobe sem HTTPS numa porta livre (seção "Numa porta, sem HTTPS"). Uma instalação por VPS: os nomes dos contêineres e a rede interna (10.247.47.0/24) são fixos.
- Um nome DNS que aponte para o IP da VPS. Na Hostinger, o próprio hostname da VPS (`srvNNNNNN.hstgr.cloud`, na Visão geral) já serve e é o padrão. Para um subdomínio seu, crie o registro **A** (por exemplo `rapa.suaempresa.com.br`) e defina `RAPA_DOMINIO` (passo 1.6). Sem DNS, o Caddy não consegue o certificado e o login não funciona.

## Variáveis (todas opcionais)

| Variável | O que é |
| --- | --- |
| `RAPA_DOMINIO` | Outro nome DNS para o endereço público, sem `https://` e sem barra (padrão: o hostname da VPS). Com `RAPA_PORTA_HTTP`, também pode ser o IP da VPS. Pode ser definida depois da primeira subida. |
| `RAPA_PORTA_HTTP` | Uma porta (por exemplo `8082`) para o RaPA em `http://DOMINIO:PORTA`, sem HTTPS e sem usar as portas 80 e 443 (seção "Numa porta, sem HTTPS"). Vazia, o padrão: HTTPS nas portas 80 e 443. |
| `RAPA_VERSAO` | Etiqueta da imagem (padrão `main`; uma `sha-<commit>-<AAAAMMDD>` fixa uma versão; veja "Atualizar" antes de voltar para uma anterior). |
| `RAPA_CONCORRENCIA` | Execuções de robôs ao mesmo tempo (padrão 2). |
| `RAPA_SESSOES_POR_EMPRESA`, `RAPA_SESSOES_MAX` | Gravações abertas ao mesmo tempo por empresa (padrão 1) e no total (padrão 2). |
| `RAPA_DOCS_API` | `1` liga o Swagger em `/v1/docs` (padrão 0). |

As senhas internas (banco, papéis, dono das tabelas, segredo do cliente OIDC, chave dos webhooks e o `admin` do Keycloak) são sorteadas na primeira subida e ficam nos volumes `segredos_banco`, `segredos_dono`, `segredos_rapa` e `segredos_keycloak`. Não apague esses volumes sem apagar também o volume `banco`: as senhas do banco e do Keycloak nasceram deles.

O endereço público é decidido de novo a cada subida. Se você usa `RAPA_DOMINIO` ou `RAPA_PORTA_HTTP`, elas têm de estar em todas as subidas (no painel da Hostinger, ficam guardadas no `.env` do projeto): sem `RAPA_DOMINIO`, o endereço volta a ser o hostname; sem `RAPA_PORTA_HTTP`, volta ao HTTPS nas portas 80 e 443. Trocar `RAPA_DOMINIO` ou `RAPA_PORTA_HTTP` reinicia sozinho quem lê o endereço; trocar o hostname da VPS, não: depois de implantar de novo, rode `docker compose restart rapa keycloak caddy` na pasta do projeto (o log do `preparar` avisa).

## 1. Publicar pelo Gerenciador Docker da Hostinger

1. Confira que a imagem está publicada e pública (seção "A imagem").
2. Se uma tentativa anterior falhou, apague o projeto dela na lista do Gerenciador Docker.
3. Painel da VPS → **Gerenciador Docker** → **Compose** → **URL**. Cole o endereço do arquivo cru:

   ```
   https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/docker-compose.yml
   ```

   O link `https://github.com/.../blob/...` é uma página HTML, não o YAML. Outra forma: **Compose manual**, colando o conteúdo do `docker-compose.yml`.
4. **Nome do projeto**: de 3 a 64 caracteres, só letras minúsculas, números, `-` e `_`, começando por letra ou número (por exemplo `rapa_rpa`).
5. **Implantar**. A primeira subida baixa as imagens e leva alguns minutos.
6. Opcional, para um domínio seu (com o registro **A** já apontando para a VPS): abra o projeto → **Gerenciar** → **Variáveis de ambiente (.env)**, defina `RAPA_DOMINIO=rapa.suaempresa.com.br` e use **Salvar e implantar**. O `preparar` grava o endereço novo e o Compose reinicia `rapa`, `keycloak` e `caddy`; o realm não precisa de ajuste (os endereços do cliente são relativos ao domínio).

### Numa porta, sem HTTPS

Para uma VPS em que outro proxy (o Traefik ou o Nginx de outros projetos) já ocupa as portas 80 e 443, o RaPA atende em `http://` numa porta livre, sem certificado. Pede:

- o Docker Compose 2.24 ou mais novo (`docker compose version`; um mais antigo recusa o arquivo com `ports array items[0,1] must be unique`);
- o `docker-compose.yml` e a imagem desta versão em diante. Um projeto importado antes dela guarda o compose antigo, que não repassa `RAPA_PORTA_HTTP` (com a imagem desta versão, o log do `preparar` avisa; com uma anterior, ele só mostra `RaPA: https://...`): na Hostinger, cole o `docker-compose.yml` novo no editor do projeto (num projeto ainda sem dados, também dá para apagá-lo e importar de novo pela URL) e use **Atualizar** para baixar a imagem nova.

Em **Gerenciar** → **Variáveis de ambiente (.env)** do projeto (ou no `.env` da pasta, fora da Hostinger):

```
RAPA_DOMINIO=vps.suaempresa.com.br
RAPA_PORTA_HTTP=8082
```

Depois, **Salvar e implantar**. Num projeto novo, se o painel só deixar definir o `.env` depois da primeira implantação, ela falha no `caddy` (as portas 80 e 443 estão ocupadas) ou, se o hostname da VPS não for um nome DNS completo (`cat /etc/hostname` mostra só `vps`, por exemplo), já no `preparar`, com "ERRO: endereço público inválido"; nos dois casos, defina as variáveis e implante de novo.

O endereço passa a ser `http://vps.suaempresa.com.br:8082`, e o `caddy` publica só a porta 8082. Confira no log do `preparar` as linhas `RaPA: http://vps.suaempresa.com.br:8082` e `AVISO: sem HTTPS`; se ele mostrar `https://`, o compose ou a imagem são anteriores a esta versão. `RAPA_DOMINIO` é o nome que aponta para a VPS, ou o IP dela; sem ela, vale o hostname da VPS, se for um nome DNS completo. Ela leva só o nome: a porta vem de `RAPA_PORTA_HTTP`, que o Compose lê antes de tudo para publicar a porta. Se a VPS tem firewall (na Hostinger, **Segurança** → **Firewall** no painel da VPS), libere a porta.

O que muda sem HTTPS:

- Senhas, cookies de sessão, tokens e as telas das gravações passam abertos pela rede, de quem acessa até a VPS: qualquer ponto do caminho (Wi-Fi, provedor) pode lê-los e usar a sessão de outra pessoa. Com HTTPS, só com as portas 80 e 443 livres para o `caddy`.
- Os cookies de sessão do RaPA e do Keycloak saem sem `Secure`: num `http://`, o navegador não guardaria um cookie com ele. E cookies não separam portas: os outros sites no mesmo nome (ou IP), em qualquer porta, inclusive os do outro proxy nas portas 80 e 443, recebem a sessão do RaPA e podem gravar cookies para ele. Um nome só do RaPA (um registro **A** próprio, por exemplo `rapa.suaempresa.com.br`, que o outro proxy não atenda) evita isso.
- Um nome que já respondeu em HTTPS com HSTS (o próprio RaPA antes, ou um site do domínio com `includeSubDomains`) não abre em `http://` nos navegadores que o visitaram: eles trocam para `https://` na mesma porta, por até um ano. Use outro nome ou o IP da VPS.
- O Keycloak recebe o `caddy` como cliente, sem o IP de quem acessa: a regra dos realms "HTTPS para quem vem de fora" recusaria o login. Os eventos e as sessões do Keycloak mostram o IP do `caddy`.

Para voltar ao HTTPS, apague `RAPA_PORTA_HTTP` (com as portas 80 e 443 livres) e implante de novo; o `preparar` avisa a troca de endereço, e o Compose reinicia `rapa`, `keycloak` e `caddy`. As sessões e os tokens da fase sem HTTPS deixam de valer (o emissor muda), mas as senhas não: troque a do `admin` do Keycloak e peça a troca das senhas usadas nesse período.

### Fora da Hostinger

Em qualquer VPS com Docker, numa pasta vazia:

```bash
curl -fsSLO https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/docker-compose.yml
```

O nome do projeto (e, se quiser, o domínio) no `.env` da pasta, para todos os comandos seguintes usarem o mesmo:

```bash
printf 'COMPOSE_PROJECT_NAME=rapa\nRAPA_DOMINIO=rapa.suaempresa.com.br\n' > .env
```

```bash
docker compose up -d
```

## 2. Conferir

```bash
docker ps -a --format 'table {{.Names}}\t{{.Status}}'
```

`rapa` e `rapa-banco` devem ficar `healthy`, `rapa-keycloak` e o `caddy` `Up`; `preparar` e `migracao` saem com `Exited (0)`. O log do `preparar` diz o endereço público (troque `rapa_rpa` pelo nome do projeto):

```bash
docker logs rapa_rpa-preparar-1
```

A senha do `admin` do Keycloak (sorteada na primeira subida):

```bash
docker exec rapa-keycloak cat /segredos/admin
```

Abra `https://DOMINIO/saude` (ou o endereço do log do `preparar`): responde `{"estado":"ok",...}`. Os logs:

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
4. No realm **master**, que fica na internet como o resto: em **Realm settings** → **Security defenses** → **Brute force detection**, escolha **Lockout temporarily** e salve (o realm `rapa` já vem com a trava). Depois crie um administrador definitivo, com senha longa (Users → Create, Role mapping → `admin`), e apague o `admin` temporário, que o Keycloak 26 marca como provisório.

O login pede o usuário (ou e-mail) numa tela e a senha na seguinte: é o fluxo das Organizations do Keycloak 26. O realm não tem envio de e-mail configurado, então "esqueci a senha" fica desligado; a senha é trocada pelo console.

A tela de login do realm `rapa` tem as cores do RaPA: é o tema `rapa` ([`tema-keycloak`](tema-keycloak)), o do Keycloak 26 com a paleta da interface, só no modo claro. O `preparar` o copia da imagem para o volume `tema_keycloak`, que o Keycloak monta em `/opt/keycloak/themes/rapa`, e o realm o escolhe em **Realm settings** → **Themes** → **Login theme**. O console de administração e o realm `master` ficam com o tema padrão do Keycloak.

## 4. A empresa no RaPA

No **Console web** da VPS (ou por SSH), com o ID copiado no passo 3.2:

```bash
docker exec rapa sh /etc/rapa/ambiente.sh python -m rapa.control.admin empresa criar "Minha Empresa" --organizacao minha-empresa --admin ID_DO_USUARIO --nome-admin "Nome da pessoa" --area "Fiscal" --vagas 2 --por admin
```

O comando imprime o identificador da empresa. A ligação vale em até 60 segundos, sem reiniciar. Abra `https://DOMINIO`, clique em **Entrar com a conta corporativa** e entre com o usuário do passo 3: a pessoa entra como administradora da empresa e dá os papéis aos outros na tela **Empresa**. Quem entrar pela primeira vez depois aparece sem papel.

Outros comandos de administração (`empresa consumo`, `area`, `usuario`) usam o mesmo prefixo `docker exec rapa sh /etc/rapa/ambiente.sh`.

Os que mexem na empresa como dona das tabelas (`empresa congelar`, `descongelar`, `exportar` e `apagar`; veja [docs/OPERACAO.md](../../docs/OPERACAO.md)) rodam num contêiner avulso do serviço `migracao`, o único com a senha do dono, a partir da pasta do projeto (na Hostinger, `/docker/<projeto>`). Por exemplo:

```bash
cd /docker/rapa_rpa
```

```bash
docker compose run --rm --no-deps migracao python -m rapa.control.admin empresa congelar ID_DA_EMPRESA --motivo "pedido do cliente" --por admin
```

A exportação grava no volume `dados`; depois, copie o arquivo para fora e apague-o de lá:

```bash
docker compose run --rm --no-deps migracao python -m rapa.control.admin empresa exportar ID_DA_EMPRESA --saida /dados/empresa.tar.gz --por admin
```

```bash
docker cp rapa:/dados/empresa.tar.gz . && docker exec -u 10001 rapa rm /dados/empresa.tar.gz
```

## API REST e MCP

Os tokens da REST (`/v1`) e do MCP (`/mcp`) são os do Keycloak, com a audiência `rapa-api` e a claim `organization`. Para um agente ou outro sistema, crie no realm `rapa` um cliente próprio seguindo "Outros clientes da API" em [deploy/keycloak/README.md](../keycloak/README.md).

## Atualizar

Cada CI verde no `main` publica uma imagem nova com a etiqueta `main`, e toda segunda-feira sai uma com as correções de segurança do Debian e do Chromium. Atualize pelo menos uma vez por semana, sempre depois de um dump do banco (seção "Backup"): é o que permite voltar atrás. Na Hostinger, use **Atualizar** no projeto (baixa as imagens de novo e recria os contêineres). Pelo console, na pasta do projeto (na Hostinger, `/docker/<projeto>`):

```bash
docker compose pull
```

```bash
docker compose up -d
```

As imagens antigas ficam no disco; apague as que não são mais usadas:

```bash
docker image prune -f
```

A migração do banco roda sozinha antes de o RaPA subir. O painel guarda o compose importado: se o próprio `docker-compose.yml` mudar, cole o novo no editor do projeto e use **Salvar e implantar**.

### A tela de login numa instalação anterior ao tema

O Keycloak só importa o realm na primeira subida: num realm `rapa` criado antes do tema, a tela de login continua a padrão do Keycloak depois de atualizar. Escolha o tema uma vez, no console (`/sso/admin`, realm **rapa** → **Realm settings** → **Themes** → **Login theme**: `rapa` → **Save**) ou, enquanto o `admin` provisório existir, pelo console da VPS:

```bash
docker exec rapa-keycloak bash -c '/opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config --server http://localhost:8080/sso --realm master --user admin --password "$(cat /segredos/admin)" && /opt/keycloak/bin/kcadm.sh update realms/rapa --config /tmp/kcadm.config -s loginTheme=rapa && rm /tmp/kcadm.config'
```

Vale na hora, sem reiniciar. Se `rapa` não aparecer na lista de temas, o compose do projeto é anterior ao tema (não monta o volume `tema_keycloak`): cole o `docker-compose.yml` novo no editor do projeto e use **Salvar e implantar**.

Para voltar a uma versão anterior, defina `RAPA_VERSAO=sha-<commit>-<AAAAMMDD>` e implante de novo. Voltar a imagem não volta o banco: se a versão nova aplicou uma migração (`src/rapa/control/migrations/versions`), a `migracao` da anterior sai com `Can't locate revision` e o RaPA fica parado. Nesse caso, restaure o dump feito antes da atualização (seção "Restaurar") com a etiqueta anterior.

## Backup

O que importa está nos volumes: o banco (`banco`), os artefatos das execuções (`dados`) e as senhas internas (`segredos_banco`, `segredos_dono`, `segredos_rapa` e `segredos_keycloak`). As cópias levam senhas e dados de todas as empresas: saem legíveis só por quem rodou o comando e devem ir para fora da VPS. Rode os três na mesma pasta (troque `rapa_rpa` pelo nome do projeto; `docker volume ls` mostra os volumes). Um dump completo (RaPA e Keycloak):

```bash
(umask 077; docker exec rapa-banco pg_dumpall -U postgres | gzip > rapa-$(date +%F).sql.gz)
```

As senhas internas (com a imagem do PostgreSQL, que a VPS já tem):

```bash
docker run --rm --entrypoint sh -e DONO="$(id -u):$(id -g)" -v rapa_rpa_segredos_banco:/s/banco:ro -v rapa_rpa_segredos_dono:/s/dono:ro -v rapa_rpa_segredos_rapa:/s/rapa:ro -v rapa_rpa_segredos_keycloak:/s/keycloak:ro -v "$PWD":/b postgres:18-alpine -c 'umask 077; f=/b/rapa-segredos-$(date +%F).tgz; tar czf "$f" -C /s . && chown "$DONO" "$f"'
```

Os artefatos:

```bash
docker run --rm --entrypoint sh -e DONO="$(id -u):$(id -g)" -v rapa_rpa_dados:/s:ro -v "$PWD":/b postgres:18-alpine -c 'umask 077; f=/b/rapa-dados-$(date +%F).tgz; tar czf "$f" -C /s . && chown "$DONO" "$f"'
```

### Restaurar

Numa VPS nova, implante primeiro como no passo 1, com o mesmo nome de projeto e o mesmo `RAPA_DOMINIO` (na Hostinger, é isso que cria a pasta `/docker/<projeto>`). Ponha as três cópias na pasta do projeto e rode tudo dali (troque `AAAA-MM-DD` pela data delas e `rapa_rpa` pelo nome do projeto). Apague o que a subida criou (todos os volumes do projeto: numa VPS em uso, isso apaga os dados atuais):

```bash
docker compose down -v
```

Os volumes vazios, sem subir nada:

```bash
docker compose up --no-start
```

As senhas, antes de qualquer subida (senão o `preparar` sorteia outras):

```bash
docker run --rm --entrypoint sh -v rapa_rpa_segredos_banco:/s/banco -v rapa_rpa_segredos_dono:/s/dono -v rapa_rpa_segredos_rapa:/s/rapa -v rapa_rpa_segredos_keycloak:/s/keycloak -v "$PWD":/b:ro postgres:18-alpine -c 'tar xzf /b/rapa-segredos-AAAA-MM-DD.tgz -C /s'
```

Os artefatos:

```bash
docker run --rm --entrypoint sh -v rapa_rpa_dados:/s -v "$PWD":/b:ro postgres:18-alpine -c 'tar xzf /b/rapa-dados-AAAA-MM-DD.tgz -C /s'
```

Só o banco (o `preparar` roda junto e mantém as senhas restauradas), esperando ele ficar pronto:

```bash
docker compose up -d --wait banco
```

O dump. O erro `role "postgres" already exists` é esperado:

```bash
gunzip -c rapa-AAAA-MM-DD.sql.gz | docker exec -i rapa-banco psql -q -o /dev/null -U postgres -d postgres
```

O resto:

```bash
docker compose up -d
```

## O que muda em relação ao Kubernetes

O compose é a forma de rodar o RaPA numa máquina só. O deploy de produção do projeto continua sendo o chart de `deploy/helm` no EKS do AWS Outposts, e esta forma abre mão de três coisas:

- **Isolamento das execuções**: cada robô roda num Chromium dentro do contêiner `rapa`, com o mesmo usuário do serviço e sem o sandbox do próprio Chromium (`--no-sandbox`, porque o perfil seccomp padrão do Docker recusa os namespaces dele), não num pod de uso único no gVisor. Uma falha do Chromium explorada por uma página visitada numa gravação ou execução alcança as credenciais do banco e os artefatos de todas as empresas. Use esta forma para uma empresa só ou para usuários de confiança, e mantenha a imagem atualizada. A guarda de saída do RaPA continua recusando a própria máquina, o metadata da nuvem e as redes internas.
- **Cofre**: sem OpenBao (`RAPA_COFRE=nenhum`). Robôs que digitam credenciais do cofre (login em portal, certificado A1) falham sem digitar nada; robôs que só recebem entradas funcionam.
- **Armazenamento**: os artefatos (telas, vídeos de falha, downloads) ficam no volume `dados`, sem S3 nem cifra por execução.

O hub de LLM também fica desligado: a revisão da gravação e o conserto mostram só as sugestões das regras.

## Problemas comuns

- **"Docker project not found" ou "Implantação falhou"** ao implantar pelo painel. O log do painel diz em que passo parou (troque `rapa_rpa` pelo nome do projeto):

  ```bash
  cat /docker/rapa_rpa/.build.log
  ```

  Se ele disser que o `preparar` ou a `migracao` não terminou com sucesso, o motivo está no log do contêiner: `docker logs rapa_rpa-preparar-1` ou `docker logs rapa_rpa-migracao-1`. As outras causas conhecidas: o link `github.com/.../blob/...` em vez do arquivo cru; a imagem `rapa-vps` ainda não publicada ou privada (`denied`, `unauthorized` ou `manifest unknown` no log); um compose com mais de 8192 caracteres, variáveis obrigatórias, `name:` no topo ou `build:` (o deste repositório não tem nada disso); um projeto anterior com o mesmo nome em estado quebrado (apague e recrie).
- **"Too small: expected string to have >=3 characters"** no nome do projeto: o nome precisa de pelo menos 3 caracteres.
- **`preparar` sai com "ERRO: endereço público inválido"**: o hostname da VPS não é um nome DNS completo (`cat /etc/hostname`; um nome curto como `vps` não serve), ou o `RAPA_DOMINIO` não é um (um IP só serve com `RAPA_PORTA_HTTP`). Defina um `RAPA_DOMINIO` válido e implante de novo. O painel só diz `service "preparar" didn't complete successfully: exit 1`; o motivo está em `docker logs <projeto>-preparar-1`.
- **O log do `preparar` diz "(..., de hostname da VPS)" mesmo com as variáveis definidas no painel**: o `.env` do projeto ficou vazio. O Gerenciador Docker roda o compose com `--env-file /docker/<projeto>/.env` (`docker inspect <projeto>-preparar-1 | grep environment_file` mostra o arquivo); confira-o com `cat -A /docker/<projeto>/.env`. Se vier vazio, grave as variáveis nele e suba pelo terminal com o mesmo projeto (aproveita os contêineres e os volumes que o painel criou):

  ```bash
  printf 'RAPA_DOMINIO=vps.suaempresa.com.br\nRAPA_PORTA_HTTP=8082\n' > /docker/rapa_rpa/.env
  ```

  ```bash
  mkdir -p /opt/rapa && curl -fsSL -o /opt/rapa/docker-compose.yml https://raw.githubusercontent.com/sergiogaiotto/RaPA/main/docker-compose.yml
  ```

  ```bash
  docker compose -p rapa_rpa -f /opt/rapa/docker-compose.yml --env-file /docker/rapa_rpa/.env up -d
  ```

  Para atualizar, o mesmo `curl` e o mesmo `docker compose` com `pull` antes do `up -d`. Se **Gerenciar** → **Variáveis de ambiente (.env)** continuar vazio no painel, não use **Salvar e implantar** nesse projeto: ele pode gravar o `.env` vazio de novo.
- **`preparar` sai com "ERRO: RAPA_DOMINIO (...) pede outro esquema ou outra porta que RAPA_PORTA_HTTP"**: com `RAPA_PORTA_HTTP`, o `RAPA_DOMINIO` tem `https://` ou outra porta. Deixe em `RAPA_DOMINIO` só o nome.
- **O log do `preparar` diz "AVISO: o esquema e a porta de RAPA_DOMINIO (...) ficam de fora"**: sem `RAPA_PORTA_HTTP`, o endereço é sempre `https://nome` nas portas 80 e 443. Para `http://` numa porta, defina `RAPA_PORTA_HTTP` (seção "Numa porta, sem HTTPS").
- **O log do `preparar` diz "AVISO: o docker-compose.yml deste projeto é anterior ao RAPA_PORTA_HTTP"**: o projeto guarda um compose antigo. Sem `RAPA_PORTA_HTTP`, nada muda; para usá-la, troque o compose (seção "Numa porta, sem HTTPS").
- **`ports array items[0,1] must be unique`** ao implantar com `RAPA_PORTA_HTTP`: o Docker Compose é anterior ao 2.24. Atualize o Docker.
- **`preparar` sai com "ERRO: RAPA_PORTA_HTTP inválida"**: um número de 1 a 65535, sem zero à esquerda, fora o 443. Com letras, o próprio Compose recusa a porta antes de subir.
- **"address already in use" ou "port is already allocated" no `caddy`**: outro processo ocupa a porta 80, a 443 ou a do `RAPA_PORTA_HTTP`. `ss -ltnp` mostra quem; libere as portas ou use outra em `RAPA_PORTA_HTTP`. Se o erro é nas portas 80 e 443 mesmo com `RAPA_PORTA_HTTP` no `.env`, o compose do projeto é anterior a ela: troque-o (seção "Numa porta, sem HTTPS").
- **Com `RAPA_PORTA_HTTP`, a porta não responde e o log do `preparar` mostra `RaPA: https://...`**: o compose ou a imagem do projeto é anterior a esta versão. Se o log também diz "AVISO: o docker-compose.yml deste projeto é anterior ao RAPA_PORTA_HTTP", troque o compose (seção "Numa porta, sem HTTPS"); **Atualizar** sozinho não troca. Senão, a imagem é a antiga (o `preparar` vem dela): use **Atualizar** (seção "Atualizar").
- **Com `RAPA_PORTA_HTTP`, o navegador abre `https://` na porta e dá erro de SSL**: HSTS de quando o nome respondia em HTTPS (seção "Numa porta, sem HTTPS"). Use outro nome ou o IP.
- **O site todo fora do ar depois de uma implantação que falhou**: quando o `preparar` ou a `migracao` falha, `rapa`, `keycloak` e `caddy` ficam parados, também depois de reiniciar a VPS, até a próxima implantação que der certo. O log de quem falhou diz o motivo; corrija (o `RAPA_DOMINIO`, ou o `RAPA_VERSAO` de volta à etiqueta de antes) e implante de novo.
- **`migracao` sai com `Can't locate revision`**: a imagem é mais antiga que o banco (voltou o `RAPA_VERSAO` depois de uma migração). Volte à etiqueta de antes ou restaure o dump de antes da atualização (seção "Restaurar").
- **O log do `preparar` diz "AVISO: o endereço público mudou"**: o hostname da VPS mudou e não há `RAPA_DOMINIO`. Rode `docker compose restart rapa keycloak caddy` na pasta do projeto.
- **O site não abre ou o certificado falha**: o DNS ainda não aponta para a VPS, ou outra coisa ocupa as portas 80 e 443 (com outro proxy nelas, veja "Numa porta, sem HTTPS"). `docker logs <contêiner do caddy>` mostra o motivo.
- **"Sua conta não tem acesso ao RaPA"** depois do login: a pessoa não é membro da organização (passo 3.3), ou a empresa não foi criada no RaPA com `--organizacao` igual ao alias (passo 4), ou foi criada há menos de 60 segundos. Pela REST, o mesmo caso responde "o token não informa a empresa do usuário" quando falta a organização.
- **"O provedor de identidade não confirmou o login"**: o RaPA não alcançou o Keycloak pelo endereço público (certificado ainda não emitido, ou o Keycloak ainda subindo). Veja `docker logs rapa-keycloak` e o log do Caddy.
- **`migracao` sai com erro de senha do `postgres`**: os volumes de segredos foram apagados e o `banco` não. Restaure o backup dos segredos ou apague todos esses volumes (perde os dados).
- **Valores com `$` ou `#` no `.env`**: o Compose interpreta os dois; ponha o valor entre aspas simples.
