# Robô do blog do Café Canastra (v1 autônoma)

Transforma os vídeos que a marca já publica (Instagram, TikTok, YouTube) em **guias** no blog da Shopify
(`cafecanastra.com/blogs/blog`) e conversa com o Rafael pelo **WhatsApp da ValerIA**, com botões. Roda sozinho na
VPS, sem PC ligado e sem assinatura do Claude: o agente é Gemini, a pesquisa usa a busca do Google e um Chromium, a
transcrição é Whisper. Decisões do Rafael em 05/12/2026: opção C (Whisper na VPS), prévias no 553498861441, desvio
2A no webhook e swap de 4 GB com limite de memória (1A).

Código: `backend/app/blog/`. Serviço: `canastra_blog` (imagem `canastra-blog`, `backend/Dockerfile.blog`).
Testes: `backend/tests/test_blog_*.py`.

## Como funciona

| # | Etapa | O que faz |
|---|---|---|
| 1 | Coleta (todo dia, 7h) | Reels do IG (`media_url`, capa, views, salvamentos, compartilhamentos), vídeos do YouTube e do TikTok → `blog_videos`. Cada vídeo ganha um tema pela legenda (`temas.py`, os pilares da pesquisa de concorrência). |
| 1b | Avaliação | **Desde 10/12/2026 o Gemini assiste cada vídeo** (baixa o arquivo, vê a imagem e ouve a fala) e devolve tipo, nota de 0 a 10, o **assunto** (o que o vídeo ensina), a **leitura** (o que aparece) e a fala com o tempo, que vira a transcrição. Curiosidade = tipo com valor; venda = produto, afiliado, promoção. Sem o arquivo, avalia pela legenda. Antes: Só entra em guia o que ensina (educativo, dica, preparo, fazenda, processo, receita, bastidor) com nota ≥ 6. Afiliado, produto na mão, promoção e humor ficam de fora (decisão do Rafael, 06/12/2026). |
| 2 | Seleção | Tema com **3+ vídeos bons** e sem guia → mensagem "Proposta de guia" com **Fazer guia / Agora não**. Vídeo novo de tema que já tem guia → proposta de **atualizar** o guia (nunca post novo). Teto: 4 guias novos/mês. |
| 3 | Transcrição | Whisper `small` no serviço `blog`, um vídeo por vez (IG pelo `media_url`; YouTube/TikTok pelo yt-dlp). |
| 4 | Pesquisa | Agente Gemini com duas ferramentas: busca do Google e o Chromium (`abrir_pagina`). Sai com palavra-chave, perguntas reais, o que os concorrentes fazem, a lacuna e fatos com fonte. |
| 5 | Esboço | Gemini → mensagem com o esboço e **Aprovar esboço / Descartar**. Para mudar, o Rafael só escreve. |
| 6 | Guia | Gemini escreve o HTML no modelo de guia. O código barra Medeiros, saúde, preço, CMV, selo de origem, menção a IA e HTML ativo (refaz 1 vez; se insistir, para com erro). Fato fora da ficha e dos vídeos sai `[VERIFICAR]`. |
| 7 | Shopify | `articleCreate` **oculto**, template `article.video`, SEO, `custom.videos`, `custom.produtos_relacionados`, `custom.autor`, capa do vídeo. **Nada no texto diz que foi feito por IA** (proibido pelo Rafael em 05/12/2026; o código bloqueia). |
| 8 | Prévia | Foto do guia (Chromium, com `[VERIFICAR]` em amarelo) + link do admin + **Publicar / Agendar / Descartar**. Escrever = ajuste. |
| 9 | Publicação | Confere o texto **que está na loja** (sem `[VERIFICAR]` nem palavra proibida), publica ou agenda, e põe "Guia completo: <link>" na descrição do vídeo do YouTube. |

### Post de um vídeo só (decisão do Rafael, 10/12/2026)
Vídeo de curiosidade (nota ≥ 6) vira um post **só dele**, que explica o assunto a fundo e mostra o vídeo como referência
(ex.: o Reel da válvula desgaseificadora). Os guias de 3+ vídeos continuam. Regras (`selecao.propor_posts_de_video`):
- vídeo novo (até 3 dias) vira proposta na coleta do dia, todos; o acervo sai **um por dia**, o de mais pontos, e só
  quando nenhuma proposta de post de vídeo está parada esperando o Rafael;
- vídeo já proposto (mesmo recusado) não volta, nem o irmão dele em outra rede;
- outro vídeo do **mesmo assunto** de um post de vídeo publicado vira proposta de atualizar aquele post; se o post do
  mesmo assunto ainda está a caminho, espera;
