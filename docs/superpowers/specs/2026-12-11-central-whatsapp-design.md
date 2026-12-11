# Central do Rafael no WhatsApp — desenho

**Data:** 11/12/2026 · **Ramo:** `feat/central-whatsapp` · **Decisões:** do Rafael, nesta data, uma a uma.

## Objetivo

O número do Rafael (`553498861441`, o mesmo `BLOG_ADMIN_PHONE` de hoje) deixa de conversar com a ValerIA de vendas
e passa a conversar com uma **central**: um bot que fala com os agentes da operação. Na v1, o agente ligado é o
**robô do blog**. O próximo será o **agente de repost de stories** (desenho próprio, fora deste documento; ver o fim).

## Decisões do Rafael (11/12/2026)

1. **Do número dele, quem responde é sempre a central.** Para testar a ValerIA de vendas, ele usa outro número.
2. **A central só fala dos agentes ligados a ela** (status, pausar/retomar, pendências, repassar pedidos). Fora
   disso, diz que ainda não há agente para aquilo. Não é assistente geral (CRM, vendas e estoque seguem com
   `#consultas` e o Alek).
3. **IA com ferramentas por agente** (Gemini com chamadas de função). Botões não passam pela IA.
4. **Áudio na v1**, reaproveitando `app.agent.gemini_client.transcribe_audio`.
5. **A central assume o "pulso" da janela de 24 h**, que hoje é do blog.

## 1. Como a mensagem anda

### Chegada (webhook, `app/webhook/meta_router.py`)
O desvio de hoje (`app.blog.roteador.capturar`) vira `app.central.roteador.capturar`:

- Mensagem de outro número: segue para a ValerIA, como hoje.
- Do número do dono (`CENTRAL_ADMIN_PHONE`, com `CENTRAL_ATIVO=true`):
  - **botão** cujo id começa com o prefixo de um agente registrado (`blog:`, depois `repost:`): vai para a fila
    daquele agente (`blog:eventos`), sem IA;
  - **resposta curta a um pulso pendente** (só emoji, ou até 3 palavras sem pedido, como "ok", "👍", "tá"): só
    renova a janela, sem IA e sem resposta;
  - **qualquer outra coisa** (texto, áudio, botão da própria central `central:`): vai para a fila `central:eventos`;
  - **nunca** cai na ValerIA de vendas. Se o desvio der erro, a mensagem é descartada com log e alerta, em vez de virar
    lead (hoje ela segue para a ValerIA; isso muda de propósito).
- Toda mensagem do dono renova a janela de 24 h.

### A central (serviço novo `canastra_central`, como o `canastra_blog`)
Consome `central:eventos`:
1. Áudio: baixa a mídia e transcreve com `transcribe_audio`.
2. Monta o contexto: os agentes registrados (nome e descrição), o que cada um espera do Rafael agora e as últimas
   20 trocas (Redis `central:historico`, TTL 7 dias).
3. Chama o Gemini (`CENTRAL_MODEL`, padrão `gemini-3.8-flash`) com as ferramentas de todos os agentes e as da
   própria central.
4. Executa a ferramenta escolhida e responde com o resultado dela. A IA não inventa número: só repete o que as
   ferramentas devolvem.

### Contrato de um agente: `app/<agente>/central.py`
```python
AGENTE = Agente(
    id="blog", nome="Blog", emoji="📝", prefixo_botao="blog:",
    descricao="Escreve e publica os posts do blog a partir dos vídeos.",
    ferramentas=[...],          # Ferramenta(nome, descricao, parametros, tipo, executar)
    esperando=async_fn,         # -> lista do que o agente espera do Rafael agora
)
```
- `tipo="consulta"`: lê o estado do agente (Supabase/Redis) e devolve texto. Resposta direta.
- `tipo="reversivel"` (pausar, retomar): executa e diz que fez.
- `tipo="sem_volta"` (publicar, repostar, descartar): a central **não executa**; manda uma mensagem com o botão do
  próprio agente (`blog:publicar:<id>`), e só o clique executa.

Ligar um agente novo é criar esse arquivo e registrá-lo em `app/central/registro.py`. A central não muda.

Ferramentas da própria central: `agentes_ligados`, `custo_do_mes`.

### Saída: `app/central/envio.py`
- Único caminho para mandar mensagem ao dono, usado pela central e por todos os agentes.
- Toda mensagem começa com o emoji e o nome do agente: "📝 Blog: …", "🔁 Repost: …", "🤖 Central: …".
- Cuida da janela de 24 h (ver parte 2).

## 2. Falhas, travas, janela e custo

### Falhas
| O que falhou | O que acontece |
|---|---|
| Gemini (central) | 2 novas tentativas; depois "🤖 Central: não consegui entender agora, tenta de novo." Botões seguem funcionando. |
| Transcrição do áudio | "🤖 Central: não consegui ouvir o áudio, manda por texto?" |
| Ferramenta de um agente | "🤖 Central: o Blog não respondeu agora." Erro com log. |
| Pedido ambíguo | Pergunta com botões `central:` (ex.: [Pausar repost] [Pausar blog]). |

### Travas
- Só o número do dono fala com a central.
- Ação sem volta: sempre com o botão do agente, nunca só pelo texto.

