/**
 * S13 (H11, 07/12/2026): o que o vendedor lê no card do funil.
 * Títulos de exemplo copiados de `deals.title` em produção (07/12), sem dado de cliente.
 */
import { describe, expect, it } from "vitest";
import {
  motivoDoCard,
  nomeDoCard,
  observacoesLegiveis,
  resumoDoRepasse,
  segmentoDoCard,
} from "./card-do-funil";
import { PIPELINE_DEGUSTACAO } from "./degustacao";

const lead = (campos: Record<string, unknown> = {}) => ({
  id: "L1", name: "Maria", company: null, phone: "5534999990000", nome_fantasia: null, notes: null, ...campos,
});

describe("nomeDoCard", () => {
  it("nome do lead; sem nome, empresa; sem os dois, telefone", () => {
    expect(nomeDoCard({ title: "x", leads: lead() })).toBe("Maria");
    expect(nomeDoCard({ title: "x", leads: lead({ name: null, company: "Empório X" }) })).toBe("Empório X");
    expect(nomeDoCard({ title: "x", leads: lead({ name: " ", nome_fantasia: "Café da Praça" }) })).toBe("Café da Praça");
    expect(nomeDoCard({ title: "x", leads: lead({ name: null }) })).toBe("5534999990000");
  });
  it("card sem lead carregado mostra o título gravado", () => {
    expect(nomeDoCard({ title: "Empório X - Degustação" })).toBe("Empório X - Degustação");
  });
});

describe("motivoDoCard — por que o card chegou, em português", () => {
  const casos: [string, string][] = [
    ["João Brás - bot de botões da ValerIA: lead pediu atendimento do vendedor", "Pediu para falar com o vendedor"],
    [
      "João Brás - bot de botões da ValerIA: lead pediu atendimento do vendedor (pediu humano, sem ramo)",
      "Pediu para falar com o vendedor, sem dizer o ramo",
    ],
    [
      "João Brás - bot de botões da ValerIA: card retroativo do repasse de 2026-11-16",
      "Repassado pela Valéria em 16/11",
    ],
    [
      "João Brás - bot de botões da ValerIA: card retroativo do repasse de 2026-11-17 (pediu humano, sem ramo)",
      "Repassado pela Valéria em 17/11, sem dizer o ramo",
    ],
    [
      "João Brás - bot de botões da ValerIA: resgate — preso em T_SEM_CNPJ sem resposta desde 2026-12-05",
      "Estava parado com a Valéria desde 05/12",
    ],
    [
      "João Brás - bot de botões da ValerIA: automático — parado há 26h em N3",
      "Parou de responder à Valéria",
    ],
    [
      "João Brás - bot de botões da ValerIA: tabela indisponível (catálogo sem preço) — repasse automático",
      "Valéria não tinha a tabela de preços: atender direto",
    ],
    [
      "Joao Bras - IA temporariamente indisponível — atendimento encaminhado ao humano",
      "Valéria estava fora do ar: atender direto",
    ],
    [
      "Joao Bras - handoff verbalizado sem tool-call (guarda deterministica)",
      "A Valéria avisou que ia passar para o vendedor",
    ],
    [
      "João Brás - handoff proativo — qualificado inativo pos-catalogo",
      "Qualificado; parou depois de receber o catálogo",
    ],
    [
      "João Brás - handoff proativo — âncoras: finalidade=revenda / volume=50kg/mês",
      "Qualificado: revenda, 50kg/mês",
    ],
    ["Vendedor - private label — handoff por tempo", "Private label — repasse por tempo"],
    ["Vendedor - private label qualificado", "Private label qualificado"],
    ["Joao (retomada) - lead voltou pedindo orçamento", "Voltou a falar: lead voltou pedindo orçamento"],
    ["Landing Page - terceirizacao", "Veio da página de Terceirização"],
    ["Landing Page - atacado", "Veio da página de Atacado"],
    ["Landing Page", "Veio de uma página do site"],
  ];
  it.each(casos)("%s", (titulo, esperado) => {
    expect(motivoDoCard(titulo)).toBe(esperado);
  });

  it("nunca devolve o jargão técnico", () => {
    for (const [titulo] of casos) {
      const motivo = motivoDoCard(titulo) ?? "";
      expect(motivo).not.toMatch(/bot de bot|handoff|tool-call|T_[A-Z]|retroativo|âncoras|João Brás|Joao Bras/);
    }
  });

  it("título escrito à mão aparece como está", () => {
    expect(motivoDoCard("repor")).toBe("repor");
    expect(motivoDoCard("1 venda")).toBe("1 venda");
  });

  it("título que começa com o nome do lead não repete o nome", () => {
    expect(motivoDoCard("Empório X - Degustação", "Empório X")).toBe("Degustação");
    expect(motivoDoCard("Maria", "Maria")).toBeNull();
  });

  it("título vazio: sem motivo", () => {
    expect(motivoDoCard("")).toBeNull();
    expect(motivoDoCard(null)).toBeNull();
  });
});

