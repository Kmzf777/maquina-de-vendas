-- S12 — aviso de tela inteira "João, leia" (decisões H5 e H27 a H31 do Rafael, 07/12/2026).
--
-- Uma linha por coisa que o vendedor tem de definir (segmento de um cliente, kit ou pedido,
-- para onde vai um card, se dois cadastros são a mesma pessoa…). O CRM mostra uma por tela;
-- o toque grava a resposta aqui e a pendência some para sempre.
--
-- Só acréscimo: uma tabela nova, nada existente é alterado. Idempotente (pode rodar duas vezes).
-- Aplicar como supabase_admin, e só com o ok do Rafael para este passo.
-- A carga das linhas é outro passo (backend/scripts/s12_carregar_pendencias.py), com simulação.
-- Desfazer: bloco comentado no fim.

begin;
set local lock_timeout = '5s';

create table if not exists public.pendencias_vendedor (
  id               uuid primary key default gen_random_uuid(),
  -- Dono: o vendedor que vê a tela. É o mesmo id do login dele.
  vendedor_id      uuid not null references public.vendedores(id),
  tipo             text not null,
  lead_id          uuid not null references public.leads(id) on delete cascade,
  -- O que a resposta altera: o lead, a venda (sales.id) ou o card (deals.id). Sem FK de
  -- propósito: aponta para tabelas diferentes conforme o tipo; quem some caduca na leitura.
  alvo_id          uuid not null,
  -- Só em 'mesma_pessoa': o cadastro repetido.
  outro_lead_id    uuid,
  -- Pronto para a tela: o que comprou, o palpite do sistema, o segmento na hora da carga.
  contexto         jsonb not null default '{}'::jsonb,
  -- Receita do cliente desde julho: quem vale mais aparece primeiro.
  valor_ordem      numeric not null default 0,
  estado           text not null default 'aberta',
  resposta         text,
  respondida_por   uuid,
  respondida_em    timestamptz,
  -- Só em 'nao_sei': quando volta para a fila (7 dias depois).
  volta_em         timestamptz,
  -- Valor de antes de cada gravação feita pelo toque: é o que o desfazer devolve.
  antes            jsonb,
  -- Rótulo da carga que criou a linha (para simular, conferir e desfazer por lote).
  lote             text not null,
  criado_em        timestamptz not null default now(),
  atualizado_em    timestamptz not null default now(),
  constraint pendencias_vendedor_tipo_chk check (tipo in (
    'segmento', 'venda', 'ja_chamado', 'mesma_pessoa', 'motivo_perda', 'confirma_optout')),
  constraint pendencias_vendedor_estado_chk check (estado in (
    'aberta', 'resolvida', 'nao_sei', 'caducou')),
  -- Resolvida ou "não sei" sempre tem resposta, quem e quando.
  constraint pendencias_vendedor_resposta_chk check (
    estado not in ('resolvida', 'nao_sei')
    or (resposta is not null and respondida_por is not null and respondida_em is not null)),
  constraint pendencias_vendedor_volta_chk check (estado <> 'nao_sei' or volta_em is not null),
  -- Uma pendência por alvo e tipo: carregar duas vezes não duplica.
  constraint pendencias_vendedor_alvo_uq unique (tipo, alvo_id)
);

comment on table public.pendencias_vendedor is
  'S12: definições pendentes do vendedor, mostradas uma por tela no aviso "João, leia".';

-- A fila do vendedor: abertas e "não sei" vencidos, maior valor primeiro.
create index if not exists pendencias_vendedor_fila_idx
  on public.pendencias_vendedor (vendedor_id, estado, valor_ordem desc);
create index if not exists pendencias_vendedor_lead_idx
  on public.pendencias_vendedor (lead_id);
create index if not exists pendencias_vendedor_lote_idx
  on public.pendencias_vendedor (lote);

-- Só o servidor (service_role) lê e grava; a tela nunca fala direto com a tabela.
alter table public.pendencias_vendedor enable row level security;
revoke all on public.pendencias_vendedor from anon, authenticated;

-- Leitura para conferência (role de consulta, se existir neste banco).
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'consulta_ro') then
    grant select on public.pendencias_vendedor to consulta_ro;
    -- Com RLS ligado, sem política a role de consulta leria zero linhas.
    drop policy if exists pendencias_vendedor_consulta_ro on public.pendencias_vendedor;
    create policy pendencias_vendedor_consulta_ro on public.pendencias_vendedor
      for select to consulta_ro using (true);
  end if;
end $$;

commit;

-- DESFAZER (só se a tabela ainda não tiver resposta que importe; exporte antes):
-- begin;
--   drop table if exists public.pendencias_vendedor;
-- commit;
