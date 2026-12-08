/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { PerdaResumo } from "@/components/pesquisas/perda-resumo";
import type { ResumoPerda } from "@/lib/pesquisas";

/**
 * Bloco da pesquisa de perda, sozinho (S17, H67 "10 B"): o mesmo em /pesquisas e na aba do
 * /trafego. Com `comListas` mostra também quem chamar; no /trafego, só os números.
 */

afterEach(cleanup);

const perda: ResumoPerda = {
  enviadas: 50, respondidas: 20, sairam: 2, sem_resposta: 10, abertas: 18,
  taxa_resposta: 0.44, taxa_saida: 0.04, saida_alta: true, poucas: true,
  motivos: [{ code: "frete", label: "Frete", n: 8 }],
  concorrentes: [{ nome: "Orfeu", n: 3 }],
  querem_comprar: [{ lead_id: "aaaa1111-x", lead_curto: "aaaa1111", nome: "Marina", data: "2026-12-02", detalhe: "Ainda quer comprar" }],
  chamar_em: [{ lead_id: "bbbb2222-x", lead_curto: "bbbb2222", nome: "Carlos", data: "2026-12-10", detalhe: "Ainda pesquisando" }],
};

describe("PerdaResumo", () => {
  it("números, sinal de saída e motivos", () => {
    render(<PerdaResumo perda={perda} />);
    const r = screen.getByRole("region", { name: "Pesquisa de perda" });
    expect(within(r).getByText("50")).toBeTruthy();
    expect(within(r).getByText("44%")).toBeTruthy();
    expect(within(r).getByText(/saída acima de 2%/i)).toBeTruthy();
    expect(within(r).getByText("Frete")).toBeTruthy();
  });

  it("sem listas por padrão (uso no /trafego)", () => {
    render(<PerdaResumo perda={perda} />);
    expect(screen.queryByRole("list", { name: "Querem comprar" })).toBeNull();
  });

  it("com listas (uso em /pesquisas)", () => {
    render(<PerdaResumo perda={perda} comListas />);
    expect(screen.getByRole("list", { name: "Querem comprar" }).textContent).toContain("Marina");
    expect(screen.getByRole("list", { name: "Recontato automático (joao_recontato)" }).textContent).toContain("10/12/2026");
  });
});
