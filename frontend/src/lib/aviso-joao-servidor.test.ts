import { describe, expect, it, vi } from "vitest";
import { MARCA_DESFAZER } from "./aviso-joao";
import { desfazer, lerFila, responder, resumoAdmin, type SegmentoNoBackend } from "./aviso-joao-servidor";

/**
 * Servidor do aviso "João, leia" (S12). Banco falso em memória: aplica `eq`, `in`, `neq`,
 * `is`, `order`, `range`, `limit` de verdade, para o teste provar o que vai e o que não vai
 * ao banco (inclusive que nada fora da pendência é gravado nas telas que só guardam resposta).
 */

type Linha = Record<string, unknown>;
type Banco = Record<string, Linha[]>;

function bancoFalso(banco: Banco) {
  const escritas: { tabela: string; tipo: "update" | "insert"; valores: Linha; filtros: string }[] = [];
  function from(tabela: string) {
    const filtros: ((l: Linha) => boolean)[] = [];
    const descr: string[] = [];
    const ordem: { col: string; asc: boolean }[] = [];
    let faixa: [number, number] | null = null;
    let limite: number | null = null;
    let atualizar: Linha | null = null;
    let devolverUm: "single" | "maybe" | null = null;
    const linhas = () => (banco[tabela] ??= []);
    const exec = () => {
      let rs = linhas().filter((l) => filtros.every((f) => f(l)));
      if (atualizar) {
        for (const l of rs) Object.assign(l, atualizar);
        escritas.push({ tabela, tipo: "update", valores: atualizar, filtros: descr.join(" ") });
        rs = rs.map((l) => ({ ...l }));
      } else {
        rs = rs.map((l) => ({ ...l }));
      }
      for (const o of [...ordem].reverse()) {
        rs.sort((a, b) => {
          const x = a[o.col] as never, y = b[o.col] as never;
          if (x === y) return 0;
          return (x > y ? 1 : -1) * (o.asc ? 1 : -1);
        });
      }
      if (faixa) rs = rs.slice(faixa[0], faixa[1] + 1);
      if (limite !== null) rs = rs.slice(0, limite);
      if (devolverUm === "single") return { data: rs[0] ?? null, error: rs[0] ? null : { message: "0 linhas" } };
      if (devolverUm === "maybe") return { data: rs[0] ?? null, error: null };
      return { data: rs, error: null };
    };
    const q: Record<string, unknown> = {
      select: () => q,
      eq: (c: string, v: unknown) => { filtros.push((l) => l[c] === v); descr.push(`${c}=${String(v)}`); return q; },
      neq: (c: string, v: unknown) => { filtros.push((l) => l[c] !== v); return q; },
      is: (c: string, v: unknown) => { filtros.push((l) => (l[c] ?? null) === v); return q; },
      in: (c: string, vs: unknown[]) => { filtros.push((l) => vs.includes(l[c])); descr.push(`${c} in [${vs.join(",")}]`); return q; },
      order: (col: string, o?: { ascending?: boolean }) => { ordem.push({ col, asc: o?.ascending !== false }); return q; },
      range: (a: number, b: number) => { faixa = [a, b]; return q; },
      limit: (n: number) => { limite = n; return q; },
      update: (v: Linha) => { atualizar = v; return q; },
      single: () => { devolverUm = "single"; return q; },
      maybeSingle: () => { devolverUm = "maybe"; return q; },
      then: (ok: (v: unknown) => unknown, erro?: (e: unknown) => unknown) => Promise.resolve(exec()).then(ok, erro),
    };
    return q;
  }
  return { sb: { from } as never, escritas, banco };
}

const JOAO = "1c3c78ed-0000-4000-8000-000000000001";
const RAFAEL = "39032499-0000-4000-8000-000000000002";
const AGORA = new Date("2026-12-07T13:00:00Z");
const P_ATACADO = "pipe-atacado";
const P_PL = "pipe-pl";
const P_REP = "pipe-rep-atacado";

