/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { PainelPesquisasConteudo } from "@/components/pesquisas/painel-pesquisas";
import type { Pesquisas } from "@/lib/pesquisas-leitura";

afterEach(cleanup);

const NPS_VAZIO = {
  enviadas: 0, respondidas: 0, nps: null, media: null, promotores: 0, neutros: 0, detratores: 0,
  poucas: true, notas_baixas: [],
};

function dados(extra: Partial<Pesquisas> = {}): Pesquisas {
  return {
    papel: "admin",
    dias: 90,
    gerada_em: "2026-12-07T18:00:00Z",
    perda: {
      enviadas: 50, respondidas: 20, sairam: 2, sem_resposta: 10, abertas: 18,
      taxa_resposta: 0.44, taxa_saida: 0.04, saida_alta: true, poucas: true,
      motivos: [{ code: "frete", label: "Frete", n: 8 }, { code: "preco_margem", label: "Preço / margem não fechou", n: 5 }],
      concorrentes: [{ nome: "Orfeu", n: 3 }],
      querem_comprar: [{ lead_id: "aaaa1111-x", lead_curto: "aaaa1111", nome: "Marina", data: "2026-12-02", detalhe: "Ainda quer comprar" }],
      chamar_em: [{ lead_id: "bbbb2222-x", lead_curto: "bbbb2222", nome: "Carlos", data: "2026-12-10", detalhe: "Ainda pesquisando" }],
    },
    nps: {
      atacado: {
        enviadas: 40, respondidas: 12, nps: 25, media: 8.1, promotores: 6, neutros: 3, detratores: 3, poucas: true,
        notas_baixas: [{ lead_id: "dddd4444-x", lead_curto: "dddd4444", nome: "Pedro", data: "2026-12-04", detalhe: "nota 4 — o frete demorou" }],
      },
      private_label: { ...NPS_VAZIO },
    },
    kit: { serviu: 4, mais_ou_menos: 1, nao_serviu: 1, total: 6 },
    ...extra,
  };
}

describe("PainelPesquisasConteudo", () => {
  it("perda: números, sinal de saída alta e motivos", () => {
    render(<PainelPesquisasConteudo dados={dados()} />);
    const perda = screen.getByRole("region", { name: "Pesquisa de perda" });
    expect(within(perda).getByText("50")).toBeTruthy();
    expect(within(perda).getByText("44%")).toBeTruthy();
    expect(within(perda).getByText(/saída acima de 2%/i)).toBeTruthy();
    expect(within(perda).getByText("Frete")).toBeTruthy();
    expect(within(perda).getByText(/Orfeu/)).toBeTruthy();
  });

  it("listas de ação com primeiro nome e id curto", () => {
    render(<PainelPesquisasConteudo dados={dados()} />);
    expect(screen.getByRole("list", { name: "Querem comprar" }).textContent).toContain("Marina");
    const recontato = screen.getByRole("list", { name: "Recontato automático (joao_recontato)" });
    expect(recontato.textContent).toContain("10/12/2026");
    expect(recontato.textContent).toContain("bbbb2222");
  });

  it("o NPS não fica aqui: aponta para o Relatório Campanhas", () => {
    render(<PainelPesquisasConteudo dados={dados()} />);
    expect(screen.queryByRole("region", { name: /^NPS/ })).toBeNull();
    expect(screen.getByText(/NPS fica em Relatório Campanhas, aba NPS/i)).toBeTruthy();
  });

  it("poucas respostas aparece como aviso", () => {
    render(<PainelPesquisasConteudo dados={dados()} />);
    expect(screen.getAllByText(/poucas respostas: indício, não medida/i).length).toBeGreaterThan(0);
  });

  it("kit: as três respostas", () => {
    render(<PainelPesquisasConteudo dados={dados()} />);
    const kit = screen.getByRole("region", { name: "Kit Degustação" });
    expect(kit.textContent).toContain("Serviu");
    expect(kit.textContent).toContain("4");
  });

  it("sem nenhum envio: diz que nada saiu ainda", () => {
    const vazio = dados({
      perda: { ...dados().perda, enviadas: 0, respondidas: 0, sairam: 0, sem_resposta: 0, abertas: 0,
        taxa_resposta: null, taxa_saida: null, saida_alta: false, motivos: [], concorrentes: [],
        querem_comprar: [], chamar_em: [] },
      kit: { serviu: 0, mais_ou_menos: 0, nao_serviu: 0, total: 0 },
    });
    render(<PainelPesquisasConteudo dados={vazio} />);
    expect(screen.getByText(/nenhuma pesquisa enviada no período/i)).toBeTruthy();
    expect(screen.getByText(/nenhuma resposta do kit no período/i)).toBeTruthy();
  });
});
