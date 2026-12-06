# Roteiro técnico — Devolver conversões para Meta e Google Ads

Público: Rafael (técnico). O passo a passo da gestora de tráfego é outro documento.

## 1. O que é

O CRM varre os leads que vieram de clique de anúncio (CTWA na Meta, `gclid`/`gbraid`/`wbraid` no
Google) e enfileira em `ad_conversions` três etapas do funil: `qualified` (repasse ao vendedor),
`opportunity` (orçamento/proposta) e `purchase` (venda, com valor real). Um sender no worker entrega
a fila: Meta pela Conversions API for Business Messaging, Google pela Data Manager API. O resultado é
visível na aba "Conversões enviadas" do /trafego.

Specs: `docs/superpowers/specs/2026-10-08-conversoes-ads-design.md` e
`docs/superpowers/specs/2026-10-13-conversoes-ads-ativacao-design.md` (ativação).

### Configuração feita em 13/10/2026 (vale sobre o que estiver abaixo)

- **Etapa `lead` (clique) não é mais enfileirada.** No Google o clique já é contado pelas conversões
  do site ("Atacado 2 obg", "Terceirização 2 Obg") e por "Leads de mensagens"; a Meta conta a
  conversa sozinha. `GOOGLE_ADS_CONVERSION_ACTION_LEAD` fica sem valor.
- **Valores:** `ad_conversion_values` fica **vazia** — qualificado e oportunidade vão sem valor (só
  contagem); venda vai com o valor real. Não rode `calcular_valores --aplicar` sem nova decisão (o
  valor esperado medido em 13/10 era R$ 0,39–3,54 por qualificado). Reavaliar em ~90 dias.
- **Google:** ações `UPLOAD_CLICKS` na conta 186-141-6291 (login pela MCC 364-380-9068):
  Lead_Qualificado `7832684373` (`_QUALIFIED`), Oportunidade_Criada `7832557577` (`_OPPORTUNITY`),
  Venda_Fechada `7832537162` (`_PURCHASE`). Data Manager API ativada no projeto Cloud **GAds-CRM**
  (conta canastrainteligencia@gmail.com). Refresh token regerado com `adwords` + `datamanager` pela
  conta canastrainteligencia. Todo evento leva `eventSource: "OTHER"` (sem ele a API responde 400).
- **Meta:** `META_CAPI_ACCESS_TOKEN` = o mesmo token dos canais `meta_cloud` (system user
  **Sistema_API**, já tem `whatsapp_business_manage_events`). Dataset `950217978158864`, ligado ao WABA
  `1399531671927018`, fica no portfólio dono do WABA: **"Café Canastra Torrefação de Cafés
  Especiais"** (`1338125734024745`) — não aparece no portfólio "Café Canastra". O Rafael tem acesso
  pela conta principal.
- **⚠️ Teste na Meta só com o código ATIVO** copiado da aba Testar eventos do dataset (com a aba
  aberta). Código inventado ou expirado: a Meta responde "does not match an active Test Events
  session… processed normally" e o evento conta como **real** (aconteceu em 13/10 com 3 eventos de R$ 1).
- Valores prontos para o `.env` ficam em `/root/.secrets/conversoes-ads.env` na VPS (root, 600).

### Ajuste de 14/10/2026 (cartão cf1d26dd — conversões infladas no Google Ads)

- **As ações do CRM no Google (Lead_Qualificado, Oportunidade_Criada, Venda_Fechada) são
  secundárias**: ficam fora da coluna "Conversões" e aparecem só em "Todas as conv.". Se ficarem
  principais, somam com as conversões do site e a mesma pessoa conta duas vezes (em 14/10, na
  campanha Terceirização: 29 + 9).
- **"Lead captado" = metas personalizadas**, não uma ação: **Empório e Cafeteria** (Atacado 2 obg
  `7382055753` + Conversation started `7288479086`) e **Terceirização** (Terceirização 2 Obg
  `7394745545` + Conversation started). Não existe ação Lead_Captado.
- **Janela retroativa** `CONVERSIONS_BACKFILL_DAYS` (padrão 90, limitada a 1..90): idade máxima do
  **evento** para entrar na fila e para ser enviado; evento mais velho vira `fora_da_janela` sem
  envio. As janelas das plataformas (Meta 7 dias, Google 90 dias de clique) continuam valendo por
  cima. A seleção de leads segue olhando cliques de 90 dias (venda recente de clique antigo continua
  válida).