function pend(extra: Linha): Linha {
  return {
    id: "p1", vendedor_id: JOAO, tipo: "segmento", lead_id: "L1", alvo_id: "L1", outro_lead_id: null,
    contexto: { primeiro_nome: "José", linhas: ["4 pedidos"], segmento_na_carga: "consumo" },
    valor_ordem: 100, estado: "aberta", resposta: null, respondida_por: null, respondida_em: null,
    volta_em: null, antes: null, lote: "s12-1", criado_em: "2026-12-07T03:00:00Z",
    ...extra,
  };
}

function base(extra: Partial<Banco> = {}): Banco {
  return {
    pendencias_vendedor: [],
    leads: [
      { id: "L1", segmento: "consumo", segmento_fonte: null, segmento_por: null, segmento_em: null, opt_out: true },
      { id: "L2", segmento: null, segmento_fonte: null, segmento_por: null, segmento_em: null, opt_out: false },
    ],
    sales: [{ id: "S1", lead_id: "L2", tipo: null, tipo_fonte: null, status: "registrada" }],
    pipelines: [
      { id: P_ATACADO, name: "João - Atacado" },
      { id: P_PL, name: "João - Private Label" },
      { id: P_REP, name: "João - Reposição Atacado" },
    ],
    pipeline_stages: [
      { id: "st-a-resp", pipeline_id: P_ATACADO, key: "respondeu" },
      { id: "st-pl-resp", pipeline_id: P_PL, key: "respondeu" },
      { id: "st-rep-cham", pipeline_id: P_REP, key: "chamado_reposicao" },
      { id: "st-rep-perd", pipeline_id: P_REP, key: "fechado_perdido" },
      { id: "st-a-perd", pipeline_id: P_ATACADO, key: "fechado_perdido" },
    ],
    deals: [
      {
        id: "D1", lead_id: "L2", pipeline_id: P_REP, stage_id: "st-rep-cham", stage: "chamado_reposicao",
        category: null, entered_stage_at: "2026-07-01T00:00:00Z", closed_at: "2026-06-18T00:00:00Z",
        lost_reason: null, lost_reason_code: null, updated_at: "2026-07-01T00:00:00Z",
      },
      {
        id: "D2", lead_id: "L1", pipeline_id: P_ATACADO, stage_id: "st-a-perd", stage: "fechado_perdido",
        category: "atacado", entered_stage_at: "2026-10-01T00:00:00Z", closed_at: "2026-10-01T00:00:00Z",
        lost_reason: null, lost_reason_code: null, updated_at: "2026-10-01T00:00:00Z",
      },
    ],
    ...extra,
  };
}

const backendOk = (): SegmentoNoBackend => vi.fn(async () => ({ ok: true as const }));

describe("lerFila", () => {
  it("devolve só as do dono, maior valor primeiro, com o total", async () => {
    const { sb } = bancoFalso(base({
      pendencias_vendedor: [
        pend({ id: "a", valor_ordem: 10 }),
        pend({ id: "b", valor_ordem: 43748 }),
        pend({ id: "c", vendedor_id: "outro" }),
      ],
    }));
    const r = await lerFila(sb, { userId: JOAO, agora: AGORA });
    expect(r.total).toBe(2);
    expect(r.itens.map((i) => i.id)).toEqual(["b", "a"]);
    expect(r.itens[0]).toMatchObject({ tipo: "segmento", lead_id: "L1", contexto: { primeiro_nome: "José" } });
  });

  it("marca como caducou a que já foi resolvida por fora e não a mostra", async () => {
    const b = base({
      pendencias_vendedor: [
        pend({ id: "seg", valor_ordem: 900 }),
        pend({ id: "ven", tipo: "venda", lead_id: "L2", alvo_id: "S1", valor_ordem: 50, contexto: { primeiro_nome: "Ana", linhas: [] } }),
      ],
    });
    (b.leads[0] as Linha).segmento = "private_label"; // acerto da Praça da Moça corrigiu
    (b.leads[0] as Linha).segmento_fonte = "automatico";
    const { sb, banco } = bancoFalso(b);
    const r = await lerFila(sb, { userId: JOAO, agora: AGORA });
    expect(r.itens.map((i) => i.id)).toEqual(["ven"]);
    expect(r.total).toBe(1);
    expect(banco.pendencias_vendedor.find((x) => x.id === "seg")?.estado).toBe("caducou");
  });

  it("'não sei' vencido volta; no prazo, não", async () => {
    const { sb } = bancoFalso(base({
      pendencias_vendedor: [
        pend({ id: "cedo", estado: "nao_sei", volta_em: "2026-12-10T00:00:00Z", resposta: "nao_sei", respondida_por: JOAO, respondida_em: "2026-12-03T00:00:00Z" }),
        pend({ id: "ja", estado: "nao_sei", volta_em: "2026-12-07T00:00:00Z", resposta: "nao_sei", respondida_por: JOAO, respondida_em: "2026-11-30T00:00:00Z" }),
      ],
    }));
    const r = await lerFila(sb, { userId: JOAO, agora: AGORA });
    expect(r.itens.map((i) => i.id)).toEqual(["ja"]);
  });

  it("não manda ao navegador o valor de antes nem a resposta de outros", async () => {
    const { sb } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    const r = await lerFila(sb, { userId: JOAO, agora: AGORA });
    expect(Object.keys(r.itens[0]).sort()).toEqual(["alvo_id", "contexto", "id", "lead_id", "outro_lead_id", "tipo"]);
  });
});

