# Agente de feed do Instagram (fatia 1)

Desenho e roteiro de aceitação: `central-claude/docs/agente-feed-especificacao.md`, seção 16.1.

## Como funciona
- O estúdio (PC do Rafael) desenha o post e envia por `POST /api/agente-feed/posts` (multipart: `meta` em JSON +
  `prancha.png`, `01.png`...). As imagens vão para o bucket `feed` do Supabase; o post entra em `feed_posts`.
- O robô (`app/feed/worker.py`, dentro do serviço `blog`) manda no WhatsApp a prancha, a capa e a legenda com
  **Publicar / Agendar / Descartar**, pela central (prefixo `feed:`, rótulo "🖼️ Feed").
- **Nesta fatia nada vai ao Instagram.** Publicar e Agendar só registram a decisão.
- Ajuste por texto ou áudio: a central chama `feed_ajustar`, o robô grava um trabalho em `feed_trabalhos` e o estúdio
  lê em `GET /api/agente-feed/trabalhos`. O reenvio do post vira versão nova e fecha os trabalhos pendentes.

## Variáveis do `.env` do backend
| Variável | O que é |
|---|---|
| `FEED_ATIVO=true` | liga o agente na central e o robô no serviço `blog` |
| `AGENTE_FEED_TOKEN` | token do estúdio; sem ele as rotas respondem 503 |
| opcional | `FEED_CHANNEL_ID` (senão usa o canal da central ou do blog) |

## Ordem para ligar (cada passo de produção com o ok do Rafael)
1. Aplicar `supabase/migrations/20261215_feed_agente.sql` pelo psql do `supabase_db` e recarregar o PostgREST (SIGUSR1).
2. Push para `master` com `FEED_ATIVO` ausente: o código sobe parado; blog e central seguem como estão.
3. Pôr `AGENTE_FEED_TOKEN` e `FEED_ATIVO=true` no `.env` e `docker service update --force canastra_api canastra_central canastra_blog`.
4. No PC, `FEED_API_URL` e `FEED_API_TOKEN` no `.env` da central-claude.
5. Roteiro de aceitação da seção 16.1, pelo celular do Rafael.

## Limite conhecido
O robô roda na mesma volta do blog. Enquanto o blog transcreve ou redige um guia, a prévia do feed espera.
