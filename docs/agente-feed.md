# Agente de feed do Instagram (fatias 1, 2 e 3)

Desenho: `central-claude/docs/agente-feed-especificacao.md` (seções 9, 10, 11 e 16.1).
Contrato com o estúdio do PC: `central-claude/docs/agente-feed-contrato-api.md`.

## Como funciona
- O estúdio (PC do Rafael) desenha o post e envia por `POST /api/agente-feed/posts` (multipart: `meta` em JSON +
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

## Limites conhecidos
- O robô roda na mesma volta do blog. Enquanto o blog transcreve ou redige um guia, a prévia, os avisos do estúdio e
  o agendado do feed esperam: o agendado pode sair com atraso.
- A publicação segura a volta do robô enquanto a Meta processa as imagens (segundos; no máximo 5 minutos por contêiner).
- O resultado de 48 h e o registro em `instagram/publicacoes.jsonl` e na agenda (especificação, seção 11) ainda não foram feitos.