- **Modo simulação** `CONVERSIONS_DRY_RUN=true`: o worker roda varredura e envio só contando — não
  grava na fila, não reivindica, não envia. O log mostra `[CONVERSOES][SIMULACAO] ...`.
- **Scripts** (de dentro do container, em `/app`; ambos só leem):
  - `python -m scripts.conversoes.checar_duplicatas` — relatório de duplicatas por lead × etapa ×
    plataforma, venda × plataforma e `event_id`; sai com 1 se houver duplicata.
  - `python -m scripts.conversoes.simular_ativacao [--dias N]` — quantos eventos a varredura
    enfileiraria e quantos o sender enviaria agora, por plataforma × etapa × idade do evento.
- **Regra: simular antes de qualquer reativação** (fim de pausa, etapa ou plataforma nova). Rode
  `simular_ativacao` (com o `--dias` que pretende usar), confira o tamanho do salto e só então ligue.

## 2. Variáveis de ambiente

Lidas com `os.getenv` (api e worker leem o mesmo `.env`). Plataforma **ligada mas sem
configuração** (falta `META_CAPI_DATASET_ID`/`_ACCESS_TOKEN`/`META_WABA_ID`, ou
`GOOGLE_ADS_CUSTOMER_ID`/`_CLIENT_ID`/`_CLIENT_SECRET`/`_REFRESH_TOKEN`) é **pulada inteira**: o
sender não reivindica nenhuma linha dela, nada gasta tentativa, e o log do worker avisa a cada tick
(`[CONVERSOES] meta ligada mas sem configuração (VAR): nada sai da fila`). Ao configurar e reiniciar,
a fila sai sozinha. O ID da ação do Google é por etapa: se faltar só o de uma etapa, as linhas
**dessa etapa** ficam fora da consulta do sender (não são reivindicadas, não gastam tentativa, não
ocupam vaga do lote) e o log avisa a cada tick (`[CONVERSOES] google: sem
GOOGLE_ADS_CONVERSION_ACTION_LEAD — as linhas dessas etapas ficam na fila`). As outras etapas saem
normalmente. Sem nenhuma ação configurada, o Google é pulado inteiro. Valores do `.env` são lidos
com `strip()` (espaço/quebra de linha no fim não quebram a credencial).

| Variável | Uso | Default |
|---|---|---|
| `CONVERSIONS_META_ENABLED` | Liga o envio para a Meta. Desligada, as linhas ficam `pendente`. | `false` |
| `CONVERSIONS_GOOGLE_ENABLED` | Idem, Google. | `false` |
| `CONVERSIONS_TEST_MODE` | Meta: inclui `test_event_code`; **sem `META_CAPI_TEST_EVENT_CODE` a Meta fica pulada** (o evento sairia como real). Google: `validateOnly: true`. | `false` |
| `CONVERSIONS_BACKFILL_DAYS` | Janela retroativa: idade máxima do evento (dias) para entrar na fila e ser enviado. Inválido → 90; limitado a 1..90. | `90` |
| `CONVERSIONS_DRY_RUN` | Simulação: varredura e envio só contam (log `[CONVERSOES][SIMULACAO]`), sem gravar nem enviar. | `false` |
| `CONVERSIONS_OPPORTUNITY_ENABLED` | Liga o estágio `opportunity` (`Oportunidade_Criada` no Google, `InitiateCheckout` na Meta). Desligada, a varredura não enfileira oportunidade: o orçamento move o card, o evento não sai (decisão P1, 04/12/2026; reservado ao "lead bom" da M1). | `false` |
| `CONVERSIONS_META_PURCHASE_WINDOW_DAYS` | Janela clique→compra na Meta, em dias (limitada a 7..90). | `90` |
| `META_CAPI_DATASET_ID` | Dataset ligado ao WABA (destino do `POST /{id}/events`). | sem default |
| `META_CAPI_ACCESS_TOKEN` | Token de system user (seção 4). | sem default |
| `META_CAPI_TEST_EVENT_CODE` | Código da aba Test Events. | sem default |
| `META_CAPI_API_VERSION` | Versão do Graph. | `v25.0` |
| `META_WABA_ID` | WABA (já existe; os 3 canais `meta_cloud` usam o mesmo). | já configurado |
| `GOOGLE_ADS_CONVERSION_ACTION_LEAD` / `_QUALIFIED` / `_OPPORTUNITY` / `_PURCHASE` | ID numérico de cada ação "Importar de cliques" (`productDestinationId`). | sem default |
| `GOOGLE_ADS_REFRESH_TOKEN` | Regerado com os escopos `adwords` + `datamanager` (seção 5). | já existe, trocar |
| `GOOGLE_ADS_CLIENT_ID`, `_CLIENT_SECRET`, `_CUSTOMER_ID`, `_LOGIN_CUSTOMER_ID` | Já existem (ver `google-ads-conexao.md`). Customer = `1861416291`; `loginAccount` só vai se for diferente. | já configurados |

