/**
 * /trafego por coorte (S15, decisões A5 e H43): textos da faixa de cima e ordem dos segmentos.
 */
import { describe, expect, it } from "vitest";
import {
  ATRIBUICAO_PADRAO_COORTE, SEGMENTOS_COORTE, avisoGasto, faixaDaCoorte, segmentosDaLinha,
  type CoorteCabecalho, type CoorteLinha,
} from "./traffic-coorte";

const cab = (o: Partial<CoorteCabecalho> = {}): CoorteCabecalho => ({
  de: "2026-09-01", ate: "2026-09-30", janela_dias: 90, idade_dias: 68, cedo_para_julgar: false,
  gasto_desde: { "Google Ads": "2026-07-10", "Meta Ads": "2026-07-18" }, ...o,
});

describe("traffic-coorte", () => {
  it("faixa diz quem entrou, a janela e a idade", () => {
    expect(faixaDaCoorte(cab())).toBe(
      "Leads que entraram de 01/09 a 30/09 · vendas até 90 dias depois da entrada · coorte com 68 dias",
    );
  });

  it("avisa quando o período começa antes do primeiro gasto gravado", () => {
    expect(avisoGasto(cab())).toBeNull();
    expect(avisoGasto(cab({ de: "2026-07-01" }))).toBe(
      "O gasto gravado começa em 10/07 no Google e 18/07 na Meta: antes disso o retorno sai maior do que foi.",
    );
    expect(avisoGasto(cab({ de: "2026-07-15" }))).toBe(
      "O gasto gravado começa em 18/07 na Meta: antes disso o retorno sai maior do que foi.",
    );
  });

  it("segmentos na ordem fixa e só os que existem na linha", () => {
    expect(SEGMENTOS_COORTE.map((s) => s.label)).toEqual(
      ["Atacado", "Private label", "Consumo", "Exportação", "Sem segmento"],
    );
    const base = { leads: 1 } as CoorteLinha["segmentos"][string];
    const linha = { segmentos: { sem_segmento: base, private_label: base } } as unknown as CoorteLinha;
    expect(segmentosDaLinha(linha).map((s) => s.label)).toEqual(["Private label", "Sem segmento"]);
  });

  it("a coorte abre pela última origem, como a tabela de hoje (H47)", () => {
    expect(ATRIBUICAO_PADRAO_COORTE).toBe("ultima");
  });
});
