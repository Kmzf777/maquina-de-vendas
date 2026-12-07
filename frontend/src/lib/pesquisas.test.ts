import { describe, expect, it } from "vitest";
import {
  calcularNps, primeiroNome, resumirKit, resumirNps, resumirNpsPorSegmento, resumirPerda, POUCAS_RESPOSTAS,
  type LinhaPesquisa,
} from "@/lib/pesquisas";

/** Painel das pesquisas (S17, 07/12/2026): contas puras sobre as linhas de `pesquisa_respostas`. */

let seq = 0;
function linha(p: Partial<LinhaPesquisa>): LinhaPesquisa {
  seq += 1;
  return {
    id: `p${seq}`, lead_id: `lead${String(seq).padStart(4, "0")}-aaaa-bbbb`, tipo: "perda", status: "enviada",
    enviada_em: "2026-12-01T13:00:00Z", respondida_em: null, escolha: null, motivo_code: null,
    concorrente: null, nota: null, faixa: null, comentario: null, quer_voltar: false,
    chamar_em: null, segmento: null, nome: "Marina Souza", ...p,
  };
}

describe("calcularNps", () => {
  it("% promotores menos % detratores, arredondado", () => {
    expect(calcularNps([10, 9, 9, 8, 6, 0])).toBe(17);
    expect(calcularNps([10, 10])).toBe(100);
    expect(calcularNps([0])).toBe(-100);
    expect(calcularNps([])).toBeNull();
  });
});

describe("primeiroNome", () => {
  it("só o primeiro nome; sem nome, traço", () => {
    expect(primeiroNome("  Marina  Souza ")).toBe("Marina");
    expect(primeiroNome(null)).toBe("—");
  });
});

describe("resumirPerda", () => {
  const linhas = [
    linha({ status: "respondida", escolha: "quero_comprar", quer_voltar: true, respondida_em: "2026-12-02T13:00:00Z" }),
    linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "frete", chamar_em: "2026-12-17", respondida_em: "2026-12-02T14:00:00Z" }),
    linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "frete", respondida_em: "2026-12-02T15:00:00Z" }),
    linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "comprou_outro", concorrente: "Orfeu", respondida_em: "2026-12-02T15:00:00Z" }),
    linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "ainda_pesquisando", chamar_em: "2026-12-20", respondida_em: "2026-12-03T15:00:00Z" }),
    linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "ainda_pesquisando", chamar_em: "2026-12-10", respondida_em: "2026-12-03T16:00:00Z" }),
    linha({ status: "saiu", escolha: "parar", respondida_em: "2026-12-02T13:00:00Z" }),
    linha({ status: "sem_resposta" }),
    linha({ status: "enviada" }),
    linha({ tipo: "nps", status: "respondida", nota: 3 }),
  ];
  const r = resumirPerda(linhas);

  it("conta só a perda", () => {
    expect(r.enviadas).toBe(9);
    expect(r.respondidas).toBe(6);
    expect(r.sairam).toBe(1);
    expect(r.sem_resposta).toBe(1);
    expect(r.abertas).toBe(1);
  });

  it("taxa de resposta conta quem saiu como resposta; saída acima de 2% acende o sinal", () => {
    expect(r.taxa_resposta).toBeCloseTo(7 / 9);
    expect(r.taxa_saida).toBeCloseTo(1 / 9);
    expect(r.saida_alta).toBe(true);
  });

  it("motivos do mais citado ao menos, com o rótulo do card", () => {
    expect(r.motivos[0]).toEqual({ code: "frete", label: "Frete", n: 2 });
    expect(r.motivos.map((m) => m.code)).toEqual(["frete", "ainda_pesquisando", "comprou_outro"]);
    expect(r.concorrentes).toEqual([{ nome: "Orfeu", n: 1 }]);
  });

  it("listas: quer comprar e recontato automático (o mais próximo primeiro, com o motivo)", () => {
    expect(r.querem_comprar).toHaveLength(1);
    expect(r.querem_comprar[0].nome).toBe("Marina");
    expect(r.querem_comprar[0].lead_curto).toHaveLength(8);
    expect(r.chamar_em.map((i) => i.data)).toEqual(["2026-12-10", "2026-12-17", "2026-12-20"]);
    expect(r.chamar_em[1].detalhe).toBe("Frete");
    expect("avisar" in r).toBe(false);
  });

  it("poucas respostas: indício, não medida", () => {
    expect(r.poucas).toBe(true);
    const muitas = Array.from({ length: POUCAS_RESPOSTAS }, () =>
      linha({ status: "respondida", escolha: "nao_vou_comprar", motivo_code: "frete" }));
    expect(resumirPerda(muitas).poucas).toBe(false);
  });

  it("sem envio: taxas nulas, sem sinal", () => {
    const vazio = resumirPerda([]);
    expect(vazio.taxa_resposta).toBeNull();
    expect(vazio.saida_alta).toBe(false);
  });
});