Lembrete: o `.env` da VPS é o que vale; depois de editar, reinicie api e worker.

## 3. Ordem de ativação

> **⚠️ Antes de tudo: aplique `supabase/migrations/20261008_ad_conversions.sql` em produção ANTES
> de subir a branch para `master`.** O push para `master` dispara o deploy automático, e o código
> novo já lê colunas que só a migration cria: o /trafego (`traffic_report`) e a origem do lead
> (`/api/leads/[id]/origin`) selecionam `leads.gbraid`/`wbraid`, e o worker lê `ad_conversions`.
> Deploy antes da migration = /trafego e painel de origem quebrados até ela ser aplicada.
>
> Não re-rode a `20261006b_lead_timeline_triggers.sql` depois da 20261008 (recria sobrecargas
> antigas e todo insert em `leads` falha com "function is not unique"); se precisar, re-rode a
> 20261008 logo em seguida.

Tudo começa com as duas plataformas desligadas.

1. **Migration (antes do push) e deploy.** Aplicada à mão (idempotente), a partir da raiz do repo:
   ```bash
   docker exec -i $(docker ps --format '{{.Names}}' | grep supabase_db | head -1) \
     psql -U postgres -d postgres -v ON_ERROR_STOP=1 < supabase/migrations/20261008_ad_conversions.sql
   ```
   A migration começa com `set local lock_timeout = '5s'`: o `alter table leads` precisa de lock
   exclusivo, e sem o limite ele ficaria na fila atrás de uma transação longa travando todas as
   escritas em `leads` (webhook do WhatsApp). Se falhar com `canceling statement due to lock
   timeout`, nada foi aplicado (é uma transação só): rode de novo em seguida.
   Logo depois, confira que o trigger de entrada enxerga `gbraid` (nada é gravado — `rollback`):
   ```sql
   begin;
   insert into leads (id, phone, gbraid) values (gen_random_uuid(), '5500000000000', 'teste-gbraid')
     returning id \gset
   select event_type, new_value, metadata->>'gbraid' from lead_events where lead_id = :'id';
   -- esperado: entrada | Google Ads | teste-gbraid
   rollback;
   ```
   Só depois faça o push/deploy, com `CONVERSIONS_*_ENABLED` ausentes/`false`. A tarefa
   `conversions-sweep` (1800 s) enche a fila, inclusive os 90 dias de histórico. Confira o que **seria** enviado:
   ```sql
   select platform, stage, status, count(*) from ad_conversions group by 1,2,3 order by 1,2,3;
   ```
2. **Valores estimados.** No container da API, a partir de `backend/`:
   ```bash
   python -m scripts.conversoes.calcular_valores                     # só imprime a proposta
   python -m scripts.conversoes.calcular_valores --aplicar --por "<nome>"   # depois de aprovada
   ```
   O script propõe só `lead` (calculado só com leads que têm clique Google, porque só o Google
   recebe essa etapa) e `qualified`. Células com N < 20 vêm marcadas: decida se usa `geral` no
   lugar. O valor de `opportunity`, que o script não propõe, é definido à mão:
   ```sql
   insert into ad_conversion_values(segment,stage,value,updated_by)
   values ('atacado','opportunity',<v>,'<nome>')
   on conflict (segment,stage) do update
     set value=excluded.value, updated_by=excluded.updated_by, updated_at=now();
   ```
   Cada mudança de valor reinicia o aprendizado das plataformas; não recalcule por hábito.
   Depois de aprovar, preencha o valor nas linhas que já estão na fila:
   ```sql
   update ad_conversions c set value = v.value
   from ad_conversion_values v
   where c.status='pendente' and c.value is null and c.stage=v.stage and c.segment=v.segment;
   ```
