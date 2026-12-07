import { describe, expect, it } from "vitest";
import { buscarDealsDoFunil, PAGINA_DEALS } from "@/lib/deals-do-funil";

/**
 * H1(c), 07/12/2026: o quadro mostrava "Total de deals: 1000" em "João - Private Label",
 * que tem 1.030 cards. O PostgREST corta toda resposta em 1.000 linhas; a leitura precisa
 * pedir página por página até acabar.
 */

interface Linha {
  id: string;
  updated_at: string;
}

interface Chamada {
  from: number;
  to: number;
  ordem: Array<{ coluna: string; ascending: boolean | undefined }>;
  filtros: Array<[string, unknown]>;
}

const TETO_DO_SERVIDOR = 1000;

/** Dublê do cliente do Supabase: devolve, como o PostgREST, no máximo 1.000 linhas por pedido. */
function clienteFalso(paginas: (c: Chamada) => { data: Linha[] | null; error: { message: string } | null }) {
  const chamadas: Chamada[] = [];
  const cliente = {
    from(tabela: string) {
      expect(tabela).toBe("deals");
      const chamada: Chamada = { from: 0, to: TETO_DO_SERVIDOR - 1, ordem: [], filtros: [] };
      const consulta = {
        select: () => consulta,
        order(coluna: string, opcoes?: { ascending?: boolean }) {
          chamada.ordem.push({ coluna, ascending: opcoes?.ascending });
          return consulta;
        },
        eq(coluna: string, valor: unknown) {
          chamada.filtros.push([coluna, valor]);
          return consulta;
        },
        range(from: number, to: number) {
          chamada.from = from;
          chamada.to = to;
          return consulta;
        },
        then(resolve: (r: { data: Linha[] | null; error: { message: string } | null }) => unknown) {
          chamadas.push(chamada);
          return Promise.resolve(paginas(chamada)).then(resolve);
        },
      };
      return consulta;
    },
  };
  return { cliente, chamadas };
}

function linhas(n: number): Linha[] {
  return Array.from({ length: n }, (_, i) => ({
    id: `deal-${String(i).padStart(5, "0")}`,
    updated_at: new Date(Date.UTC(2026, 11, 7) - i * 1000).toISOString(),
  }));
}

/** Banco de mentira: respeita o intervalo pedido e o teto de 1.000 do servidor. */
function banco(todas: Linha[]) {
  return (c: Chamada) => ({
    data: todas.slice(c.from, Math.min(c.to + 1, c.from + TETO_DO_SERVIDOR)),
    error: null,
  });
}

describe("buscarDealsDoFunil", () => {
  it("devolve os 1.030 cards de um funil que passa do teto de 1.000", async () => {
    const { cliente, chamadas } = clienteFalso(banco(linhas(1030)));
    const deals = await buscarDealsDoFunil(cliente as never, "funil-pl");
    expect(deals).toHaveLength(1030);
    expect(chamadas).toHaveLength(2);
    expect(chamadas.map((c) => [c.from, c.to])).toEqual([
      [0, PAGINA_DEALS - 1],
      [PAGINA_DEALS, 2 * PAGINA_DEALS - 1],
    ]);
  });

  it("lê quantas páginas forem precisas (2.500 cards) e mantém a ordem", async () => {
    const todas = linhas(2500);
    const { cliente, chamadas } = clienteFalso(banco(todas));
    const deals = await buscarDealsDoFunil(cliente as never, "funil");
    expect(deals!.map((d) => d.id)).toEqual(todas.map((d) => d.id));
    expect(chamadas).toHaveLength(3);
  });

  it("funil com exatamente 1.000 cards: pede a página seguinte e para na vazia", async () => {
    const { cliente, chamadas } = clienteFalso(banco(linhas(1000)));
    const deals = await buscarDealsDoFunil(cliente as never, "funil");
    expect(deals).toHaveLength(1000);
    expect(chamadas).toHaveLength(2);
  });

  it("funil pequeno faz um pedido só", async () => {
    const { cliente, chamadas } = clienteFalso(banco(linhas(31)));
    expect(await buscarDealsDoFunil(cliente as never, "funil")).toHaveLength(31);
    expect(chamadas).toHaveLength(1);
  });

  it("ordena por updated_at e desempata por id, para a página não pular nem repetir card", async () => {
    const { cliente, chamadas } = clienteFalso(banco(linhas(5)));
    await buscarDealsDoFunil(cliente as never, "funil");
    expect(chamadas[0].ordem).toEqual([
      { coluna: "updated_at", ascending: false },
      { coluna: "id", ascending: true },
    ]);
  });

  it("filtra pelo funil quando há um; sem funil lê todos", async () => {
    const um = clienteFalso(banco(linhas(3)));
    await buscarDealsDoFunil(um.cliente as never, "funil-x");
    expect(um.chamadas[0].filtros).toEqual([["pipeline_id", "funil-x"]]);

    const todos = clienteFalso(banco(linhas(3)));
    await buscarDealsDoFunil(todos.cliente as never, null);
    expect(todos.chamadas[0].filtros).toEqual([]);
  });

  it("card que muda no meio da leitura e aparece em duas páginas entra uma vez só", async () => {
    const todas = linhas(1200);
    const { cliente } = clienteFalso((c) => {
      // Entre a 1ª e a 2ª página um card novo entrou no topo: tudo desce uma posição
      // e o último da 1ª página volta como primeiro da 2ª.
      if (c.from === 0) return { data: todas.slice(0, 1000), error: null };
      return { data: todas.slice(c.from - 1, c.from - 1 + TETO_DO_SERVIDOR), error: null };
    });
    const deals = await buscarDealsDoFunil(cliente as never, "funil");
    const ids = deals!.map((d) => d.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toHaveLength(1200);
  });

  it("erro em qualquer página devolve null: quadro pela metade não se mostra como inteiro", async () => {
    const todas = linhas(1500);
    const { cliente } = clienteFalso((c) =>
      c.from === 0 ? { data: todas.slice(0, 1000), error: null } : { data: null, error: { message: "timeout" } },
    );
    expect(await buscarDealsDoFunil(cliente as never, "funil")).toBeNull();
  });
});
