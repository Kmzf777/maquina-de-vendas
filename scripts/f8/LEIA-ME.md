# F8 — painel, Kanban e higiene (30/11/2026)

Branch `fix/crm-f8-painel-higiene`, a partir de `origin/master` `6f1317c9`. Decisões do Rafael:
`Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/DECISOES.md` (22, 44 a 50).
Plano, contagens e perguntas: `F8-PLANO-E-ENTREGA.md` na mesma pasta.

Nada aqui foi aplicado em produção. Cada passo abaixo espera o ok do Rafael para aquele passo.

## O que o deploy faz sozinho, e o que não faz

O push para `master` sobe backend e frontend. **Migration nenhuma é aplicada pelo deploy** e
nenhum script roda sozinho. O código novo aceita o banco antigo:

| Código | Sem a migration / sem ligar | Com |
|---|---|---|
| Painel (`dashboard/page.tsx`) | mostra o SLA útil de hoje e "Ganho" | tempo corrido, três estados, "Compraram" |
| Seletor de funil do Kanban | mostra todos os funis | esconde os que têm `archived_at` |
| Alertas (`alerts/auto_resolve.py`) | não roda (`ALERT_AUTO_RESOLVE` ausente) | fecha 1x por hora |
| Venda do Bling → Ganho | **passa a valer no deploy**, só para venda nova e recente | — |
| Orçamento → Proposta | **passa a valer no deploy**, para orçamento novo | — |
| Motivo de perda obrigatório | **passa a valer no deploy** | — |

## Ordem sugerida

1. **F2 antes** (card e segmento no repasse dos botões). Sem ela os itens 44 e 45 funcionam,
   mas acham menos cards (o lead dos botões não tem card).
2. Aplicar `supabase/migrations/20261201_f8_painel.sql` e
   `supabase/migrations/20261201_f8_pipelines_arquivado.sql` pelo psql do `supabase_db`,
   **como `supabase_admin`** (`psql -U supabase_admin`): a view `analytics.vw_funil_mes` é dele
   e, como `postgres`, a migration do painel falha na parte 5 e se desfaz inteira. As funções
   continuam do `postgres` (a migration troca de papel sozinha). Depois, recarregar o PostgREST
   (SIGUSR1). Antes disso, o ensaio da decisão T2: `ENSAIO-MIGRACOES-F8.sql`, na pasta da
   investigação (transação que termina em ROLLBACK).
3. Push do código.
4. Lotes, um por vez, cada um com a simulação guardada e mostrada antes. As contagens andam
   com o tempo: refazer a simulação no dia. Os de Python rodam pelo executor
   `scripts/f8/acerto.sh` (a imagem da API não leva `backend/scripts`):
   - `scripts/f8/acerto.sh f8_fechar_cards_de_quem_comprou` (cards → Ganho; venda que tenha kit
     degustação fica de fora, decisões G1 e E2);
   - `scripts/f8/arquivar_funis_importacao.sql` (2 funis fora do seletor);
   - `scripts/f8/acerto.sh f8_alertas_auto_resolver` e depois `ALERT_AUTO_RESOLVE=on` no
     `backend/.env` da VPS (chave posta só no serviço some no deploy seguinte);
   - `scripts/leads/mesclar_duplicados_telefone.py` (decisão P10: só os grupos de mesmo nome).
   - **Fora desta sequência:** `scripts/f8/arquivar_em_atencao.sql`. Pela decisão N9 ele só
     roda junto com a cadência nova.

## Desfazer

| O quê | Como |
|---|---|
| Migration do painel | `scripts/f8/rollback_20261201_painel.sql` |
| Coluna `archived_at` | `alter table pipelines drop column archived_at` |
| Lote de alertas | `update system_alerts set resolved=false, resolved_at=null where resolved_at='<instante do lote>'` |
| Arquivamento de "Em atenção" | `scripts/f8/desfazer_arquivar_em_atencao.sql` (devolve etapa, `stage` e data guardados pelo lote) |
| Fusão de duplicados | `backup-<data>.json` gravado pelo próprio script antes de aplicar |
| Código | `git revert` dos commits da branch |

## Banco de teste

Os testes SQL (`backend/tests/test_f8_painel_pg.py`) rodam num banco **vazio**, só com a estrutura
de produção, dentro do contêiner descartável que já existia na VPS (`crm-scratch-pg-7b143561`,
banco `f8`). Produção só foi lida (`pg_dump --schema-only`).

```bash
# recriar o banco f8 (na VPS)
P=$(docker ps -q -f name=supabase_db | head -1); S=crm-scratch-pg-7b143561
docker exec $P pg_dump -U postgres --schema-only -n public -n analytics > /tmp/schema_f8.sql
docker exec -i $S psql -U postgres -h localhost -X -c "drop database if exists f8" -c "create database f8"
docker exec -i $S psql -U postgres -h localhost -d f8 -X -c "create schema if not exists extensions" \
  -c "create extension if not exists pg_trgm with schema extensions" \
  -c "create extension if not exists unaccent with schema extensions"
docker exec -i $S psql -U postgres -h localhost -d f8 -X -v ON_ERROR_STOP=0 < /tmp/schema_f8.sql
# deixar o dono da view igual ao de produção, e aplicar as migrations como supabase_admin
docker exec -i $S psql -U postgres -h localhost -d f8 -X -c "alter view analytics.vw_funil_mes owner to supabase_admin"
# (47 erros esperados: schema auth ausente, OWNER TO supabase_admin, default privileges)

# aplicar as migrations e rodar (no Windows, da raiz do worktree)
F8_PSQL='ssh -i C:/Users/rafae/.ssh/agente_crm -o BatchMode=yes root@173.249.15.11 docker exec -i crm-scratch-pg-7b143561 psql -U postgres -h localhost -d f8' \
  python backend/tests/test_f8_painel_pg.py
```

Remover o banco: `docker exec -i crm-scratch-pg-7b143561 psql -U postgres -h localhost -c "drop database f8"`.

## Simulações só de leitura (rodadas em produção em 30/11/2026)

- `scripts/f8/simulacao_alertas.sql` — quantos alertas fechariam, por tipo e motivo.
- A lógica nova de `dashboard_kpis` e `dashboard_funnel_conversion` rodou como SELECT em
  `BEGIN READ ONLY … ROLLBACK` (sem criar objeto). Novembro: 280 repasses, 12 leads compraram
  (R$ 30.043); outubro: 17 (R$ 8.238). Bate com a auditoria.
- `scripts/leads/mesclar_duplicados_telefone.py` sem `--aplicar`, com o usuário `consulta_ro`
  (no Windows precisa de `PYTHONUTF8=1`).
