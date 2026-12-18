# Agente de feed do Instagram (fatias 1, 2 e 3, e o estúdio na VPS)

Desenho: `central-claude/docs/agente-feed-especificacao.md` (seções 9, 10, 11 e 16.1).
Contrato com o estúdio do PC: `central-claude/docs/agente-feed-contrato-api.md`.

## Como funciona
- O estúdio (na VPS desde 15/12/2026, seção "Estúdio na VPS"; antes no PC do Rafael) desenha o post e envia por `POST /api/agente-feed/posts` (multipart: `meta` em JSON +
  `prancha.png` e, por lâmina, `NN.png` para a prévia e `NN.jpg` para o Instagram). Sem o `.jpg` de uma lâmina o envio
  é recusado. As imagens vão para o bucket `feed` do Supabase; o post entra em `feed_posts`.
- O robô (`app/feed/worker.py`, dentro do serviço `blog`) manda no WhatsApp a prancha, a capa e a legenda com
  **Publicar / Agendar / Descartar**, pela central (prefixo `feed:`, rótulo "🖼️ Feed").
- **Ajuste** por texto ou áudio: a central chama `feed_ajustar`, o robô grava um trabalho `ajuste` em `feed_trabalhos`.
- **Post novo** pela conversa ("faz um post sobre...", "faz um desse" + link): a central chama `feed_criar`, que grava
  um trabalho `criar` sem post, com o pedido inteiro.
- O estúdio lê a fila em `GET /api/agente-feed/trabalhos` (do mais antigo ao mais novo) e avisa o andamento em
  `POST /api/agente-feed/trabalhos/{id}/estado`: `em_andamento` (o Rafael recebe "o estúdio começou...") ou `erro` com
  `mensagem` (ele recebe o motivo, e o post em ajuste volta para a revisão). A API não fala no WhatsApp: ela põe o aviso
  na fila Redis `feed:eventos` e o robô entrega.
- O reenvio do post vira versão nova e fecha os trabalhos `pendente` e `em_andamento` daquele post, mais o trabalho
  `criar` citado em `meta.trabalho`.
- "Como está o feed?" (`feed_em_andamento`) lista os posts abertos e a fila do estúdio, com há quanto tempo cada pedido espera.

## Publicação (fatia 3)
Só com `FEED_PUBLICAR=true`. Desligado, Publicar e Agendar só registram a decisão e nada vai ao Instagram.

- **Clique em Publicar.** Antes de tudo passam os portões: recusa e explica se o laudo tem lâmina reprovada, se
  `verificar > 0`, se a legenda está vazia ou tem `[VERIFICAR]`, ou se falta o JPEG de alguma lâmina. Passou: o post
  vira `publicando`, vai para a Meta e vira `publicado` com o link (`permalink`) e a hora (`publicado_em`). O Rafael
  recebe o link.
- **Como vai para a Meta** (`app/feed/instagram.py`, Content Publishing API v25.0): cada JPEG sobe como foto **não
  publicada** da Página do Facebook (o bucket do Supabase não é público; nada aparece no Facebook), a URL do CDN da
  Meta vira o contêiner do Instagram, o robô espera ficar pronto, publica, busca o link e **apaga as fotos
  temporárias, também quando falha**. 1 lâmina = imagem única; 2 a 10 = carrossel.
- **Falha certa** (a Meta recusou, imagem ilegível, demorou demais): o post volta para `revisao`, o motivo fica em
  `erro` e o Rafael é avisado. Um novo clique tenta de novo.
- **Falha sem saber se saiu** (o pedido de publicação caiu sem resposta, ou o robô reiniciou no meio): o post vira
  `erro` e o Rafael é avisado para **conferir o perfil**. Nada é republicado sozinho.
- **Trava contra publicar duas vezes:** um post `publicando` ou `publicado` nunca é publicado de novo, nem com dois
  cliques seguidos. O pedido de publicação (`media_publish`) nunca é repetido.
- **Agendar.** Data no passado é recusada na hora. Com a publicação ligada, os portões também valem na hora de
  agendar. A cada volta do robô, o agendado com a hora vencida é publicado pelo mesmo caminho do clique. Se falhar na
  hora, volta para `revisao` com aviso e não tenta de novo sozinho.

