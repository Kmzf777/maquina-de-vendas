import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buildLeadSearchOrFilter } from "@/lib/search";
import { CONTACT_SEARCH_MIN_LEN } from "@/lib/contact-search";
import { normalizePhoneBR } from "@/lib/phone";
import { findLeadByPhoneVariants } from "@/lib/lead-phone-lookup";
import { resolverSegmentoFase } from "@/lib/segmento";
import { lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

/** Teto da busca `?q=`: o seletor mostra uma lista curta, não a base. */
const BUSCA_LIMITE_MAX = 30;
/** Colunas do seletor de lead (rótulo + pré-preenchimento do contato no Bling). */
const BUSCA_COLUNAS = "id, name, phone, email, cnpj, razao_social";

/** Telefone canônico (`normalizePhoneBR`) ou erro legível para o 422. */
function sanitizePhone(raw: unknown): { digits: string; error?: string } {
  const texto = typeof raw === "string" ? raw : "";
  const canonical = normalizePhoneBR(texto);
  if (!canonical) {
    const n = texto.replace(/\D/g, "").length;
    return { digits: "", error: `Telefone inválido: ${n} dígito(s). Use DDD + número (ex.: 34 99999-9999)` };
  }
  return { digits: canonical };
}

type ServiceSupabase = Awaited<ReturnType<typeof getServiceSupabase>>;

/** Lead como vai para o seletor de público: a linha inteira mais as tags. */
type LeadDoPublico = { id: string; created_at: string; last_msg_at: string | null } & Record<string, unknown>;

/**
 * Ordem da tela: última mensagem mais recente primeiro; quem nunca recebeu mensagem, no fim.
 * Feita em memória porque a leitura em páginas ordena por `id`: `last_msg_at` muda a cada
 * mensagem que chega, e ordenar a leitura por ele faria lead trocar de página no meio.
 */
function ordenarPorUltimaMensagem<T extends LeadDoPublico>(leads: T[]): T[] {
  const instante = (l: T) => (l.last_msg_at ? Date.parse(l.last_msg_at) : Number.NEGATIVE_INFINITY);
  return [...leads].sort((a, b) => instante(b) - instante(a) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

/** Todos os leads (com tags) do intervalo de datas, lidos em páginas. */
async function lerLeadsDoPublico(
  supabase: ServiceSupabase,
  createdAfter: string | null,
  createdBefore: string | null,
): Promise<LeadDoPublico[]> {
  const leads = await lerEmPaginas<LeadDoPublico>(
    () => {
      let q = supabase
        .from("leads")
        .select("*, lead_tags(tag_id, tags(*))")
        .order("id", { ascending: true });
      if (createdAfter) q = q.gte("created_at", createdAfter);
      if (createdBefore) q = q.lte("created_at", createdBefore);
      return q;
    },
    { rotulo: "leads do público", chave: (l) => l.id },
  );
  return ordenarPorUltimaMensagem(leads);
}

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const pipelineId = searchParams.get("pipeline_id");
  const stageId = searchParams.get("stage_id");
  const dealCategory = searchParams.get("deal_category");
  const noDeal = searchParams.get("no_deal") === "true";
  const createdAfter = searchParams.get("created_after");
  const createdBefore = searchParams.get("created_before");

  try {
    const supabase = await getServiceSupabase();

    // Busca do seletor de lead dos painéis de venda/orçamento. Na tabela de
    // LEADS, não em conversas: lead sem conversa (`bling-*`, importado, lista
    // fria) também é cliente. Mesmo escopo do GET sem `q` (todo usuário
    // autenticado vê a base inteira — o `proxy.ts` barra o resto); a busca só
    // filtra (mesma regra da busca de contatos) e limita.
    if (searchParams.has("q")) {
      const termo = (searchParams.get("q") ?? "").trim();
      const orFilter =
        termo.length >= CONTACT_SEARCH_MIN_LEN ? buildLeadSearchOrFilter(termo) : null;
      if (!orFilter) return NextResponse.json([]);
      const pedido = Number.parseInt(searchParams.get("limit") ?? "", 10);
      const limite =
        Number.isFinite(pedido) && pedido > 0 ? Math.min(pedido, BUSCA_LIMITE_MAX) : BUSCA_LIMITE_MAX;

      const { data, error } = await supabase
        .from("leads")
        .select(BUSCA_COLUNAS)
        .or(orFilter)
        .order("last_msg_at", { ascending: false, nullsFirst: false })
        .limit(limite);
      if (error) {
        console.error("[leads] search query failed:", error);
        return NextResponse.json({ error: `leads: ${error.message}` }, { status: 500 });
      }
      return NextResponse.json(data ?? []);
    }

    // Daqui para baixo é o público do disparo (`create-broadcast-modal`): a lista devolvida é
    // tratada como "todo mundo que casa com o filtro". Tudo lido em páginas (`lerEmPaginas`),
    // porque o PostgREST corta a resposta em 1.000 linhas sem avisar; erro em qualquer página
    // vira 500, nunca lista pela metade.
    if (pipelineId || stageId || dealCategory || noDeal) {
      if (noDeal) {
        // Os dois lados inteiros e o cruzamento em memória. Antes a exclusão ia num
        // `not in (...)` montado com a 1ª página de cards (1.000 de ~6 mil): lead COM card
        // entrava no público. Com todos os ids a URL não caberia.
        const [todos, comCard] = await Promise.all([
          lerLeadsDoPublico(supabase, createdAfter, createdBefore),
          lerEmPaginas<{ id: string; lead_id: string | null }>(
            () => supabase.from("deals").select("id, lead_id").order("id", { ascending: true }),
            { rotulo: "cards (filtro sem card)", chave: (d) => d.id },
          ),
        ]);
        const idsComCard = new Set(comCard.map((d) => d.lead_id));
        return NextResponse.json(todos.filter((l) => !idsComCard.has(l.id)));
      }

      // Cards com o lead embutido (evita `.in()` gigante na URL), em páginas.
      const dealRows = await lerEmPaginas<{ id: string; leads: LeadDoPublico | null }>(
        () => {
          let dealQuery = supabase
            .from("deals")
            .select("id, leads(*, lead_tags(tag_id, tags(*)))")
            .order("id", { ascending: true });
          if (pipelineId) dealQuery = dealQuery.eq("pipeline_id", pipelineId);
          if (stageId) dealQuery = dealQuery.eq("stage_id", stageId);
          if (dealCategory) dealQuery = dealQuery.eq("category", dealCategory);
          return dealQuery;
        },
        { rotulo: "cards do público", chave: (d) => d.id },
      );

      // Um lead pode ter mais de um card no mesmo funil: entra uma vez.
      const seen = new Set<string>();
      let leads: LeadDoPublico[] = [];
      for (const d of dealRows) {
        const l = d.leads;
        if (!l || seen.has(l.id)) continue;
        seen.add(l.id);
        leads.push(l);
      }

      // Filtro de data em memória (é de `leads.created_at`, a consulta é em `deals`).
      if (createdAfter) leads = leads.filter((l) => l.created_at >= createdAfter);
      if (createdBefore) leads = leads.filter((l) => l.created_at <= createdBefore);

      return NextResponse.json(ordenarPorUltimaMensagem(leads));
    }

    // Sem filtro de card: a base de leads (com o filtro de data, se houver).
    return NextResponse.json(await lerLeadsDoPublico(supabase, createdAfter, createdBefore));
  } catch (err) {
    if (err instanceof LeituraIncompletaError) {
      console.error("[leads] público não lido por inteiro:", err.message);
      return NextResponse.json({ error: err.message }, { status: 500 });
    }
    console.error("[leads] unhandled exception:", err);
    return NextResponse.json(
      { error: `Erro interno: ${err instanceof Error ? err.message : String(err)}` },
      { status: 500 }
    );
  }
}

export async function POST(request: NextRequest) {
  const supabase = await getServiceSupabase();
  const body = await request.json();

  const { digits: phoneDigits, error: phoneError } = sanitizePhone(body.phone);
  if (phoneError) {
    return NextResponse.json({ error: phoneError }, { status: 422 });
  }

  // b67f1c6b: `stage` é só fase. O kanban de qualificação manda o segmento em `stage`
  // (vira segmento + fase qualificando); sem stage, o lead nasce em triagem.
  const faseSeg = resolverSegmentoFase({ stage: body.stage || "triagem" });
  if (!faseSeg.ok) {
    return NextResponse.json({ error: faseSeg.erro }, { status: 422 });
  }

  // Acha o lead mesmo gravado em formato antigo (sem 9 / sem 55).
  let existing;
  try {
    existing = await findLeadByPhoneVariants(supabase, phoneDigits);
  } catch (err) {
    return NextResponse.json({ error: err instanceof Error ? err.message : String(err) }, { status: 500 });
  }
  if (existing) {
    return NextResponse.json(
      { error: `Lead com este telefone já existe: ${existing.name || existing.phone}`, lead: existing },
      { status: 409 },
    );
  }

  const { data, error } = await supabase
    .from("leads")
    .insert({
      phone: phoneDigits,
      name: body.name || null,
      email: body.email || null,
      instagram: body.instagram || null,
      company: body.company || null,
      cnpj: body.cnpj || null,
      ...faseSeg.campos,
      channel: body.channel || "manual",
      human_control: body.human_control === true,
      status: "active",
      // cadastrado na tela: não é lead de marketing (D1) nem ganha entrada "Orgânico"
      origem_cadastro: "manual",
    })
    .select()
    .single();

  if (error) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }

  return NextResponse.json(data, { status: 201 });
}