describe("responder", () => {
  it("segmento: chama o serviço da S5 com o e-mail de quem tocou e grava quem, quando e o antes", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    const back = backendOk();
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "private_label", agora: AGORA, segmentoNoBackend: back });
    expect(r.status).toBe(200);
    expect(back).toHaveBeenCalledWith("L1", "private_label", "joao@x");
    const p = banco.pendencias_vendedor[0];
    expect(p).toMatchObject({ estado: "resolvida", resposta: "private_label", respondida_por: JOAO, respondida_em: AGORA.toISOString() });
    expect((p.antes as Linha).lead).toMatchObject({ segmento: "consumo", segmento_fonte: null });
    // Os cards do cliente vão no antes: o serviço da S5 pode mudá-los de funil.
    expect(((p.antes as Linha).cards as Linha[]).map((c) => c.id)).toEqual(["D2"]);
  });

  it("venda: grava o tipo como correção do vendedor", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({ tipo: "venda", lead_id: "L2", alvo_id: "S1" })] }));
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "kit", agora: AGORA, segmentoNoBackend: backendOk() });
    expect(r.status).toBe(200);
    expect(banco.sales[0]).toMatchObject({ tipo: "kit", tipo_fonte: "vendedor" });
  });

  it("'não é venda real', 'mesma pessoa' e 'pediu para parar' só gravam a pendência", async () => {
    for (const [tipo, resposta, alvo] of [["venda", "nao_e_venda", "S1"], ["mesma_pessoa", "sim", "L1"], ["confirma_optout", "nao", "L1"]] as const) {
      const b = base({ pendencias_vendedor: [pend({ tipo, alvo_id: alvo, outro_lead_id: tipo === "mesma_pessoa" ? "L2" : null, lead_id: alvo === "S1" ? "L2" : "L1" })] });
      const { sb, escritas } = bancoFalso(b);
      const back = backendOk();
      const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta, agora: AGORA, segmentoNoBackend: back });
      expect(r.status).toBe(200);
      expect(back).not.toHaveBeenCalled();
      expect(escritas.every((e) => e.tabela === "pendencias_vendedor")).toBe(true);
    }
  });

  it("já chamado → retomar no atacado: segmento e card em 'João - Atacado / respondeu', reaberto", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({ tipo: "ja_chamado", lead_id: "L2", alvo_id: "D1" })] }));
    const back = backendOk();
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "retomar_atacado", agora: AGORA, segmentoNoBackend: back });
    expect(r.status).toBe(200);
    expect(back).toHaveBeenCalledWith("L2", "atacado", "joao@x");
    expect(banco.deals[0]).toMatchObject({
      pipeline_id: P_ATACADO, stage_id: "st-a-resp", stage: "respondeu", category: "atacado",
      closed_at: null, entered_stage_at: AGORA.toISOString(),
    });
  });

  it("já chamado → perdido, nunca comprou: Perdido do próprio funil, motivo 'outro' com o texto do acerto", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({ tipo: "ja_chamado", lead_id: "L2", alvo_id: "D1" })] }));
    await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "perdido_nunca_comprou", agora: AGORA, segmentoNoBackend: backendOk() });
    expect(banco.deals[0]).toMatchObject({
      pipeline_id: P_REP, stage_id: "st-rep-perd", stage: "fechado_perdido", closed_at: AGORA.toISOString(),
      lost_reason_code: "outro", lost_reason: "Nunca comprou (importação de julho/2026)",
    });
  });

  it("motivo da perda: só o código do motivo", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({ tipo: "motivo_perda", alvo_id: "D2" })] }));
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "frete", agora: AGORA, segmentoNoBackend: backendOk() });
    expect(r.status).toBe(200);
    expect(banco.deals[1]).toMatchObject({ lost_reason_code: "frete", stage_id: "st-a-perd" });
  });

  it("motivo fora da lista oficial é recusado (o CHECK do banco também recusaria)", async () => {
    const { sb } = bancoFalso(base({ pendencias_vendedor: [pend({ tipo: "motivo_perda", alvo_id: "D2" })] }));
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "nunca_comprou", agora: AGORA, segmentoNoBackend: backendOk() });
    expect(r.status).toBe(400);
  });

  it("'não sei': volta em 7 dias, nada gravado fora", async () => {
    const { sb, banco, escritas } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    const back = backendOk();
    await responder(sb, { id: "p1", userId: JOAO, email: "joao@x", resposta: "nao_sei", agora: AGORA, segmentoNoBackend: back });
    expect(banco.pendencias_vendedor[0]).toMatchObject({ estado: "nao_sei", volta_em: "2026-12-14T13:00:00.000Z" });
    expect(back).not.toHaveBeenCalled();
    expect(escritas.every((e) => e.tabela === "pendencias_vendedor")).toBe(true);
  });

  it("só o dono responde: outro login → 403 e nada gravado", async () => {
    const { sb, escritas } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    const r = await responder(sb, { id: "p1", userId: RAFAEL, email: "r@x", resposta: "atacado", agora: AGORA, segmentoNoBackend: backendOk() });
    expect(r.status).toBe(403);
    expect(escritas).toHaveLength(0);
  });

  it("pendência inexistente → 404; já respondida → 409", async () => {
    const { sb } = bancoFalso(base({ pendencias_vendedor: [pend({ estado: "resolvida", resposta: "atacado", respondida_por: JOAO, respondida_em: "2026-12-07T12:00:00Z" })] }));
    expect((await responder(sb, { id: "x", userId: JOAO, email: "j", resposta: "atacado", agora: AGORA, segmentoNoBackend: backendOk() })).status).toBe(404);
    expect((await responder(sb, { id: "p1", userId: JOAO, email: "j", resposta: "atacado", agora: AGORA, segmentoNoBackend: backendOk() })).status).toBe(409);
  });

  it("resolvida por fora entre a tela e o toque → 409, vira caducou, nada gravado fora", async () => {
    const b = base({ pendencias_vendedor: [pend({})] });
    (b.leads[0] as Linha).segmento = "atacado";
    (b.leads[0] as Linha).segmento_fonte = "manual";
    const { sb, banco } = bancoFalso(b);
    const back = backendOk();
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "j", resposta: "private_label", agora: AGORA, segmentoNoBackend: back });
    expect(r.status).toBe(409);
    expect(back).not.toHaveBeenCalled();
    expect(banco.pendencias_vendedor[0].estado).toBe("caducou");
  });

  it("serviço do segmento falhou → 502 e a pendência volta a aberta", async () => {
    const { sb, banco } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    const back: SegmentoNoBackend = vi.fn(async () => ({ ok: false as const, erro: "fora do ar" }));
    const r = await responder(sb, { id: "p1", userId: JOAO, email: "j", resposta: "atacado", agora: AGORA, segmentoNoBackend: back });
    expect(r.status).toBe(502);
    expect(banco.pendencias_vendedor[0]).toMatchObject({ estado: "aberta", resposta: null, respondida_por: null });
  });
});