## Variáveis do `.env` do backend
| Variável | O que é |
|---|---|
| `FEED_ATIVO=true` | liga o agente na central e o robô no serviço `blog` |
| `AGENTE_FEED_TOKEN` | token do estúdio; sem ele as rotas respondem 503 |
| `FEED_PUBLICAR=true` | liga a publicação de verdade (serviços `blog` e `central`); ausente = só registra |
| `META_IG_TOKEN`, `META_IG_USER_ID` | os mesmos do blog; precisam de permissão de publicar conteúdo e de Página |
| `META_PAGINA_ID` | Página do Facebook ligada ao @cafecanastra (a mesma do `.env` da central-claude); sem ela o robô procura por `/me/accounts` |
| opcional | `FEED_CHANNEL_ID` (senão usa o canal da central ou do blog) |

## Ordem para ligar (cada passo de produção com o ok do Rafael)
Fatia 1 (já feita):
1. Aplicar `supabase/migrations/20261215_feed_agente.sql` pelo psql do `supabase_db` e recarregar o PostgREST (SIGUSR1).
2. Push para `master` com `FEED_ATIVO` ausente: o código sobe parado; blog e central seguem como estão.
3. Pôr `AGENTE_FEED_TOKEN` e `FEED_ATIVO=true` no `.env` e `docker service update --force canastra_api canastra_central canastra_blog`.
4. No PC, `FEED_API_URL` e `FEED_API_TOKEN` no `.env` da central-claude.

Fatias 2 e 3:
1. Aplicar `supabase/migrations/20261216_feed_agente_fatia2.sql` e recarregar o PostgREST (SIGUSR1). **Antes do código**:
   sem ela, o pedido de post novo (`feed_criar`) falha ao gravar.
2. Atualizar o estúdio no PC para mandar o `NN.jpg` de cada lâmina. **Antes do código**: o backend novo recusa envio sem JPEG.
3. Subir o código com `FEED_PUBLICAR` ausente e rodar o roteiro da fatia 2 abaixo.
4. Conferir que `META_IG_TOKEN`, `META_IG_USER_ID` e `META_PAGINA_ID` estão no `.env` dos serviços, pôr
   `FEED_PUBLICAR=true` e `docker service update --force canastra_central canastra_blog`. No log do blog aparece
   "[FEED] publicação no Instagram LIGADA".
5. Roteiro da fatia 3 abaixo. A primeira publicação real é o teste do caminho da Meta: até ela, o cliente só foi
   exercitado contra uma Meta falsa nos testes.

## Roteiro de aceitação das fatias 2 e 3 (pelo celular do Rafael)
Fatia 2, com `FEED_PUBLICAR` desligado:
1. Mandar "faz um post de feed sobre a florada": a central responde em uma linha que o estúdio vai desenhar; em
   "como está o feed?" o pedido aparece na fila do estúdio com o tempo de espera.
2. Quando o estúdio pega o pedido, chega "o estúdio começou a desenhar...". Depois chega a prévia (prancha, capa,
   legenda, três botões) e o pedido some da fila.
3. Mandar um link de carrossel com "faz um desse": vira pedido de post novo com o link, não ajuste.
4. Por áudio, "lâmina 2 com o número menor" num post em revisão: confirma em uma linha, chega "o estúdio começou a
   ajustar..." e depois a prévia nova (versão 2).
5. Com o estúdio parado de propósito (Chrome desconectado), pedir um ajuste: chega o aviso de erro com o motivo e o
   post continua com a prévia anterior valendo.

Fatia 3, com `FEED_PUBLICAR=true`:
6. Num post com `[VERIFICAR]` na legenda, clicar Publicar: recusa e diz o motivo. Nada sai no Instagram.
7. Num post limpo, clicar Publicar: chega "Publicado no Instagram" com o link, o post está no perfil com as lâminas
   na ordem e a legenda certa, e nada apareceu na Página do Facebook.
8. Clicar de novo no mesmo botão Publicar: responde que já foi publicado, com o link. Não sai segundo post.
9. Em outro post, clicar Agendar e responder uma hora de hoje que já passou: recusa e pede a data de novo. Responder
   uma hora daqui a 10 minutos: confirma o agendamento; na hora marcada o post sai sozinho, com o PC desligado, e o link chega.
10. "Como está o feed?": o publicado não aparece mais; o agendado aparece com a data.

## Estúdio na VPS (serviço `estudio`)
Decisão do Rafael (15/12/2026): o estúdio que desenha os posts roda 24 h na VPS, num contêiner próprio, e não mais no
PC. Código em `backend/app/feed/estudio/`, imagem em `backend/Dockerfile.estudio`, serviço `estudio` no
`backend/docker-compose.yml`. É o porte para Python do estúdio de `central-claude/src/agentes/feed/`.