describe("segmentoDoCard", () => {
  const OUTRO = "9706a14a-3d9a-413b-bceb-26838fc2cc45";
  it("a categoria do card vem primeiro", () => {
    expect(segmentoDoCard({ category: "private_label", pipeline_id: OUTRO, leads: lead({ segmento: "atacado" }) }))
      .toMatchObject({ key: "private_label", label: "Private Label" });
  });
  it("card sem categoria usa o segmento do lead", () => {
    expect(segmentoDoCard({ category: null, pipeline_id: OUTRO, leads: lead({ segmento: "atacado" }) }))
      .toMatchObject({ key: "atacado", label: "Atacado" });
  });
  it("lead ainda no modelo antigo (segmento em stage)", () => {
    expect(segmentoDoCard({ category: null, pipeline_id: OUTRO, leads: lead({ stage: "private_label" }) }))
      .toMatchObject({ key: "private_label" });
  });
  it("sem categoria e sem segmento no lead: a definir", () => {
    expect(segmentoDoCard({ category: null, pipeline_id: OUTRO, leads: lead({ segmento: null, stage: "novo" }) }))
      .toBe("a_definir");
  });
  it("lead não carregado: não afirma nada", () => {
    expect(segmentoDoCard({ category: null, pipeline_id: OUTRO })).toBeNull();
  });
  it("na Degustação só a categoria do card conta (regra da S3a)", () => {
    expect(segmentoDoCard({ category: null, pipeline_id: PIPELINE_DEGUSTACAO, leads: lead({ segmento: "atacado" }) }))
      .toBe("a_definir");
    expect(segmentoDoCard({ category: null, pipeline_id: PIPELINE_DEGUSTACAO })).toBe("a_definir");
  });
});

const NOTA_QUALIFICADO =
  "➡️ [TRANSBORDO p/ João Brás] bot de botões da ValerIA: lead pediu atendimento do vendedor. " +
  "📋 Respondeu nos botões — Ramo: atacado · Negócio: Cafeteria · Volume: Até 30 kg por mês · CNPJ: Sim, tenho CNPJ. " +
  "Estado: QUALIFICADO pela regra.\n" +
  "🤖 [VALERIA BOTÕES] Bot saiu de cena nesta conversa: human_control=true (handoff formal já registrado).";
const NOTA_DIGITOU =
  "➡️ [TRANSBORDO p/ João Brás] bot de botões da ValerIA: lead pediu atendimento do vendedor. " +
  "📋 Respondeu nos botões — Ramo: consumo. ✍️ Digitou — “quero falar com alguém” Estado: repassado sem qualificar, PEDIU HUMANO.";
const NOTA_SEM_RESPOSTA =
  "➡️ [TRANSBORDO p/ João Brás] bot de botões da ValerIA: lead pediu atendimento do vendedor. " +
  "Nenhuma qualificação por conversa — abordar direto.";

describe("resumoDoRepasse — uma linha para a frente do card", () => {
  it("respostas dos botões, sem cabeçalho e sem 'Estado'", () => {
    expect(resumoDoRepasse(NOTA_QUALIFICADO)).toBe(
      "Ramo: atacado · Negócio: Cafeteria · Volume: Até 30 kg por mês · CNPJ: Sim, tenho CNPJ.",
    );
  });
  it("o que o lead digitou entra", () => {
    expect(resumoDoRepasse(NOTA_DIGITOU)).toBe("Ramo: consumo. Digitou: “quero falar com alguém”");
  });
  it("repasse sem respostas", () => {
    expect(resumoDoRepasse(NOTA_SEM_RESPOSTA)).toBe("Sem respostas à Valéria: abordar direto.");
  });
  it("vale o repasse mais recente", () => {
    expect(resumoDoRepasse(`${NOTA_SEM_RESPOSTA}\n${NOTA_DIGITOU}`)).toContain("Ramo: consumo");
  });
  it("observação comum do vendedor não vira resumo", () => {
    expect(resumoDoRepasse("Cliente pediu para ligar na sexta.")).toBeNull();
    expect(resumoDoRepasse(null)).toBeNull();
  });
});

describe("observacoesLegiveis — a nota de repasse sem jargão", () => {
  it("troca o cabeçalho, o estado e a linha do robô", () => {
    const texto = observacoesLegiveis(NOTA_QUALIFICADO);
    expect(texto).toContain("Repassado para João Brás: lead pediu atendimento do vendedor.");
    expect(texto).toContain("Situação: qualificado pela Valéria.");
    expect(texto).toContain("Ramo: atacado");
    expect(texto).not.toMatch(/TRANSBORDO|QUALIFICADO pela regra|bot de botões|human_control|VALERIA BOTÕES/);
  });
  it("pediu humano", () => {
    expect(observacoesLegiveis(NOTA_DIGITOU)).toContain(
      "Situação: repassado sem qualificar, pediu para falar com o vendedor.",
    );
  });
  it("o que o vendedor escreveu fica igual", () => {
    expect(observacoesLegiveis("Ligar na sexta.\nPrefere moído.")).toBe("Ligar na sexta.\nPrefere moído.");
    expect(observacoesLegiveis(null)).toBe("");
  });
});
