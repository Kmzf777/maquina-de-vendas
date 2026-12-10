-- supabase/migrations/20261208_representantes.sql
--
-- Cadastros do formulário "Seja nosso representante" do site (Shopify, tema Canastra M5).
-- Grava: backend/app/representantes (POST /api/webhooks/representante, público).
-- Lê: aba /representantes do CRM, só admin (frontend/src/app/api/admin/representantes).
--
-- SÓ ACRESCENTA: uma tabela nova. Não altera tabela existente e não toca em dado.
-- Desfazer: scripts/representantes/rollback_20261208_representantes.sql.
--
-- Ninguém além do servidor lê ou grava (RLS ligada, sem política; service_role só).

begin;

set local lock_timeout = '5s';

create table if not exists public.representantes (
  id                    uuid primary key default gen_random_uuid(),
  nome                  text not null check (char_length(nome) between 1 and 120),
  -- Só dígitos, DDD + número, sem o 55 (o botão do CRM põe o 55 no link do WhatsApp Web).
  whatsapp              text not null check (whatsapp ~ '^[1-9][0-9]{9,10}$'),
  email                 text check (char_length(email) <= 200),
  atende_cafeterias     boolean not null default false,
  atende_emporios       boolean not null default false,
  atende_supermercados  boolean not null default false,
  atende_outros         boolean not null default false,
  outros_pontos         text check (char_length(outros_pontos) <= 300),
  marcas_que_vende      text check (marcas_que_vende in ('1', '2 a 5', 'mais de 5')),
  vende_por_mes         text check (vende_por_mes in ('até R$ 5 mil', 'R$ 5 a 10 mil',
                                                      'R$ 10 a 20 mil', 'mais de R$ 20 mil')),
  origem                text not null default 'site' check (char_length(origem) <= 100),
  criado_em             timestamptz not null default now()
);

comment on table public.representantes is
  'Cadastros do formulário "Seja nosso representante" do site. Grava: backend/app/representantes. Painel: /representantes (só admin).';

create index if not exists representantes_criado_em_idx
  on public.representantes (criado_em desc);

alter table public.representantes enable row level security;

commit;

notify pgrst, 'reload schema';