### Como funciona
- O laço (`servico.py`) lê `feed_trabalhos` direto pelo repositório do feed, sem HTTP, e pega **um trabalho por vez,
  do mais antigo**. Marca `em_andamento` (o Rafael recebe "o estúdio começou...") e abre uma sessão no motor escolhido
  em `FEED_ESTUDIO_MOTOR`.
- **Motor Gemini (padrão desde 16/12/2026, decisão do Rafael: o estúdio não usa a assinatura do Claude).**
  `motor_gemini.py` é um laço de agente com function calling dentro do próprio processo do estúdio, com a
  `GEMINI_API_KEY` que o backend já usa. O modelo (padrão `gemini-3.8-flash`) só tem nove ferramentas: `ler_arquivo`,
  `listar`, `buscar` (só dentro de `/workspace`), `gravar_arquivo` e `editar_arquivo` (só em `instagram/feed/posts/`),
  `estudio` (roda `python instagram/feed/estudio.py` sem shell, e só para renderizar, enviar ou localizar um post),
  `ver_imagem` (o PNG renderizado volta para o modelo como imagem, para ele criticar e corrigir), `pesquisar_web` e
  `ler_pagina` (pela busca e pelo leitor de página do próprio Gemini: o contêiner não abre endereço nenhum, então uma
  página não aponta o estúdio para a rede interna). O comando roda com o mesmo ambiente fechado do motor Claude e o
  token do backend vira `***` em tudo o que volta ao modelo. Quando o `enviar` responde `enviado:`, a sessão acaba ali.
  Tetos: chamadas de ferramenta, tempo e **gasto por trabalho** (`FEED_ESTUDIO_TETO_USD`, padrão US$ 1,50).
- **Motor Claude (opção, `FEED_ESTUDIO_MOTOR=claude`).** A sessão (`sessao.py`) é um `claude -p --output-format stream-json --verbose` com `cwd=/workspace` e o pedido
  (`pedido.py`) pelo stdin. Ela lê `/workspace/instagram/feed/ESTUDIO.md`, escreve o HTML das lâminas em
  `instagram/feed/posts/<id>/` e termina com `python instagram/feed/estudio.py enviar <pasta> --trabalho <id>`, que
  renderiza no Chromium do contêiner e manda a prévia para `POST /api/agente-feed/posts` (a API, pela rede interna).
  É esse envio que fecha o trabalho como `feito`; o laço só confere se ele aconteceu.
- **Permissões da sessão:** `--permission-mode dontAsk --permission-prompts none` (nada pergunta; o que não está
  liberado é negado). Liberado: `Read`, `Glob`, `Grep`, `TodoWrite`, `WebSearch`, `WebFetch`, `Edit` e `Write` só em
  `instagram/feed/posts/**`, e `Bash` só para `python instagram/feed/estudio.py`. Sem
  `--dangerously-skip-permissions`, sem navegador (`--no-chrome`) e sem MCP (`--strict-mcp-config`).
- **Ambiente da sessão:** só `FEED_API_URL`, `FEED_API_TOKEN`, `CHROME_BIN`, `HOME`, `PATH`, `CLAUDE_CONFIG_DIR` e
  locale. O contêiner sobe com o `.env` inteiro do backend, mas nenhum segredo dele (Supabase, Meta, Gemini, Redis)
  chega ao processo do Claude.
- **Tetos:** 20 minutos e 400 chamadas de ferramenta por trabalho. Estourou, a árvore de processos da sessão é morta.
- **Quando dá errado:** sessão que falha, estoura um teto ou termina sem enviar vira trabalho `erro`, e o Rafael recebe
  o motivo (a linha `ERRO:` que a sessão escreveu, quando há). Um post em ajuste volta para `revisao` com a prévia
  anterior valendo. Uma falha não trava a fila. Trabalho `em_andamento` de um estúdio que caiu no meio (órfão) vira
  `erro` quando ele volta. Todo deploy do backend reinicia o contêiner: o trabalho que estiver no meio vira `erro`
  com "o estúdio foi desligado no meio deste pedido" e precisa ser pedido de novo.