### Janela de 24 h (sai do blog e vem para a central)
- Mensagem livre só até 24 h depois da última mensagem do dono.
- **Pulso:** quando faltam menos de 4 h, a central manda um só, valendo por todos os agentes: "🤖 Central: responda
  qualquer coisa (um 👍 basta) para os agentes continuarem falando com você." No máximo um por dia (a Meta cobra a
  mensagem dentro da janela desde 01/10/2026).
- **Janela fechada:** os avisos de todos os agentes vão para `central:pendentes`; sai um único template de utilidade
  (`CENTRAL_TEMPLATE_JANELA`); quando o dono responde, os pendentes saem na ordem.
- **Avisos não urgentes** (o agente marca `urgente=False`) com a janela fechada não disparam template: esperam a
  próxima abertura.

### Custo
- `app/blog/custos.py` vira `app/central/custos.py`, com uma coluna `agente`. Cada mensagem registra IA, áudio e
  template.
- `custo_do_mes` responde por agente e no total.

## 3. Migração do blog

- Botões `blog:*`: iguais.
- `app/blog/janela.py`, o envio e o pulso vão para `app/central/`. O blog passa a mandar por `app.central.envio`.
- `app/blog/roteador.py` sai. O "próximo texto é do blog" (`blog:aguardando`) acaba: o blog declara em `esperando`
  o que aguarda (ajuste, data), e a central decide para onde vai o texto. Ferramentas do blog que recebem esse texto:
  `ajustar_esboco(guia, texto)` e `agendar(guia, data)`.
- Ferramentas do blog na v1: `em_andamento`, `esperando_ok`, `refazer_esboco`, `ajustar_esboco`, `agendar`,
  `pausar`, `retomar`, `custo_do_mes`.
- Variáveis: `CENTRAL_ATIVO`, `CENTRAL_ADMIN_PHONE`, `CENTRAL_TEMPLATE_JANELA`, `CENTRAL_TEMPLATE_PARAMETROS` e
  `CENTRAL_MODEL`. As `BLOG_ADMIN_PHONE` e `BLOG_TEMPLATE_*` de hoje servem de valor padrão na transição, para o deploy
  não depender de mexer no `.env`.
- As chaves Redis `blog:janela:*` e `blog:pendentes` são lidas uma vez e passadas para `central:*` no primeiro boot,
  para não perder a janela aberta nem as mensagens guardadas.

## 4. Testes e aceitação

**Testes (commit separado e anterior ao código):**
- roteamento: outro número vai para a ValerIA; dono com botão `blog:` vai para `blog:eventos`; dono com texto ou áudio
  vai para `central:eventos`; erro no desvio nunca entrega à ValerIA;
- resposta curta a pulso: só renova a janela, sem IA;
- central: consulta responde com o texto da ferramenta; reversível executa; sem volta manda botão e não executa;
- falhas: Gemini fora (2 tentativas e aviso), áudio ilegível, ferramenta com erro;
- janela: pulso no máximo 1/dia; janela fechada guarda e manda 1 template; resposta entrega os pendentes na ordem;
- migração das chaves Redis do blog;
- registro: um agente de teste se liga só criando o `central.py`.

**Roteiro de aceitação pelo celular do Rafael (aprovado por ele antes do deploy):**
1. "Como está o blog?" por texto e depois por áudio.
2. "Pausa o blog" e depois "retoma".
3. "Publica o post X": vem botão de confirmação, e só o clique publica.
4. Responder 👍 a um pulso: nenhuma resposta, janela renovada.
5. Clicar num botão antigo do blog: funciona como antes.
6. De outro número: a ValerIA de vendas responde normal.

**Deploy:** cada passo de produção com o ok do Rafael (variáveis, push para `master`, subir `canastra_central`).

## Ajustes feitos no plano (11/12/2026)
- Custo por agente pelo prefixo do `item` em `blog_custos` (`central_gemini`, `central_audio`), sem coluna nova.
- Histórico da central: últimas 40 mensagens, sem prazo de validade.
- Sem `agentes_ligados`: a lista vai no contexto de toda chamada. `refazer_esboco` virou `blog_ajustar`.
- A central é um agente do registro (`app/central/agente.py`), com `central_custo_do_mes` e os botões `central:`.
- Com `CENTRAL_ATIVO` desligada, os botões dos agentes continuam funcionando e o texto vai para a ValerIA.
- Sem "aviso não urgente" na v1 (nenhum aviso do blog pode esperar); entra quando um agente precisar.

## Fora deste desenho: agente de repost de stories (próximo)

Requisitos já combinados, para o desenho dele:
- Instagram pela API oficial: webhook `story_mention` (só contas públicas, ou privadas que seguem a marca), mídia
  pela URL do CDN, publicação com `media_type=STORIES`. TikTok fora (não há API de stories).
- Foto: repostar só se for o produto de fato; não repostar reclamação, crítica ou texto negativo na imagem. Vídeo:
  assistir e seguir a mesma regra; ignorar repost de vídeo nosso.
- **Repost num horário sorteado entre 7 e 36 minutos depois da postagem do cliente**; fila gravada; conferir se o story
  ainda está no ar antes de postar; apagar a mídia depois do repost (regra da Meta de não guardar a mídia).
- A Meta não deixa marcar o cliente no repost pela API (sem figurinha de menção): a marcação vai escrita na imagem.
- Liga-se à central com prefixo `repost:` e emoji 🔁.