3. **Modo teste.** `CONVERSIONS_TEST_MODE=true` e ligue **uma** plataforma por vez.
   - Meta: o evento aparece em Events Manager, aba Test Events, do dataset. Precisa de
     `META_CAPI_TEST_EVENT_CODE`: com o modo teste ligado e o código vazio, a Meta fica pulada
     (nada é enviado — sem o código o evento iria como real e, como o modo teste não consome a
     linha, sairia de novo a cada 6 h). O log do worker avisa a variável que falta.
   - Google: o envio vai com `validateOnly`; **nada aparece na conta**, a resposta só diz que a
     validação passou.
   Em modo teste o sender manda no máximo 10 linhas por rodada, e **o envio de teste nunca muda
   `status` nem `attempts`, dê certo ou errado**: a linha continua `pendente`, com `last_response` =
   `{"modo_teste": true, "resposta": ...}`, `last_error` com o erro (se houve) e `next_attempt_at`
   6 h à frente (para não reenviar a mesma amostra a cada 5 min). Um 400 de teste (ID de ação
   errado, payload ruim) aparece em `last_error` para você corrigir — mas não queima a linha real.
   Para ver o resultado dos testes:
   ```sql
   select platform, stage, last_error, last_response from ad_conversions
   where last_response->>'modo_teste' = 'true' order by next_attempt_at desc limit 20;
   ```
   Ao sair do modo teste, antecipe as linhas que ficaram esperando para que saiam de imediato:
   ```sql
   update ad_conversions set next_attempt_at = now() where status = 'pendente';
   ```
4. **Produção.** `CONVERSIONS_TEST_MODE=false`; ligue o **Google primeiro** (ganha o histórico de
   90 dias na hora), depois a **Meta**. Reinicie o worker a cada mudança de env.

## 4. Meta

1. Em Configurações do Negócio, Usuários do sistema, crie (ou reaproveite) um system user e dê a
   ele o ativo WABA. Gere o token do app com **`whatsapp_business_management`** e
   **`whatsapp_business_manage_events`** (confirmado na doc da Conversions API for Business
   Messaging). Guarde em `META_CAPI_ACCESS_TOKEN`. Não use o `META_ADS_ACCESS_TOKEN` (é só `ads_read`).
2. Crie/associe o dataset ao WABA (passo único), no container da API, a partir de `backend/`:
   ```bash
   python -m scripts.conversoes.criar_dataset_meta
   ```
   Por baixo é `POST /{WABA_ID}/dataset`; a Meta devolve o ID existente se já houver um. Coloque o
   ID impresso em `META_CAPI_DATASET_ID`.
3. Pegue o código de teste em Events Manager, Test Events, e ponha em `META_CAPI_TEST_EVENT_CODE`.

Limites do produto (da spec): `event_time` no máximo 7 dias antes do envio (um evento fora da
janela derruba o request inteiro, por isso o sender confere de novo); a Meta não deduplica, a
dedup é nossa (`dedupe_key`/`event_id`); só eventos padrão (`LeadSubmitted` no repasse, `InitiateCheckout`,
`Purchase`; o clique não vai para a Meta e `QualifiedLead` não é usado).

## 5. Google

1. **Quatro ações de conversão** em Google Ads (conta `1861416291`), cada uma do tipo **"Importar
   de cliques"** (na API, `UPLOAD_CLICKS`; a doc da Data Manager API exige esse tipo). Nomes
   sugeridos: LEAD, QUALIFICADO, OPORTUNIDADE, VENDA. Venda com valor; as demais usam o valor
   estimado. Recomendação à Tati: deixar **qualificado como primária** e "Conversa iniciada" como
   secundária (hoje soma com o formulário e conta a mesma pessoa duas vezes).
2. **ID de cada ação.** Abra a ação em Metas, Conversões, e leia o ID numérico: na UI atual ele
   aparece como parâmetro `ctId=` da URL da página da ação. *Não confirmado em doc oficial nesta
   sessão: confira que o número bate fazendo um envio em modo teste (`validateOnly`), que rejeita ID
   inválido.* Preencha `GOOGLE_ADS_CONVERSION_ACTION_{LEAD,QUALIFIED,OPPORTUNITY,PURCHASE}`.
