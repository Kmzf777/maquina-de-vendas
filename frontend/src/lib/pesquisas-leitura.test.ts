import { describe, expect, it } from "vitest";
import { buscarPesquisas, diasDaTelaDeTrafego, diasDoPeriodo } from "@/lib/pesquisas-leitura";

/**
 * Leitura do painel no servidor (S17). O que importa provar: o vendedor só vê as linhas dele
 * (o filtro vem do login), o período é um dos três, e a leitura passa do teto de 1000 linhas.
 */

const AGORA = new Date("2026-12-07T18:00:00Z");

function linhaDoBanco(i: number, vendedor = "joao") {
  return {
    id: `p${i}`, lead_id: `lead${i}-aaaa`, vendedor_id: vendedor, tipo: "perda", status: "respondida",
    enviada_em: "2026-12-01T13:00:00Z", respondida_em: "2026-12-01T14:00:00Z", escolha: "nao_vou_comprar",
    motivo_code: "frete" as string | null, concorrente: null, nota: null, faixa: null, comentario: null, quer_voltar: false,
    chamar_em: null, segmento: null as string | null, leads: { name: "Carlos Souza" },
  };
}

function bancoFalso(linhas: ReturnType<typeof linhaDoBanco>[], erro?: string) {
  const chamadas: Array<{ tabela: string; filtros: unknown[][] }> = [];
  const sb = {
    from(tabela: string) {
      const filtros: unknown[][] = [];
      chamadas.push({ tabela, filtros });
      let de = 0;
      let ate = 999;
      const consulta = {
        select: (...a: unknown[]) => { filtros.push(["select", ...a]); return consulta; },
        eq: (...a: unknown[]) => { filtros.push(["eq", ...a]); return consulta; },
        gte: (...a: unknown[]) => { filtros.push(["gte", ...a]); return consulta; },
        order: (...a: unknown[]) => { filtros.push(["order", ...a]); return consulta; },
        range: (a: number, b: number) => { de = a; ate = b; filtros.push(["range", a, b]); return consulta; },
        then: (resolve: (r: unknown) => unknown) =>
          Promise.resolve(erro ? { data: null, error: { message: erro } } : { data: linhas.slice(de, ate + 1), error: null })
            .then(resolve),
      };
      return consulta;
    },
  };
  return { sb, chamadas };
}

describe("diasDoPeriodo", () => {
  it("aceita 30, 90 e 180; o resto vira 90", () => {
    expect(diasDoPeriodo("30")).toBe(30);
    expect(diasDoPeriodo("180")).toBe(180);
    expect(diasDoPeriodo("7")).toBe(90);
    expect(diasDoPeriodo(null)).toBe(90);
  });
});

describe("diasDaTelaDeTrafego", () => {
  it("o período do /trafego vira um dos três das pesquisas, sem encolher a janela", () => {
    expect(diasDaTelaDeTrafego("7d")).toBe(30);
    expect(diasDaTelaDeTrafego("30d")).toBe(30);
    expect(diasDaTelaDeTrafego("90d")).toBe(90);
    expect(diasDaTelaDeTrafego("")).toBe(90); // por mês ou personalizado: 90
  });
});

describe("buscarPesquisas", () => {
  it("vendedor: o banco é filtrado pelo id do login", async () => {
    const { sb, chamadas } = bancoFalso([linhaDoBanco(1)]);
    const r = await buscarPesquisas(sb as never, { userId: "joao", admin: false, dias: 30, agora: AGORA });
    expect(chamadas[0].tabela).toBe("pesquisa_respostas");
    expect(chamadas[0].filtros).toContainEqual(["eq", "vendedor_id", "joao"]);
    expect(chamadas[0].filtros).toContainEqual(["gte", "enviada_em", "2026-11-07T18:00:00.000Z"]);
    expect(r.papel).toBe("vendedor");
    expect(r.perda.enviadas).toBe(1);
  });

  it("vendedor: linha de outro vendedor que viesse do banco é descartada", async () => {
    const { sb } = bancoFalso([linhaDoBanco(1), linhaDoBanco(2, "arthur")]);
    const r = await buscarPesquisas(sb as never, { userId: "joao", admin: false, dias: 30, agora: AGORA });
    expect(r.perda.enviadas).toBe(1);
  });

  it("admin: sem filtro de vendedor", async () => {
    const { sb, chamadas } = bancoFalso([linhaDoBanco(1), linhaDoBanco(2, "arthur")]);
    const r = await buscarPesquisas(sb as never, { userId: "rafael", admin: true, dias: 90, agora: AGORA });
    expect(chamadas[0].filtros.some((f) => f[0] === "eq" && f[1] === "vendedor_id")).toBe(false);
    expect(r.papel).toBe("admin");
    expect(r.perda.enviadas).toBe(2);
    expect(r.dias).toBe(90);
  });

  it("lê em páginas de 1000 até acabar", async () => {
    const muitas = Array.from({ length: 2500 }, (_, i) => linhaDoBanco(i));
    const { sb, chamadas } = bancoFalso(muitas);
    const r = await buscarPesquisas(sb as never, { userId: "rafael", admin: true, dias: 180, agora: AGORA });
    expect(r.perda.enviadas).toBe(2500);
    expect(chamadas).toHaveLength(3);
  });

  it("o nome vem do lead e sai só o primeiro", async () => {
    const { sb } = bancoFalso([{ ...linhaDoBanco(1), escolha: "quero_comprar", quer_voltar: true, motivo_code: null }]);
    const r = await buscarPesquisas(sb as never, { userId: "joao", admin: false, dias: 30, agora: AGORA });
    expect(r.perda.querem_comprar[0].nome).toBe("Carlos");
  });

  it("NPS sai separado por segmento", async () => {
    const { sb } = bancoFalso([
      { ...linhaDoBanco(1), tipo: "nps", segmento: "atacado", nota: 10 as unknown as null },
      { ...linhaDoBanco(2), tipo: "nps", segmento: "private_label", nota: 2 as unknown as null },
    ]);
    const r = await buscarPesquisas(sb as never, { userId: "rafael", admin: true, dias: 90, agora: AGORA });
    expect(r.nps.atacado.nps).toBe(100);
    expect(r.nps.private_label.nps).toBe(-100);
  });

  it("erro do banco sobe (a rota devolve 500)", async () => {
    const { sb } = bancoFalso([], "fora");
    await expect(buscarPesquisas(sb as never, { userId: "joao", admin: false, dias: 30, agora: AGORA }))
      .rejects.toThrow("fora");
  });
});