- **Chave do Gemini ausente ou recusada, ou cota esgotada (motor Gemini):** o estúdio **pausa a fila** do mesmo jeito
  que no login do Claude abaixo: o trabalho volta para `pendente`, o Rafael recebe uma vez "o estúdio está sem a chave
  do Gemini" ou "atingiu o limite de uso do Gemini", e o laço tenta de novo a cada 5 minutos. Erro passageiro (cota por
  minuto, 5xx) é tentado de novo três vezes antes disso.
- **Custo por trabalho:** cada sessão soma o que gastou em `feed_trabalhos.dados.custo` (`motor`, `modelo`, `usd`,
  `tokens_entrada`, `tokens_saida`, `buscas`, `voltas`, `segundos`, `sessoes`) e no log (`sessao-fim ... custo_usd=`).
  O pedido de post novo passa a apontar para o post que nasceu dele, então o custo de um post é a soma dos trabalhos
  com aquele `post`. No Gemini o valor é calculado pela tabela de `app/blog/custos.py`, sem o desconto de cache (é um
  teto); no Claude é o que o CLI informa.
- **Login do Claude vencido ou ausente (motor Claude):** o estúdio **pausa a fila** em vez de queimar um trabalho por tentativa. O
  trabalho volta para `pendente`, o Rafael recebe **uma vez** "o estúdio está sem login do Claude na VPS" e o laço
  tenta de novo, calado, a cada 5 minutos. Quando uma sessão funciona, ele avisa "o estúdio voltou a funcionar" e a
  fila anda. A pausa fica na chave Redis `feed:estudio:pausa` (um reinício não repete o aviso). O mesmo vale se o
  `claude` não abrir no contêiner, se faltar o manual em `/workspace` ou se a cota de uso do Claude acabar, cada um
  com o seu aviso.
- O token do backend nunca vai para o log nem para mensagem.

### Variáveis (no `.env` do backend)
| Variável | O que é |
|---|---|
| `FEED_ESTUDIO_ATIVO=true` | liga o estúdio. Sem ela o contêiner fica parado (não reinicia em laço) |
| `AGENTE_FEED_TOKEN` | o mesmo das rotas; o estúdio repassa à sessão como `FEED_API_TOKEN` |
| `FEED_API_URL` | **não vai no `.env`**: o compose define `http://canastra_api:8000` (rede interna do stack) |
| `FEED_ESTUDIO_MOTOR` | `gemini` (padrão) ou `claude`. Outro valor: o estúdio não sobe e diz por quê no log |
| `GEMINI_API_KEY` | a mesma do backend; é a única credencial do motor Gemini |
| `ANTHROPIC_API_KEY` | opcional, só para o motor Claude: com ela o CLI cobra por uso e dispensa o login da assinatura. Só chega à sessão quando o motor é `claude` |
| `FEED_ESTUDIO_MODELO` | opcional, o modelo da sessão (Gemini: padrão `gemini-3.8-flash`; Claude: o `--model`) |
| `FEED_ESTUDIO_TETO_USD` | opcional, teto de gasto por trabalho no motor Gemini, em dólar (padrão 1.5) |
| `FEED_ESTUDIO_TETO_MIN` | opcional, teto de tempo por trabalho (padrão 20) |
| `FEED_ESTUDIO_TETO_VOLTAS` | opcional, teto de chamadas de ferramenta por trabalho (padrão 400) |
| `FEED_ESTUDIO_INTERVALO_S` | opcional, espera entre consultas à fila vazia (padrão 30) |

### O que precisa existir na VPS, em `/srv/estudio-feed/`
- `workspace/` (montada em `/workspace`): cópia parcial do Canastra-Content-Creator, com
  `instagram/feed/ESTUDIO.md`, `instagram/feed/estudio.py`, `instagram/feed/posts/`,
  `instagram/carrossel/padroes-de-design/`, `saida-teste/catalogo-estudio/` e `produtos/FICHA-MESTRE.md`.
  Os posts que o estúdio cria ficam só aqui, em `workspace/instagram/feed/posts/`.
- `claude/` (montada em `/root/.claude`): o login do Claude Code (`.credentials.json`).

O deploy cria as duas pastas vazias se não existirem. Sem o `ESTUDIO.md` ou o `estudio.py` na pasta do conteúdo, o
estúdio pausa a fila e avisa (não queima trabalho); mesmo assim, copie o conteúdo **antes** de ligar.