3. **Regerar o refresh token** com os dois escopos, pelo mesmo fluxo de
   `docs/setup/google-ads-conexao.md` (Passo 3, OAuth Playground com as credenciais do cliente
   OAuth do Passo 2). A diferença é o campo "Input your own scopes", que agora leva os dois,
   separados por espaço:
   ```
   https://www.googleapis.com/auth/adwords https://www.googleapis.com/auth/datamanager
   ```
   Antes, no projeto do Google Cloud, ative a **Data Manager API** na Biblioteca e inclua o escopo
   em "Data Access" (Acesso a dados). A doc classifica `datamanager` como escopo sensível: o app
   OAuth em "Testing" gera refresh token que expira em 7 dias; publique o app ("In production")
   para o token durar, e a verificação do Google pode ser pedida. Cole o resultado em
   `GOOGLE_ADS_REFRESH_TOKEN` e reinicie. O sync diário de spend (`adwords`) continua funcionando
   com o token novo, que cobre os dois escopos.
4. A Data Manager API não exige developer token (por isso vale mesmo após 15/06/2026).

## 6. Operação

| Status | Significado |
|---|---|
| `pendente` | Na fila. Também é onde ficam as linhas quando a plataforma está desligada ou aguardando retentativa (`next_attempt_at`). |
| `enviado` | Aceito pela API da plataforma (HTTP 200). No Google isso é **aceite do request**: o processamento é assíncrono e um clique que não casa (ou ação errada) só aparece depois, no diagnóstico da ação de conversão no Google Ads — `enviado` não garante conversão registrada. Envio em modo teste nunca vira `enviado` (ver seção 3). |
| `erro` | Erro permanente (4xx de validação), 6 falhas seguidas, **ou envio à Meta com desfecho desconhecido** (ver abaixo). Veja `last_error` e `last_response`. Limites (Meta 4/17/32/341/613), 5xx e rede **não** são permanentes: entram no backoff. |
| `fora_da_janela` | O clique ficou velho demais antes do envio (Meta 7 dias, Google 90) ou o evento passou da janela retroativa (`CONVERSIONS_BACKFILL_DAYS`). Não há o que fazer. |
| `ignorado` | Venda cancelada (`venda cancelada antes do envio`) ou apagada (`venda removida antes do envio`) antes do envio. |

Retentativas: 1 min, 5 min, 30 min, 2 h, 12 h; na 6ª falha vai para `erro`. Variável de ambiente
faltando também entra no backoff (não é permanente) — e, se for credencial da plataforma ou o ID
da ação de uma etapa do Google, a plataforma/etapa nem é processada (seção 2).

**Disjuntor de credencial.** Token inválido/revogado ou sem permissão (Google: HTTP 401 ou
falha do OAuth com `invalid_grant`/`invalid_client`; Meta: HTTP 401/403 ou códigos 190/102/10/200–299)
para o envio **àquela plataforma no resto do tick** e a linha que bateu no erro **não gasta
tentativa**: continua `pendente`, com `last_error` preenchido e `next_attempt_at` 30 min à frente —
e as demais linhas vencidas da plataforma também são empurradas 30 min de uma vez.
O log do worker mostra `[CONVERSOES] meta: erro de credencial (...) — plataforma parada neste
tick`. Troque o token e reinicie; a fila segue sozinha. A outra plataforma não é afetada: o sender
busca o lote de cada plataforma separado (até 100 cada), então uma plataforma travada não ocupa as
vagas da outra. No Google, o **403** do envio não dispara o disjuntor: pode ser uma ação/destino
específico sem acesso, então segue o backoff normal (gasta tentativa e acaba em `erro` se
persistir — confira o acesso da conta à ação e reenvie). O access
token do Google fica em cache por 50 min no processo (trocar o refresh token no `.env` invalida o
cache; um 401 também).

**Envio à Meta com desfecho desconhecido → `erro`, conferir antes de reenviar.** A Meta não
deduplica neste produto: reenviar um evento que já chegou duplica a conversão. Por isso:
- resposta que não chegou depois de o request sair (timeout de leitura/escrita, conexão caída no
  meio) vira `erro` com `last_error = "resposta da Meta não chegou — conferir no Gerenciador de
  Eventos antes de reenviar"`;
