# Central do Rafael no WhatsApp

Desenho: `docs/superpowers/specs/2026-12-11-central-whatsapp-design.md`. Plano: `docs/superpowers/plans/2026-12-11-central-whatsapp.md`.

## Como funciona
- Do número do Rafael, o botão de um agente (`blog:`) vai direto para a fila dele; o resto (texto, áudio) vai para a
  central (`central:eventos`), que responde pelo Gemini com as ferramentas de cada agente. Nada vira lead.
- Consulta responde direto; pausar/retomar executa; publicar/descartar sempre pede o clique num botão.
- A janela de 24 h é da central: um pulso por janela, valendo por todos os agentes; a resposta curta só renova.
- Custo: `blog_custos`, itens `central_gemini` e `central_audio`. "Quanto a central gastou este mês?" responde.

## Ligar um agente novo
1. Criar `backend/app/<agente>/central.py` com `AGENTE = Agente(...)` (ver `app/blog/central.py`).
2. Pôr o módulo em `MODULOS` de `app/central/registro.py`.
3. O agente manda mensagem por `janela.Prefixado(janela.Mensageiro(...), AGENTE.rotulo)`.

## Variáveis do `.env` do backend
| Variável | O que é |
|---|---|
| `CENTRAL_ATIVO=true` | liga a central (texto e áudio do Rafael vão para ela) |
| `CENTRAL_ADMIN_PHONE` | número do Rafael; vazio = `BLOG_ADMIN_PHONE` |
| `CENTRAL_TEMPLATE_JANELA`, `CENTRAL_TEMPLATE_PARAMETROS` | modelo de utilidade para reabrir a janela; vazios = os `BLOG_*` |
| opcionais | `CENTRAL_MODEL` (gemini-3.8-flash), `CENTRAL_CHANNEL_ID` |

## Ordem para ligar (cada passo de produção com o ok do Rafael)
1. Push para `master` com `CENTRAL_ATIVO` ausente: sobe o serviço `canastra_central` parado. Os botões do blog
   continuam indo para o blog; o texto do Rafael vai para a ValerIA, como antes. Enquanto isso, ninguém manda pulso
   nem despeja as mensagens guardadas: fazer o passo 2 em seguida.
2. `CENTRAL_ATIVO=true` no `.env` e `docker service update --force canastra_api canastra_central canastra_blog`.
3. Roteiro de aceitação abaixo, pelo celular do Rafael.

## Roteiro de aceitação (pelo celular do Rafael)
1. "Como está o blog?" por texto e depois por áudio.
2. "Pausa o blog" e depois "retoma".
3. "Publica o post X": vem botão de confirmação, e só o clique publica.
4. Responder 👍 a um pulso: nenhuma resposta, janela renovada.
5. Clicar num botão antigo do blog: funciona como antes.
6. De outro número: a ValerIA de vendas responde normal.