### Login do Claude dentro do contêiner (só para o motor Claude sem `ANTHROPIC_API_KEY`; quem faz é o Rafael)
Na VPS:
```
docker exec -it $(docker ps -q -f name=canastra_estudio) claude auth login
```
O comando mostra um link: abra no navegador, entre na conta do Claude, autorize e cole o código de volta no
terminal. Para conferir: `docker exec $(docker ps -q -f name=canastra_estudio) claude auth status`. O login fica em
`/srv/estudio-feed/claude/` e sobrevive aos deploys. Quando vencer, o estúdio avisa no WhatsApp e basta repetir o
comando; a fila retoma sozinha em até 5 minutos.

### Ver o log
```
docker service logs -f --since 1h canastra_estudio
```
Uma linha por evento, com o prefixo `[ESTUDIO]`: `subiu`, `trabalho-inicio`, `sessao-fim` (segundos, chamadas, custo),
`trabalho-feito`, `trabalho-erro`, `orfao-erro`, `pausado`, `retomado`, `backend-erro`, `parando`, `parado`.

### O que o estúdio na VPS NÃO faz
- **Não tem Chrome logado.** Não gera imagem no ChatGPT e não abre post que exige login (um carrossel do Instagram
  mandado como referência, por exemplo). Nesses casos a sessão para e o Rafael recebe a linha `ERRO:` com o motivo.
- Pesquisa e referência só pela busca e pelo leitor de página do motor. Só usa as imagens que já estão em `/workspace`.
- Não publica nada: só envia a prévia. Publicar continua sendo o clique do Rafael.
- Não atualiza o `/workspace` sozinho: foto nova, mudança no `ESTUDIO.md` ou no `estudio.py` precisa ser copiada para a VPS.
- **A lâmina é desenho, não programa** (`estudio.py`, 16/12/2026): `{{ ... }}` só chama peça do design system (sem
  `eval`), `arq()` não sai do repositório, e lâmina com `<script>`, `<iframe>`, evento `on...=`, endereço de fora ou
  `file:` escrito à mão sai em branco e reprovada. Antes disso uma lâmina podia rodar código no contêiner.

### Deploy
`.github/workflows/deploy.yml` constrói `canastra-estudio:latest` e atualiza `canastra_estudio` **depois** de a API, o
worker, a central e o blog já estarem atualizados, com teto de 6 minutos no build. Build que falha ou demora só deixa
o estúdio na imagem anterior; o resto do deploy não depende dele. Na primeira vez, antes de a imagem existir, o
serviço sobe com a imagem da API como reserva (sem o `claude`: se estiver ligado, ele pausa e avisa).

### Ordem para ligar (cada passo de produção com o ok do Rafael)
1. Copiar o conteúdo para `/srv/estudio-feed/workspace/` (lista acima).
2. Construir a imagem à mão na primeira vez, na VPS, para ver o build passar sem pressa:
   `cd /srv/Maquinadevendascanastra && docker build -f backend/Dockerfile.estudio -t canastra-estudio:latest ./backend`.
   Conferir: `docker run --rm canastra-estudio:latest sh -c 'claude --version && $CHROME_BIN --no-sandbox --version && python -c "import PIL"'`.
3. Push para `master` com `FEED_ESTUDIO_ATIVO` ausente: o serviço `canastra_estudio` sobe parado.
4. Rafael faz o login (comando acima).
5. Desligar o estúdio do PC (`FEED_ESTUDIO_ATIVO` fora do `.env` da central-claude). **Dois estúdios ao mesmo tempo
   brigam pela fila**: cada um trata o trabalho do outro como órfão.
6. Pôr `FEED_ESTUDIO_ATIVO=true` no `.env` do backend e `docker service update --force canastra_estudio`. No log
   aparece `[ESTUDIO] subiu`.
7. Pedir um post pelo WhatsApp e acompanhar: "o estúdio começou...", depois a prévia.

## Referência do "faz um desse" e gasto por trabalho (16/12/2026)

O Instagram pede login para mostrar um post e a VPS não tem navegador logado. A referência chega ao estúdio como
**imagens**, guardadas no trabalho (`Trabalho.referencia`, `app/feed/referencia.py`):

- **Leitor do PC** (`Canastra-Content-Creator/instagram/feed/leitor-referencia.mjs`, sem IA): pergunta
  `GET /api/agente-feed/referencias` a cada 20 s (isso também marca o PC como ligado por 90 s), abre o link num
  Chrome em perfil próprio (login feito pelo Rafael, conta pessoal), passa pelas lâminas e envia imagens e legenda
  por `POST /api/agente-feed/trabalhos/{id}/referencia`. Se não conseguir, envia `{"erro": "..."}`.