- linha retomada de um claim abandonado (worker morreu no meio do envio, ou o resultado não foi
  gravado depois de 3 tentativas) vira `erro` com `last_error = "envio interrompido — conferir no
  Gerenciador de Eventos antes de reenviar"`, sem chamar a Meta — inclusive em modo teste. Esse
  `erro` também aparece quando **só a resposta do claim se perdeu** (o banco gravou o `claimed_at`,
  mas o worker não recebeu a confirmação e nunca enviou): nesse caso o evento simplesmente não está
  no Gerenciador. O sistema não distingue os dois casos — por isso a conferência.
Nesses dois casos, procure o evento no Gerenciador de Eventos (dataset, aba Visão geral/Eventos,
pelo `event_id` da linha). Se **não** estiver lá, reenvie com o `update` abaixo; se estiver, deixe
como está. Falha de conexão (o request nem saiu) segue transitória. No Google tudo isso é
reenviado sozinho: ele deduplica pelo `transactionId` (= `event_id`).

**Aba "Conversões enviadas" (/trafego):** só admin. O endpoint `GET /api/conversions/ads` exige o
JWT de admin no próprio backend (`exigir_admin`, o mesmo das rotas de atribuição do /trafego); a
proxy do Next (`/api/traffic/conversoes`) repassa o token pelo `adminProxy`. Chamada direta ao
backend sem token → 401; token de quem não é admin → 403. Os contadores somam **todas** as linhas
do filtro; só a lista para em 1000 (a tela avisa que está truncada). `period` aceita `7d`, `30d`,
`90d`, `all`; data ou período inválido → 422. A seção "Conversões (Ads)" do Dashboard
(`GET /api/conversions/dashboard`) também exige o JWT de admin no backend, com a proxy pelo
`adminProxy`.

**Venda sem valor** (`sales.value` nulo) não é enfileirada: mandaria "venda de R$ 0" ao lance por
valor. Entra na varredura seguinte depois que o valor for preenchido (o log avisa). **Janela da
Meta:** o sender considera fora da janela o evento com mais de 7 dias **menos 1 h** (folga para
request lento). **Telefone:** celular sem o nono dígito (`wa_id` costuma vir assim) ganha o 9
antes do hash.

**Tokens fora de log.** Os clientes mandam o token da Meta no header `Authorization` (nunca na
URL), e o `setup_logging` põe os loggers `httpx`/`httpcore` em WARNING: o httpx logava em INFO a URL
completa, e o sync de investimento (`campaigns/meta_ads.py`) levava `access_token=` na query.
Logs antigos do worker podem ter o token do `META_ADS_ACCESS_TOKEN`: vale considerar trocá-lo.

Reenviar uma linha depois de corrigir a causa (credencial, ID de ação, etc. — e, na Meta, só
depois de conferir no Gerenciador de Eventos que o evento NÃO chegou):
```sql
update ad_conversions set status='pendente', attempts=0, next_attempt_at=now(), last_error=null
where id='...';
```
Linhas `fora_da_janela` não voltam a ser elegíveis.

**Desligar:** `CONVERSIONS_META_ENABLED=false` / `CONVERSIONS_GOOGLE_ENABLED=false` e reiniciar o
worker. A varredura continua enfileirando; nada sai. Venda cancelada depois de enviada não é
retraída nas plataformas (fora de escopo), fica só na aba.

## 7. Verificações pendentes (spec §12, antes do modo teste)

- **Meta:** se a meta "Maximizar o número de leads por mensagens" aparece para a conta e otimiza nos
  `LeadSubmitted` do repasse (≥10 eventos de lead ou compra em 30 dias). `QualifiedLead` não é usado.
  Se não aparecer, a Meta recebe os eventos para medição e otimiza por Purchase quando houver volume.
- **Google:** se a conta exige algum aceite/termo para a Data Manager API. A doc consultada só
  menciona ativar a API no projeto Cloud e o escopo sensível; qualquer aceite na conta Google Ads
  só aparece na prática, no primeiro envio `validateOnly`.
- **ID da ação (`ctId`):** ver seção 5, passo 2.
- **Versão do Graph e endpoint do dataset:** a doc de onboarding cita `v16.0`; o código usa
  `v25.0` por padrão (`META_CAPI_API_VERSION`). Confirme que o `criar_dataset_meta` responde na versão em uso.