describe("desfazer", () => {
  async function respondido(resposta: string, extra: Linha = {}) {
    const fb = bancoFalso(base({ pendencias_vendedor: [pend(extra)] }));
    // simula o que o serviço da S5 faz: segmento manual e o card acompanha
    const back: SegmentoNoBackend = vi.fn(async (leadId: string, segmento: string) => {
      const l = fb.banco.leads.find((x) => x.id === leadId)!;
      Object.assign(l, { segmento, segmento_fonte: "manual", segmento_por: "joao@x", segmento_em: AGORA.toISOString() });
      return { ok: true as const };
    });
    await responder(fb.sb, { id: "p1", userId: JOAO, email: "joao@x", resposta, agora: AGORA, segmentoNoBackend: back });
    return fb;
  }

  it("dono, logo depois: devolve o segmento de antes (marcado como desfeito) e reabre a pendência", async () => {
    const { sb, banco } = await respondido("private_label");
    const r = await desfazer(sb, { id: "p1", userId: JOAO, admin: false, email: "joao@x", agora: new Date("2026-12-07T13:01:00Z") });
    expect(r.status).toBe(200);
    expect(banco.leads[0]).toMatchObject({ segmento: "consumo", segmento_fonte: "manual" });
    expect(String(banco.leads[0].segmento_por)).toContain(MARCA_DESFAZER);
    expect(banco.pendencias_vendedor[0]).toMatchObject({ estado: "aberta", resposta: null, antes: null });
    // E a pendência volta para a fila (o 'manual' do desfazer não a faz caducar).
    const f = await lerFila(sb, { userId: JOAO, agora: new Date("2026-12-07T13:02:00Z") });
    expect(f.itens.map((i) => i.id)).toEqual(["p1"]);
  });

  it("devolve o card como estava (funil, etapa, fechamento)", async () => {
    const { sb, banco } = await respondido("retomar_atacado", { tipo: "ja_chamado", lead_id: "L2", alvo_id: "D1" });
    expect(banco.deals[0].pipeline_id).toBe(P_ATACADO);
    await desfazer(sb, { id: "p1", userId: JOAO, admin: false, email: "joao@x", agora: new Date("2026-12-07T13:01:00Z") });
    expect(banco.deals[0]).toMatchObject({
      pipeline_id: P_REP, stage_id: "st-rep-cham", stage: "chamado_reposicao", closed_at: "2026-06-18T00:00:00Z",
    });
  });

  it("dono depois do prazo → 403; administrador a qualquer hora → 200", async () => {
    const { sb } = await respondido("atacado");
    const tarde = new Date("2026-12-09T13:00:00Z");
    expect((await desfazer(sb, { id: "p1", userId: JOAO, admin: false, email: "j", agora: tarde })).status).toBe(403);
    expect((await desfazer(sb, { id: "p1", userId: RAFAEL, admin: true, email: "r", agora: tarde })).status).toBe(200);
  });

  it("nada para desfazer em pendência aberta → 409", async () => {
    const { sb } = bancoFalso(base({ pendencias_vendedor: [pend({})] }));
    expect((await desfazer(sb, { id: "p1", userId: RAFAEL, admin: true, email: "r", agora: AGORA })).status).toBe(409);
  });
});