- **Prints pelo WhatsApp**: toda imagem do dono vai para a lista Redis `feed:prints` (o roteador da central entrega
  ao feed; a legenda da imagem segue para a central como texto). O robô baixa os prints, guarda em
  `referencias/<trabalho>/NN.jpg` no bucket `feed` e fecha o lote depois de 40 s sem print novo.
- PC desligado no pedido: a ValerIA pede os prints na hora. PC ligado que não devolve em 3 min, ou que devolve
  erro: o robô pede os prints. 2 h sem prints: o trabalho vira `erro` avisado.
- O estúdio só pega o trabalho com a referência `pronta`; baixa as imagens para
  `/workspace/instagram/feed/referencias/<trabalho>/`, cita os arquivos no pedido da sessão e apaga a pasta no fim.

**Gasto:** quando um trabalho acaba (com prévia ou com erro), o estúdio põe na fila um aviso com dólar, tokens de
entrada, em cache e de saída, chamadas, modelo e tempo (`msg_custo`). O robô entrega depois da prévia da mesma volta.

Nada disso tem variável nova no `.env`. O que precisa existir no PC: Node 22+, Chrome, `FEED_API_URL` e
`FEED_API_TOKEN` no `.env` da central-claude, e o login feito uma vez (`leitor-referencia.ps1 login`).

## Estúdio v2: imagem em toda lâmina e motor Opus (18/12/2026)

O Rafael reprovou a primeira versão ("simples demais, só textos e blocos, editorial seco"). O que mudou:

- **Manual novo** (`Canastra-Content-Creator/instagram/feed/ESTUDIO.md`, v2): a régua é o carrossel "Tem casca no
  seu café?" (foto realista em tela cheia, texto por cima, marca-texto laranja), toda lâmina tem imagem, copy de
  rede social, cinco ganchos candidatos, plano de imagens antes de gerar.
- **Imagem gerada pelo backend**: a sessão roda `python instagram/feed/estudio.py imagem <post> <nome> --ref ...`,
  que chama `POST /api/agente-feed/imagens`. O backend fala com o Gemini (`gemini-3-pro-image`; `--rapida` usa o
  `gemini-3.1-flash-image`), em 2K, com as fotos da base e o pacote do catálogo como referência. A chave nunca
  entra na sessão. Teto por trabalho: `FEED_IMAGENS_TETO` (30). Cada imagem soma em `custo.imagens` e
  `custo.usd_imagens` (cerca de US$ 0,13 cada).
- **Pacote exato**: `estudio.py recortar` tira o fundo do packshot do catálogo para compor por cima da cena.
- **Tema `t-cena`** no `estudio.py` (creme, laranja, fundo escuro; peças `img`, `logo_topo`, `logo_fecho`).
- **Motor Claude com skills**: a sessão ganhou a ferramenta `Skill`; as skills ficam em
  `/srv/estudio-feed/workspace/.claude/skills/`. Com `FEED_ESTUDIO_MOTOR=claude` e sem `ANTHROPIC_API_KEY`, o motor
  roda pelo login da assinatura do Rafael e o gasto diz que o valor do Claude é só o equivalente em API.
- **Na VPS**, em `/srv/estudio-feed/workspace`: `base-curada/01-real-verificada`, `marca/logo`, a régua em
  `saida-teste/carrossel-casca-no-cafe/render` e `instagram/estrategia/{10-voz,02-ganchos}.md`.

Para trocar de motor: `FEED_ESTUDIO_MOTOR=claude` e `FEED_ESTUDIO_MODELO=claude-opus-5-5` no `.env` do backend,
login feito (seção "Login do Claude dentro do contêiner") e `docker stack deploy`.

## Limites conhecidos
- O leitor do PC lê o que a página mostra a uma conta logada; se o Instagram mudar a página, ele devolve erro e o
  Rafael recebe o pedido de prints. Teto de 12 leituras por hora.
- O robô roda na mesma volta do blog. Enquanto o blog transcreve ou redige um guia, a prévia, os avisos do estúdio e
  o agendado do feed esperam: o agendado pode sair com atraso.
- A publicação segura a volta do robô enquanto a Meta processa as imagens (segundos; no máximo 5 minutos por contêiner).
- O registro em `instagram/publicacoes.jsonl` e na agenda (especificação, seção 11) ainda não foi feito.
