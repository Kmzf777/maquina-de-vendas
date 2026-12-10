import { describe, expect, it } from "vitest";
import { IDS_KIT_DEGUSTACAO, comKitsNoTopo, ehKitDegustacao, kitsPrimeiro } from "./kits";

// Decisão KIT do Rafael (04/12/2026): kit degustação é SÓ o produto com um destes quatro ids do
// Bling. O nome não decide. Decisão E4 (05/12/2026): "os produtos kit dos 2 blings devem ter um
// destaque e aparecer como primeiro produto listado".
const K1 = 16637692216; // KIT DEGUSTAÇÃO 1° (conta default)
const K2 = 16658150270; // KIT DEGUSTAÇÃO 2 (conta default)
const K3 = 16697411791; // Kit Degustação 1 (conta secundaria)
const K4 = 16701798396; // Kit Degustação 2 (conta secundaria)
const K5 = 16719862354; // Kit degustação personalizado (conta secundaria), desde 06/12/2026
const p = (id: number, nome = "Produto") => ({ id, nome });

describe("ehKitDegustacao", () => {
  it("são exatamente os cinco ids das duas contas", () => {
    expect([...IDS_KIT_DEGUSTACAO].sort()).toEqual([K1, K2, K3, K4, K5].sort());
    for (const id of [K1, K2, K3, K4, K5]) expect(ehKitDegustacao(p(id, "qualquer nome"))).toBe(true);
  });
  it("o nome não decide: os dois kits antigos e outros produtos ficam de fora", () => {
    for (const [id, nome] of [
      [16536419853, "Kit Degustação"],
      [9256328993, "KIT DEGUSTAÇÃO"],
      [1, "Kit Promo 1 - Cápsula Clássico"],
      [2, "Café Clássico Moído 250g"],
    ] as const) {
      expect(ehKitDegustacao(p(id, nome))).toBe(false);
    }
    expect(ehKitDegustacao(null)).toBe(false);
    expect(ehKitDegustacao(undefined)).toBe(false);
  });
});

describe("kitsPrimeiro", () => {
  it("move os kits para o topo preservando a ordem relativa", () => {
    const lista = [p(1, "Café A"), p(K2), p(3, "Café B"), p(K1)];
    expect(kitsPrimeiro(lista).map((x) => x.id)).toEqual([K2, K1, 1, 3]);
  });
  it("kit antigo, só pelo nome, fica na ordem normal", () => {
    const lista = [p(1, "Café A"), p(16536419853, "Kit Degustação"), p(K3)];
    expect(kitsPrimeiro(lista).map((x) => x.id)).toEqual([K3, 1, 16536419853]);
  });
  it("sem kits devolve a mesma lista", () => {
    const lista = [p(1, "Café A")];
    expect(kitsPrimeiro(lista)).toBe(lista);
  });
});

describe("comKitsNoTopo", () => {
  it("une os kits buscados à parte com a página, sem duplicar", () => {
    const pagina = [p(1, "Café A"), p(K2)];
    expect(comKitsNoTopo([p(K1), p(K2)], pagina).map((x) => x.id)).toEqual([K1, K2, 1]);
  });
  it("ignora o que a busca de kits trouxe e não é um dos quatro", () => {
    const veio = [p(16536419853, "Kit Degustação"), p(5, "Kit Promo 1")];
    expect(comKitsNoTopo(veio, [p(1, "Café")]).map((x) => x.id)).toEqual([1]);
  });
});
