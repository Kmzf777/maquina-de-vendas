import { describe, expect, it } from "vitest";
import { emLotes, lerEmPaginas, LeituraIncompletaError, PAGINA } from "@/lib/ler-em-paginas";
import { postgrestFalso } from "@/lib/testes/postgrest-falso";

/**
 * S14, 07/12/2026: o PostgREST corta toda resposta em 1.000 linhas, calado. `lerEmPaginas` é o
 * helper único do frontend para ler uma lista inteira: nada some, nada repete, e erro no meio
 * vira erro (nunca lista pela metade).
 */

function linhas(n: number) {
  return Array.from({ length: n }, (_, i) => ({ id: `id-${String(i).padStart(5, "0")}`, n: i }));
}

type L = { id: string; n: number };

describe("lerEmPaginas", () => {
  it("1.001 linhas: devolve as 1.001, sem repetir, em dois pedidos", async () => {
    const { cliente, pedidos } = postgrestFalso({ t: linhas(1001) });
    const lidas = await lerEmPaginas<L>(() => cliente.from("t").select().order("id"), {
      rotulo: "t",
      chave: (l) => l.id,
    });
    expect(lidas).toHaveLength(1001);
    expect(new Set(lidas.map((l) => l.id)).size).toBe(1001);
    expect(pedidos.map((p) => [p.de, p.ate])).toEqual([
      [0, PAGINA - 1],
      [PAGINA, 2 * PAGINA - 1],
    ]);
  });

  it("7.065 linhas: lê as oito páginas e mantém a ordem pedida", async () => {
    const todas = linhas(7065);
    const { cliente, pedidos } = postgrestFalso({ t: todas });
    const lidas = await lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "t" });
    expect(lidas.map((l) => l.id)).toEqual(todas.map((l) => l.id));
    expect(pedidos).toHaveLength(8);
  });

  it("exatamente 1.000 linhas: pede a página seguinte e para na vazia", async () => {
    const { cliente, pedidos } = postgrestFalso({ t: linhas(1000) });
    const lidas = await lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "t" });
    expect(lidas).toHaveLength(1000);
    expect(pedidos).toHaveLength(2);
  });

  it("lista pequena faz um pedido só", async () => {
    const { cliente, pedidos } = postgrestFalso({ t: linhas(12) });
    expect(await lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "t" })).toHaveLength(12);
    expect(pedidos).toHaveLength(1);
  });

  it("linha que volta em duas páginas (lista mudou no meio) entra uma vez só", async () => {
    const todas = linhas(1200);
    const { cliente } = postgrestFalso(
      { t: todas },
      {
        // Uma linha nova entrou antes do começo da 2ª página: tudo desce uma posição.
        interceptar: (p) =>
          p.de === PAGINA ? { data: todas.slice(PAGINA - 1, 2 * PAGINA - 1), error: null } : undefined,
      },
    );
    const lidas = await lerEmPaginas<L>(() => cliente.from("t").select().order("id"), {
      rotulo: "t",
      chave: (l) => l.id,
    });
    expect(lidas).toHaveLength(1200);
    expect(new Set(lidas.map((l) => l.id)).size).toBe(1200);
  });

  it("erro em qualquer página lança LeituraIncompletaError: nunca devolve a metade", async () => {
    const { cliente } = postgrestFalso(
      { t: linhas(1500) },
      { interceptar: (p) => (p.de === PAGINA ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    await expect(
      lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "minha lista" }),
    ).rejects.toThrow(LeituraIncompletaError);
    await expect(
      lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "minha lista" }),
    ).rejects.toThrow(/minha lista.*timeout/);
  });

  it("resposta sem `data` e sem erro também é leitura incompleta", async () => {
    const { cliente } = postgrestFalso({ t: [] }, { interceptar: () => ({ data: null, error: null }) });
    await expect(
      lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "t" }),
    ).rejects.toThrow(LeituraIncompletaError);
  });

  it("passar do freio de páginas é erro, não corte calado", async () => {
    const { cliente } = postgrestFalso({ t: linhas(50) });
    await expect(
      lerEmPaginas<L>(() => cliente.from("t").select().order("id"), { rotulo: "t", pagina: 10, maxPaginas: 3 }),
    ).rejects.toThrow(LeituraIncompletaError);
  });
});

describe("emLotes", () => {
  it("fatia sem perder nem repetir item", () => {
    const itens = Array.from({ length: 450 }, (_, i) => i);
    const lotes = emLotes(itens, 200);
    expect(lotes.map((l) => l.length)).toEqual([200, 200, 50]);
    expect(lotes.flat()).toEqual(itens);
  });

  it("lista vazia não gera lote", () => {
    expect(emLotes([], 200)).toEqual([]);
  });
});
