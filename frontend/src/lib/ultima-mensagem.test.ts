import { describe, expect, it } from "vitest";
import { lerUltimasMensagens, LOTE_DE_LEADS } from "@/lib/ultima-mensagem";
import { LeituraIncompletaError } from "@/lib/ler-em-paginas";
import { postgrestFalso } from "@/lib/testes/postgrest-falso";

/**
 * S14, 07/12/2026: a prévia da última mensagem na qualificação pedia "5 mensagens por lead" num
 * pedido só; o servidor devolvia 1.000 mensagens no total e lead ficava sem prévia. Agora a
 * função do banco `ultima_mensagem_por_lead` devolve uma linha por lead, pedida em lotes.
 */
const ids = (n: number) => Array.from({ length: n }, (_, i) => `lead-${String(i).padStart(5, "0")}`);

/** Função do banco de mentira: todo lead par tem última mensagem. */
const rpcs = {
  ultima_mensagem_por_lead: (args: Record<string, unknown>) =>
    (args.p_lead_ids as string[])
      .filter((id) => Number(id.slice(5)) % 2 === 0)
      .map((id) => ({ lead_id: id, content: `última de ${id}`, role: "user", created_at: "2026-12-07T00:00:00Z" })),
};

describe("lerUltimasMensagens", () => {
  it("2.300 leads: todo lead que tem mensagem recebe a prévia (1.150), em lotes que não batem no teto", async () => {
    const { cliente, pedidos } = postgrestFalso({}, { rpcs });
    const mapa = await lerUltimasMensagens(cliente as never, ids(2300));
    expect(Object.keys(mapa)).toHaveLength(1150);
    expect(mapa["lead-02298"]).toBe("última de lead-02298");
    expect(mapa["lead-00001"]).toBeUndefined();
    expect(pedidos).toHaveLength(Math.ceil(2300 / LOTE_DE_LEADS));
    expect(pedidos.every((p) => p.devolvidas < 1000)).toBe(true);
    expect(LOTE_DE_LEADS).toBeLessThan(1000);
  });

  it("sem leads não chama o banco", async () => {
    const { cliente, pedidos } = postgrestFalso({}, { rpcs });
    expect(await lerUltimasMensagens(cliente as never, [])).toEqual({});
    expect(pedidos).toHaveLength(0);
  });

  it("erro num lote lança: prévia pela metade não é mostrada como inteira", async () => {
    let n = 0;
    const { cliente } = postgrestFalso(
      {},
      { rpcs, interceptar: () => (++n === 2 ? { data: null, error: { message: "timeout" } } : undefined) },
    );
    await expect(lerUltimasMensagens(cliente as never, ids(2300))).rejects.toThrow(LeituraIncompletaError);
  });
});
