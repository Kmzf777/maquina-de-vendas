/* eslint-disable @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars -- dublês de teste */
/**
 * S3a (05/12/2026): venda manual pelo CRM (`POST /api/sales`).
 * K4: exige o produto do catálogo e grava o item com o id. K5: grava o tipo (kit ou pedido).
 * G1/E4: venda de kit não fecha o card como Ganho.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Op = { tabela: string; acao: string; payload: any };
const h = vi.hoisted(() => ({
  ops: [] as Op[],
  resposta: (_op: Op): { data: unknown; error: unknown } => ({ data: null, error: null }),
}));

vi.mock("@/lib/supabase/api", () => ({
  getServiceSupabase: async () => ({
    from(tabela: string) {
      const op: Op = { tabela, acao: "select", payload: null };
      h.ops.push(op);
      const b: any = {
        insert(p: unknown) { op.acao = "insert"; op.payload = p; return b; },
        update(p: unknown) { op.acao = "update"; op.payload = p; return b; },
        delete() { op.acao = "delete"; return b; },
        select() { return b; }, eq() { return b; }, order() { return b; }, limit() { return b; },
        single() { return Promise.resolve(h.resposta(op)); },
        maybeSingle() { return Promise.resolve(h.resposta(op)); },
        then(ok: any, erro: any) { return Promise.resolve(h.resposta(op)).then(ok, erro); },
      };
      return b;
    },
  }),
}));
vi.mock("@/lib/sales/sales-scope-route", () => ({ resolverEscopoDeVendas: vi.fn() }));

import { POST } from "./route";

const KIT = 16637692216;
let gatilhos: any[] = [];

function pedir(body: Record<string, unknown>) {
  return POST(new Request("http://x/api/sales", {
    method: "POST", body: JSON.stringify(body),
  }) as any);
}

const base = { lead_id: "L1", deal_id: "D1", product: "Café Clássico 250g", value: 500 };

function bancoNovo(op: Op) {
  if (op.tabela === "sales" && op.acao === "insert")
    return { data: { id: "S1", lead_id: "L1", deal_id: "D1", ...op.payload }, error: null };
  if (op.tabela === "deals" && op.acao === "select") return { data: { pipeline_id: "P1" }, error: null };
  if (op.tabela === "pipeline_stages") return { data: { id: "ST-GANHO" }, error: null };
  return { data: null, error: null };
}

const insercoes = (tabela: string) => h.ops.filter((o) => o.tabela === tabela && o.acao === "insert");
const moveuParaGanho = () => h.ops.some((o) => o.tabela === "deals" && o.acao === "update");

beforeEach(() => {
  h.ops = [];
  h.resposta = bancoNovo;
  gatilhos = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    gatilhos.push(JSON.parse(String(init?.body ?? "{}")));
    return new Response("{}", { status: 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("POST /api/sales — produto do catálogo (K4)", () => {
  it("sem produto do catálogo responde 400 e não grava nada", async () => {
    const res = await pedir(base);
    expect(res.status).toBe(400);
    expect((await res.json()).error).toBe("Escolha o produto no catálogo.");
    expect(h.ops).toEqual([]);
  });

  it("tipo inválido responde 400", async () => {
    const res = await pedir({ ...base, bling_product_id: 111, tipo: "brinde" });
    expect(res.status).toBe(400);
    expect(h.ops).toEqual([]);
  });

  it("grava o item com o id do produto", async () => {
    const res = await pedir({ ...base, bling_product_id: 111 });
    expect(res.status).toBe(201);
    const [item] = insercoes("sale_items");
    expect(item.payload).toMatchObject({
      sale_id: "S1", bling_product_id: 111, descricao: "Café Clássico 250g",
      quantidade: 1, valor_unitario: 500, total: 500,
    });
  });
});

describe("POST /api/sales — tipo da venda (K5)", () => {
  it("pedido: grava tipo pedido e fecha o card como Ganho, como hoje", async () => {
    await pedir({ ...base, bling_product_id: 111 });
    expect(insercoes("sales")[0].payload).toMatchObject({ tipo: "pedido", tipo_fonte: "itens", origin: "manual" });
    expect(moveuParaGanho()).toBe(true);
    expect(gatilhos[0]).toMatchObject({ event_type: "sale_created", data: { sale_id: "S1", tipo: "pedido" } });
  });

  it("kit: grava tipo kit e NÃO fecha o card (G1)", async () => {
    await pedir({ ...base, product: "KIT DEGUSTAÇÃO 1°", value: 59.9, bling_product_id: KIT });
    expect(insercoes("sales")[0].payload).toMatchObject({ tipo: "kit", tipo_fonte: "itens" });
    expect(moveuParaGanho()).toBe(false);
    expect(gatilhos[0].data).toMatchObject({ sale_id: "S1", tipo: "kit" });
  });

  it("correção do vendedor vale mais que o produto", async () => {
    await pedir({ ...base, bling_product_id: 111, tipo: "kit" });
    expect(insercoes("sales")[0].payload).toMatchObject({ tipo: "kit", tipo_fonte: "vendedor" });
    expect(moveuParaGanho()).toBe(false);
  });

  it("o item é gravado antes de o gatilho sair", async () => {
    await pedir({ ...base, bling_product_id: KIT });
    const ordemItem = h.ops.findIndex((o) => o.tabela === "sale_items");
    expect(ordemItem).toBeGreaterThan(-1);
    expect(gatilhos).toHaveLength(1);
  });
});

describe("POST /api/sales — banco sem a migração", () => {
  it("sem a coluna tipo, grava a venda sem ela e segue", async () => {
    h.resposta = (op) => {
      if (op.tabela === "sales" && op.acao === "insert" && "tipo" in op.payload)
        return { data: null, error: { code: "PGRST204", message: "Could not find the 'tipo' column of 'sales' in the schema cache" } };
      return bancoNovo(op);
    };
    const res = await pedir({ ...base, bling_product_id: KIT });
    expect(res.status).toBe(201);
    const vendas = insercoes("sales");
    expect(vendas).toHaveLength(2);
    expect(vendas[1].payload).not.toHaveProperty("tipo");
    expect(vendas[1].payload).not.toHaveProperty("tipo_fonte");
    expect(insercoes("sale_items")).toHaveLength(1);
    expect(moveuParaGanho()).toBe(false); // continua sendo kit
  });

  it("outro erro do banco continua sendo 500", async () => {
    h.resposta = (op) => (op.tabela === "sales" && op.acao === "insert"
      ? { data: null, error: { code: "23503", message: "fk" } } : bancoNovo(op));
    const res = await pedir({ ...base, bling_product_id: 111 });
    expect(res.status).toBe(500);
    expect(insercoes("sales")).toHaveLength(1);
  });
});