- vídeo de receita vira post de receita (trilha das receitas), na hora.
Post: modelo `MODELO_VIDEO` (em resumo, o que o vídeo mostra com o link, o porquê com a pesquisa, na prática, perguntas,
fontes, chamada para ação), 600 a 1.200 palavras, template `article.video` com o vídeo.

### Direito autoral (10/12/2026)
O texto não pode ter 12+ palavras seguidas iguais a uma página que o robô abriu na pesquisa (Lei 9.610/98); citação
curta entre aspas, com fonte, pode. As páginas lidas ficam na pasta temporária do serviço; o código refaz uma vez e,
se insistir, para com erro.

### O mesmo vídeo em várias redes (`grupos.py`)
O mesmo Reel postado no TikTok e no YouTube é **um conteúdo só** (caso real de 06/12/2026: "Fruta verde não é café
ruim. É café cedo…" saiu no IG e no TikTok e caiu em duas propostas). Dois vídeos são o mesmo quando são de redes
diferentes, a legenda é parecida (sem hashtag, menção, link e emoji; mínimo de 20 letras; vale também a legenda curta
ser o começo da descrição do YouTube), a postagem fica a até 7 dias e a duração bate quando as duas são conhecidas
(o IG não dá duração). Um vídeo por rede em cada grupo. O grupo é calculado na hora, sem coluna nova.
- **Seleção:** o grupo conta **uma vez** para os 3 vídeos bons, vale a **soma** das métricas e é bom se for bom em
  alguma rede. Irmão novo de vídeo já usado num guia não vira atualização; o mesmo vale para a receita.
- **Avaliação:** um vídeo por grupo vai ao Gemini; os irmãos herdam tipo, nota e motivo.
- **Transcrição:** uma por grupo; a fala vai para todos os irmãos, e quem já tem fala num irmão não transcreve.
- **Guia** (`custom.videos`, texto, capa e link no YouTube): um vídeo por grupo, o do **YouTube** se houver, senão o
  da rede com mais views. Guia antigo que listou os dois irmãos também passa a mostrar um só.

### WhatsApp
**Desde 11/12/2026 o blog fala pela central** (`docs/central-whatsapp.md`): o desvio do número do Rafael, a janela de
24 h, o pulso e as mensagens guardadas são dela. O texto livre do Rafael passa pela central, que usa as ferramentas do
blog (`app/blog/central.py`); os botões `blog:` continuam indo direto para o robô.

- **Desvio (2A)**, em `app/webhook/meta_router.py`, depois do Dev Router e antes de virar lead: do `BLOG_ADMIN_PHONE`,
  vão para o robô só o clique num botão `blog:*` e o texto que ele está esperando (ajuste depois de uma prévia, a data
  do agendamento, a resposta ao pulso). Uma vez só; o próximo texto segue para a ValerIA. O resto segue como sempre.
- **Janela de 24 h:** com a janela fechada, o robô manda o modelo de utilidade `BLOG_TEMPLATE_JANELA` e guarda as
  mensagens; quando o Rafael responde, elas saem. Quando faltam menos de 4 h para fechar, ele manda um pulso
  ("responda qualquer coisa"); a resposta renova a janela e não vai para a ValerIA. Um pulso por dia, no máximo (a Meta
  cobra mensagem dentro da janela desde 01/10/2026).

### Memória da VPS
VPS de 8 GB com ~0,7 GB livre. Swap de 4 GB criado em 05/12/2026 (`/swapfile`, `vm.swappiness=10`). O serviço `blog`
tem teto de 1,5 GB e 1,5 CPU: se estourar, só ele reinicia. Chromium abre e fecha a cada uso; o Whisper é solto da
memória quando o guia sai da transcrição.

## Trilhas além dos guias (decisões do Rafael, 06/12/2026)
- **Sem programação fixa.** Cada post nasce de um gatilho e o Rafael aprova pelo WhatsApp.
- **Em alta:** no máximo uma proposta por semana. O agente busca as notícias da semana do mundo do café (safra e clima,
  mercado e preço da saca, cafeterias e bebidas, métodos, eventos e concursos, pesquisa, cultura) e o filtro só deixa
  passar o que é de café, com relevância ≥ 7, com fonte e ainda não coberto. Saúde, política e o que não é café ficam fora.
  Post de 500 a 900 palavras, template padrão de artigo (sem vídeo).
- **Receita:** quando o blog passa 3 dias sem post publicado e nada está a caminho. Primeiro uma receita que a Canastra
  gravou em vídeo; sem vídeo, uma clássica da lista (`receitas.py`).
- Migração: `supabase/migrations/20261206_blog_trilhas.sql`.
- Receita: o que está parado esperando o Rafael (proposto, esboço, revisão) há mais de 3 dias não segura a receita.
- Migração do post por vídeo: `supabase/migrations/20261210_blog_post_por_video.sql` (antes de subir o serviço).

## Variáveis do `.env` do backend (valores quem põe é o Rafael)
| Variável | O que é |
|---|---|
| `BLOG_ATIVO=true` | liga o desvio e o robô |
| `BLOG_ADMIN_PHONE=553498861441` | quem recebe as prévias |
| `BLOG_TEMPLATE_JANELA` | nome de um modelo de UTILIDADE aprovado, para reabrir a janela (ex.: `followjoao_conversa_solicitacao`) |
| `BLOG_TEMPLATE_PARAMETROS` | os valores das variáveis do modelo, separados por vírgula (ex.: `Rafael` para o {{1}}) |
| `SHOPIFY_LOJA`, `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` | app do Dev Dashboard com `write_content` e `read_products` |
| `META_IG_TOKEN`, `META_IG_USER_ID` | os mesmos do agente de Instagram da central |
| `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` | OAuth do dono do canal (escopo `youtube.force-ssl`) |
| opcionais | `BLOG_MODEL` e `BLOG_MODEL_PESQUISA` (padrão gemini-3.8-flash; o 2.5-pro não aceita conta nova desde 12/2026), `BLOG_WHISPER_MODELO` (small), `BLOG_AUTOR` (Rafael), `BLOG_DOMINIO` (cafecanastra.com), `BLOG_HORA_COLETA` (7), `BLOG_CHANNEL_ID` |

**Shopify (doc oficial, 05/12/2026):** app novo só pelo Dev Dashboard (dev.shopify.com → Create app → Versions:
escopos, Release → Install na loja). Token pelo client credentials grant, vale 24 h; o robô pede outro sozinho. App e
loja na mesma organização, senão `shop_not_permitted`.

## Ordem para ligar (cada passo de produção com o ok do Rafael)
1. Aplicar `supabase/migrations/20261205_blog_automacao.sql` pelo psql do `supabase_db` e recarregar o PostgREST (SIGUSR1).
2. Pôr as variáveis no `.env` do backend na VPS, com `BLOG_ATIVO=false` ainda.
3. Push para `master` (deploy): sobe a API com o desvio (desligado) e o serviço `canastra_blog` parado.
4. `BLOG_ATIVO=true` e `docker service update --force canastra_api canastra_blog`.

## Roteiro de aceitação (pelo celular do Rafael)
1. Com `BLOG_ATIVO=false`, uma mensagem do 553498861441 para a ValerIA é respondida pela ValerIA, como hoje.
2. Ligado: às 7h (ou forçando a seleção) chega "Proposta de guia" com 3 a 5 links e os botões **Fazer guia / Agora não**.
3. "Agora não" responde "fica para depois"; o tema não volta no dia seguinte.
4. "Fazer guia" → em até ~30 min chega o esboço com **Aprovar esboço / Descartar**.
5. Escrever "foque mais em X" depois do esboço → chega um esboço novo que segue o pedido. A ValerIA NÃO responde essa mensagem.
6. "Aprovar esboço" → chega a foto da prévia (com [VERIFICAR] em amarelo) e a mensagem com o link do admin e
   **Publicar / Agendar / Descartar**. No admin, o artigo está **oculto**, no template `article.video`, com vídeos,
   produtos relacionados, autor, título e descrição de SEO, e nenhuma menção a IA.
7. O texto não tem Medeiros, preço, CMV, alegação de saúde nem menção a IA.
8. "Publicar" com [VERIFICAR] no texto da loja → o robô recusa e diz quantos faltam. Depois de apagar no admin, publica.
9. Publicado: a descrição do vídeo do YouTube do guia termina com "Guia completo: <link>".
10. "Agendar" → o robô pede a data; "10/12 09:00" agenda; na hora, chega "Publicado como agendado".
11. Ficar 20 h sem escrever → chega o pulso; responder 👍 não chega à ValerIA e o robô continua mandando prévias.
12. Depois de 24 h sem resposta → o robô manda o modelo de utilidade; ao responder, as prévias guardadas chegam.
13. `docker stats`: o `canastra_blog` nunca passa de 1,5 GB; a API e o banco seguem normais durante a transcrição.
