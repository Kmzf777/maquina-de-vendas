/**
 * /api/broadcasts/[id]/trava-48h — trava 1 da H117 (16/12/2026).
 *
 * H117, palavras do Rafael: "9 A 10 A 11 A e opção de enviar mesmo assim". No máximo 1
 * mensagem de marketing por lead a cada 48 h. Quem recebeu toque automático do João (job
 * `joao_*` enviado, sem o de mover) nas últimas 48 h SAI do disparo: quem garante é o worker
 * (CAMADA 2.3, no servidor). Esta rota só MOSTRA quem sai (GET) e faz o "enviar mesmo assim"
 * (POST): marca `liberado_trava_48h = true` nas linhas pendentes desses leads, e o worker
 * deixa passar.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));

import { GET, POST } from "./route";
import { getServiceSupabase } from "@/lib/supabase/api";
import { postgrestFalso, type OpcoesDoFalso } from "@/lib/testes/postgrest-falso";

type Linha = Record<string, unknown>;
type Sai = { lead_id: string; nome: string | null; telefone: string; ultimo_toque_em: string; template: string | null };

const horasAtras = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();

function base() {
  const leads: Linha[] = [
    { id: "ana", phone: "5534990000001", name: "Ana" },
    { id: "bia", phone: "5534990000002", name: "Bia" },
    { id: "caio", phone: "5534990000003", name: "Caio" },
    { id: "davi", phone: "5534990000004", name: "Davi" },
    { id: "edu", phone: "5534990000005", name: "Edu" },
  ];
  const broadcast_leads: Linha[] = [
    { id: "bl-ana", broadcast_id: "natal", lead_id: "ana", status: "pending", liberado_trava_48h: false },
    { id: "bl-bia", broadcast_id: "natal", lead_id: "bia", status: "pending", liberado_trava_48h: false },
    { id: "bl-caio", broadcast_id: "natal", lead_id: "caio", status: "pending", liberado_trava_48h: false },
    { id: "bl-davi", broadcast_id: "natal", lead_id: "davi", status: "pending", liberado_trava_48h: false },
    { id: "bl-edu", broadcast_id: "natal", lead_id: "edu", status: "sent", liberado_trava_48h: false },
    { id: "bl-ana-outro", broadcast_id: "outro", lead_id: "ana", status: "pending", liberado_trava_48h: false },
  ];
  const follow_up_jobs: Linha[] = [
    // Ana: toque do João ontem → sai
    { id: "j1", lead_id: "ana", job_type: "joao_novo", status: "sent", sent_at: horasAtras(20), metadata: { template_name: "joao_novo_atacado_1" } },
    // Bia: toque há 3 dias → fica
    { id: "j2", lead_id: "bia", job_type: "joao_em_conversa", status: "sent", sent_at: horasAtras(72), metadata: {} },
    // Caio: só o job de MOVER ontem (não manda mensagem) → fica
    { id: "j3", lead_id: "caio", job_type: "joao_novo", status: "sent", sent_at: horasAtras(10), metadata: { acao: "mover_etapa" } },
    // Davi: follow-up da Valéria (não é do João) e toque do João ainda pendente → fica
    { id: "j4", lead_id: "davi", job_type: "standard", status: "sent", sent_at: horasAtras(5), metadata: {} },
    { id: "j5", lead_id: "davi", job_type: "joao_novo", status: "pending", sent_at: null, metadata: {} },
    // Edu já recebeu este disparo: não está pendente, não aparece
    { id: "j6", lead_id: "edu", job_type: "joao_novo", status: "sent", sent_at: horasAtras(2), metadata: {} },
  ];
  return { leads, broadcast_leads, follow_up_jobs };
}

function instalar(tabelas: Record<string, Linha[]>, opcoes?: OpcoesDoFalso) {
  const falso = postgrestFalso(tabelas, opcoes);
  vi.mocked(getServiceSupabase).mockResolvedValue(falso.cliente as never);
  return falso;
}

const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const ler = (id: string) => GET(new NextRequest(`http://localhost/api/broadcasts/${id}/trava-48h`), ctx(id));
const liberar = (id: string) =>
  POST(new NextRequest(`http://localhost/api/broadcasts/${id}/trava-48h`, { method: "POST" }), ctx(id));

afterEach(() => vi.clearAllMocks());

describe("GET /api/broadcasts/[id]/trava-48h", () => {
  it("mostra só quem tem toque do João enviado nas últimas 48 h, com nome e último toque", async () => {
    instalar(base());
    const res = await ler("natal");
    expect(res.status).toBe(200);
    const { saem }: { saem: Sai[] } = await res.json();
    expect(saem.map((s) => s.lead_id)).toEqual(["ana"]);
    expect(saem[0].nome).toBe("Ana");
    expect(saem[0].telefone).toBe("5534990000001");
    expect(saem[0].template).toBe("joao_novo_atacado_1");
    expect(Date.parse(saem[0].ultimo_toque_em)).toBeGreaterThan(Date.now() - 21 * 3_600_000);
  });

  it("quem já foi liberado não aparece de novo", async () => {
    const b = base();
    (b.broadcast_leads[0] as Linha).liberado_trava_48h = true;
    instalar(b);
    const { saem } = await (await ler("natal")).json();
    expect(saem).toEqual([]);
  });

  it("erro de leitura vira 500: a tela não pode dizer que ninguém sai sem ter olhado", async () => {
    instalar(base(), {
      interceptar: (p) => (p.tabela === "follow_up_jobs" ? { data: null, error: { message: "timeout" } } : undefined),
    });
    expect((await ler("natal")).status).toBe(500);
  });
});

describe("POST /api/broadcasts/[id]/trava-48h (enviar mesmo assim)", () => {
  it("libera todos os que saem, só neste disparo e só nas linhas pendentes", async () => {
    const b = base();
    instalar(b);   // o falso aplica o update nas próprias linhas de `b`
    const res = await liberar("natal");
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ liberados: 1 });

    const porId = Object.fromEntries(b.broadcast_leads.map((l) => [l.id, l]));
    expect(porId["bl-ana"].liberado_trava_48h).toBe(true);
    expect(porId["bl-ana-outro"].liberado_trava_48h).toBe(false);
    expect(porId["bl-bia"].liberado_trava_48h).toBe(false);

    const depois = await (await ler("natal")).json();
    expect(depois.saem).toEqual([]);
  });

  it("sem ninguém para liberar responde 0 sem escrever", async () => {
    const b = base();
    b.follow_up_jobs = [];
    instalar(b);
    expect(await (await liberar("natal")).json()).toEqual({ liberados: 0 });
  });
});