describe("resumoAdmin", () => {
  it("conta por estado e por tipo e lista as últimas respostas, só com primeiro nome", async () => {
    const { sb } = bancoFalso(base({
      pendencias_vendedor: [
        pend({ id: "a" }),
        pend({ id: "b", tipo: "venda", estado: "resolvida", resposta: "kit", respondida_por: JOAO, respondida_em: "2026-12-07T12:00:00Z", contexto: { primeiro_nome: "Ana", linhas: [] } }),
        pend({ id: "c", estado: "nao_sei", resposta: "nao_sei", respondida_por: JOAO, respondida_em: "2026-12-07T12:30:00Z", volta_em: "2026-12-14T12:30:00Z" }),
        pend({ id: "d", estado: "caducou" }),
      ],
    }));
    const r = await resumoAdmin(sb, { agora: AGORA });
    expect(r).toMatchObject({ total: 4, faltam: 2, resolvidas: 1, nao_sei: 1, caducaram: 1 });
    expect(r.por_tipo.segmento).toMatchObject({ total: 3, faltam: 2 });
    expect(r.ultimas.map((u) => u.id)).toEqual(["c", "b"]);
    expect(r.ultimas[1]).toMatchObject({ primeiro_nome: "Ana", tipo: "venda", resposta: "kit", rotulo: "Kit de degustação" });
  });
});
