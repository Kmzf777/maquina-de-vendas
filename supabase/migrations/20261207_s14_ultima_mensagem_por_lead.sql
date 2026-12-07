-- supabase/migrations/20261207_s14_ultima_mensagem_por_lead.sql
--
-- S14 (decisão H12 do Rafael, 07/12/2026): teto de 1.000 linhas do PostgREST.
--
-- A tela de qualificação mostra, em cada card, a prévia da última mensagem do lead. Ela pedia
-- "5 mensagens por lead" num pedido só (`.limit(leads × 5)`), com todos os ids na URL; o servidor
-- devolve 1.000 mensagens no total, e lead ficava sem prévia.
--
-- Esta função devolve UMA linha por lead: a última mensagem que não é de sistema. O frontend
-- (`frontend/src/lib/ultima-mensagem.ts`) chama em lotes de 500 leads, então a resposta nunca
-- chega ao teto.
--
-- Só cria uma função de leitura: não escreve em dado e não trava tabela.
-- SECURITY INVOKER (padrão): vale a RLS de `messages` de quem chama (`messages_select_scope`);
-- o usuário vê pela função exatamente o que já vê pela tabela.
-- `content` vem cortado em 300 caracteres: é prévia de card, não a mensagem.
-- Usa o índice `idx_messages_lead_id`.
-- Desfazer: scripts/s14/rollback_20261207_s14_ultima_mensagem_por_lead.sql
--
-- Aplicar como supabase_admin (igual à 20261207_h1b_taxa_repasse.sql).

begin;

create or replace function public.ultima_mensagem_por_lead(p_lead_ids uuid[])
returns table (
  lead_id    uuid,
  content    text,
  role       text,
  created_at timestamptz
)
language sql
stable
set search_path = public
as $$
  select l.id, left(m.content, 300), m.role, m.created_at
  from (select distinct unnest(p_lead_ids) as id) l
  cross join lateral (
    select mm.content, mm.role, mm.created_at
    from public.messages mm
    where mm.lead_id = l.id
      and mm.role <> 'system'
    order by mm.created_at desc, mm.id desc
    limit 1
  ) m;
$$;

comment on function public.ultima_mensagem_por_lead(uuid[]) is
  'Última mensagem (sem as de sistema) de cada lead pedido, uma linha por lead, texto cortado em 300 caracteres. Só leitura; vale a RLS de messages de quem chama. Usada pela prévia dos cards da qualificação (frontend/src/lib/ultima-mensagem.ts).';

-- O navegador chama direto (usuário logado), com a RLS de `messages`. Anônimo não chama.
revoke all on function public.ultima_mensagem_por_lead(uuid[]) from public;
revoke all on function public.ultima_mensagem_por_lead(uuid[]) from anon;
grant execute on function public.ultima_mensagem_por_lead(uuid[]) to authenticated, service_role;

commit;

notify pgrst, 'reload schema';
