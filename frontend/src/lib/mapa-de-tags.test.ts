import { describe, expect, it } from "vitest";
import { lerLeadTags } from "@/lib/mapa-de-tags";
import { LeituraIncompletaError } from "@/lib/ler-em-paginas";
import { postgrestFalso } from "@/lib/testes/postgrest-falso";

/**
 * S14, 07/12/2026: /leads e /qualificacao montam o mapa lead → tags lendo `lead_tags` inteira.
 * Há 6.519 linhas; com um pedido só vinham 1.000 e a maioria dos leads aparecia sem tag.
 */
function leadTags(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    lead_id: `lead-${String(Math.floor(i / 2)).padStart(5, "0")}`,
    tag_id: i % 2 === 0 ? "tag-a" : "tag-b",
  }));
}

describe("lerLeadTags", () => {
  it("devolve as 6.519 ligações, sem repetir", async () => {
    const { cliente, pedidos } = postgrestFalso({ lead_tags: leadTags(6519) });
    const lidas = await lerLeadTags(cliente as never);
    expect(lidas).toHaveLength(6519);
    expect(new Set(lidas.map((l) => `${l.lead_id}|${l.tag_id}`)).size).toBe(6519);
    expect(pedidos).toHaveLength(7);
  });

  it("ordena pela chave primária (lead_id, tag_id): página estável", async () => {
    const { cliente, pedidos } = postgrestFalso({ lead_tags: leadTags(10) });
    await lerLeadTags(cliente as never);
    expect(pedidos[0].ordem).toEqual([
      { coluna: "lead_id", ascending: true },
      { coluna: "tag_id", ascending: true },
    ]);
  });

  it("erro numa página lança: mapa pela metade não é mostrado como inteiro", async () => {
    const { cliente } = postgrestFalso(
      { lead_tags: leadTags(2500) },
      { interceptar: (p) => (p.de === 1000 ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    await expect(lerLeadTags(cliente as never)).rejects.toThrow(LeituraIncompletaError);
  });
});