describe("resumirNps", () => {
  const linhas = [
    linha({ tipo: "nps", status: "respondida", nota: 10, faixa: "promotor", respondida_em: "2026-12-02T10:00:00Z" }),
    linha({ tipo: "nps", status: "respondida", nota: 9, faixa: "promotor", respondida_em: "2026-12-02T11:00:00Z" }),
    linha({ tipo: "nps", status: "respondida", nota: 7, faixa: "neutro", respondida_em: "2026-12-02T12:00:00Z" }),
    linha({ tipo: "nps", status: "respondida", nota: 4, faixa: "detrator", comentario: "o frete demorou", respondida_em: "2026-12-03T12:00:00Z" }),
    linha({ tipo: "nps", status: "enviada", nota: 2, faixa: "detrator", respondida_em: "2026-12-04T12:00:00Z" }),
    linha({ tipo: "nps", status: "sem_resposta" }),
    linha({ tipo: "perda", status: "respondida", nota: null }),
  ];
  const r = resumirNps(linhas);

  it("nota conta mesmo com a pesquisa ainda esperando o comentário", () => {
    expect(r.enviadas).toBe(6);
    expect(r.respondidas).toBe(5);
    expect([r.promotores, r.neutros, r.detratores]).toEqual([2, 1, 2]);
    expect(r.nps).toBe(0);
    expect(r.media).toBeCloseTo(6.4);
  });

  it("notas de 0 a 6, a mais recente primeiro, com o comentário", () => {
    expect(r.notas_baixas.map((i) => i.detalhe)).toEqual(["nota 2", "nota 4 — o frete demorou"]);
  });

  it("sem resposta: NPS e média nulos", () => {
    expect(resumirNps([]).nps).toBeNull();
    expect(resumirNps([]).media).toBeNull();
  });
});

describe("resumirKit", () => {
  it("conta as três respostas do kit", () => {
    const r = resumirKit([
      linha({ tipo: "nps_kit", status: "respondida", faixa: "serviu" }),
      linha({ tipo: "nps_kit", status: "respondida", faixa: "serviu" }),
      linha({ tipo: "nps_kit", status: "respondida", faixa: "nao_serviu" }),
      linha({ tipo: "nps", status: "respondida", faixa: "promotor" }),
    ]);
    expect(r).toEqual({ serviu: 2, mais_ou_menos: 0, nao_serviu: 1, total: 3 });
  });
});

describe("resumirNpsPorSegmento", () => {
  it("dois NPS: atacado e private label, cada um com a sua conta", () => {
    const r = resumirNpsPorSegmento([
      linha({ tipo: "nps", segmento: "atacado", status: "respondida", nota: 10 }),
      linha({ tipo: "nps", segmento: "atacado", status: "respondida", nota: 3 }),
      linha({ tipo: "nps", segmento: "private_label", status: "respondida", nota: 9 }),
      linha({ tipo: "nps", segmento: null, status: "respondida", nota: 0 }),
    ]);
    expect(r.atacado.respondidas).toBe(2);
    expect(r.atacado.nps).toBe(0);
    expect(r.private_label.nps).toBe(100);
  });
});
