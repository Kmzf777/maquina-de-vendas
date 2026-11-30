/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { ConversionFunnel } from "./conversion-funnel";
import type { DashboardConversion } from "./types";

afterEach(cleanup);

const AJUDA_GANHO =
  "oportunidades marcadas como ganhas no funil. Vendas do Bling sem oportunidade não entram aqui; veja a receita no Painel de vendas.";

const SEM_F8 = {
  qualified_politica: null, pediu_humano: null, bought: null, bought_value: null, bought_rate: null,
};

describe("ConversionFunnel (D7) — RPC antiga, sem a coluna de venda", () => {
  it("o 'Ganho' explica que conta oportunidades, não vendas do Bling", () => {
    const data: DashboardConversion = {
      leads_total: 10, with_handoff: 4, won: 2, handoff_rate: 0.4, win_rate: 0.2, ...SEM_F8,
    };
    const { container } = render(<ConversionFunnel data={data} />);
    const comAjuda = Array.from(container.querySelectorAll("[title]")).filter((el) =>
      (el.getAttribute("title") ?? "").includes(AJUDA_GANHO),
    );
    expect(comAjuda.length).toBeGreaterThan(0);
    expect(comAjuda[0].textContent).toContain("Ganho");
  });
});

describe("ConversionFunnel (F8) — três estados", () => {
  // Novembro/2026 em produção: 792 leads, 266 repassados, 1 card em Ganho, 12 compraram.
  const nov: DashboardConversion = {
    leads_total: 792, with_handoff: 266, won: 1, handoff_rate: 0.3359, win_rate: 0.0013,
    qualified_politica: 40, pediu_humano: 180, bought: 12, bought_value: 30043, bought_rate: 0.0152,
  };

  it("o último estágio é 'Compraram', com a venda real e não o card", () => {
    const { container } = render(<ConversionFunnel data={nov} />);
    const texto = container.textContent ?? "";
    expect(texto).toContain("Compraram");
    expect(texto).toContain("12");
    expect(texto).not.toContain("viram ganho");
    // 12 ÷ 266 = 4,5% dos repassados
    expect(texto).toMatch(/4,5\s?% dos repassados compraram/);
  });

  it("mostra qualificados pela política e pediu humano à parte", () => {
    const texto = render(<ConversionFunnel data={nov} />).container.textContent ?? "";
    expect(texto).toContain("Qualificados pela política: 40");
    expect(texto).toContain("Pediram humano: 180");
  });

  it("o rodapé traz o valor vendido e ainda diz quantos cards estão em Ganho", () => {
    const texto = render(<ConversionFunnel data={nov} />).container.textContent ?? "";
    expect(texto).toMatch(/R\$\s?30\.043/);
    expect(texto).toContain("no Kanban: 1");
  });
});
