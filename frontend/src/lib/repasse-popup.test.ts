import { describe, it, expect } from "vitest";
import {
  avancarEstado,
  dentroDaJanela,
  haQuanto,
  lerEstado,
  gravarEstado,
  montarVisao,
  primeiroNome,
  resumoDaNota,
  rotuloMotivo,
  rotuloSegmento,
  type Janela,
  type RepassePendente,
} from "./repasse-popup";

// Segunda a sexta, 10h–16h (o que está hoje em sla_seller_config do João; o teste
// passa a janela, nada no código pode fixá-la).
const JANELA: Janela = { startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: [] };
const JOAO = "joao-id";
const janelas = new Map([[JOAO, JANELA]]);

function repasse(id: string, occurredAt: string, extra: Partial<RepassePendente> = {}): RepassePendente {
  return {
    id, lead_id: `lead-${id}`, primeiro_nome: "Marcos", segmento: "atacado",
    motivo_codigo: "pediu_vendedor", motivo: null, qualificado_regra: null, pediu_humano: null,
    resumo: null, occurred_at: occurredAt, vendedor_id: JOAO, vendedor: "João Brás", meu: true,
    ...extra,
  };
}

describe("rótulos", () => {
  it("primeiro nome, com inicial maiúscula; sem nome vira 'Lead'", () => {
    expect(primeiroNome("marcos silva")).toBe("Marcos");
    expect(primeiroNome("  ANA  ")).toBe("Ana");
    expect(primeiroNome("5534999990000")).toBe("Lead");
    expect(primeiroNome(null)).toBe("Lead");
  });

  it("segmento", () => {
    expect(rotuloSegmento("atacado")).toBe("Atacado");
    expect(rotuloSegmento("private_label")).toBe("Private label");
    expect(rotuloSegmento(null)).toBe("Sem ramo");
  });

  // Rafael, 06/12/2026: "nao entendi doq se trata". Cada linha diz o motivo em português claro.
  it("motivo em português claro; a regra de qualificado vence o código", () => {
    expect(rotuloMotivo("pediu_vendedor", null)).toBe("pediu para falar com o vendedor");
    expect(rotuloMotivo("fim_dos_botoes", true)).toBe("qualificado pela Valéria");
    expect(rotuloMotivo("fim_dos_botoes", false)).toBe("respondeu as perguntas da Valéria");
    expect(rotuloMotivo("ruido", null)).toBe("a Valéria não entendeu a resposta");
    expect(rotuloMotivo("objecao_preco", null)).toBe("achou o preço alto");
    expect(rotuloMotivo("kit_amostra", null)).toBe("quer amostra");
    expect(rotuloMotivo(null, null)).toBe("repassado ao vendedor");
  });

  it("há quanto tempo", () => {
    expect(haQuanto(20_000)).toBe("agora");
    expect(haQuanto(5 * 60_000)).toBe("há 5 min");
    expect(haQuanto(3 * 3_600_000 + 60_000)).toBe("há 3 h");
    expect(haQuanto(30 * 3_600_000)).toBe("há 1 dia");
  });
});

describe("resumoDaNota", () => {
  it("tira o cabeçalho do transbordo e o estado, fica o que o lead respondeu", () => {
    const nota =
      "[button_flow] ➡️ [TRANSBORDO p/ João Brás] bot de botões: lead pediu atendimento. " +
      "📋 Respondeu nos botões — Ramo: Atacado · Negócio: Cafeteria · Volume: 500. " +
      "✍️ Digitou — “quero preço do 1 kg”. Estado: QUALIFICADO pela regra.";
    expect(resumoDaNota(nota)).toBe(
      "Ramo: Atacado · Negócio: Cafeteria · Volume: 500. Digitou: “quero preço do 1 kg”.",
    );
  });

  it("nota sem respostas → null", () => {
    expect(
      resumoDaNota("[button_flow] ➡️ [TRANSBORDO p/ João Brás] x. Nenhuma qualificação por conversa — abordar direto."),
    ).toBeNull();
    expect(resumoDaNota(null)).toBeNull();
  });
});

describe("dentroDaJanela (fuso de São Paulo)", () => {
  it("segunda 10h00 entra, 16h00 não entra", () => {
    expect(dentroDaJanela(new Date("2026-12-07T10:00:00-03:00"), JANELA)).toBe(true);
    expect(dentroDaJanela(new Date("2026-12-07T15:59:00-03:00"), JANELA)).toBe(true);
    expect(dentroDaJanela(new Date("2026-12-07T16:00:00-03:00"), JANELA)).toBe(false);
    expect(dentroDaJanela(new Date("2026-12-07T09:59:00-03:00"), JANELA)).toBe(false);
  });

  it("sábado e data excluída ficam fora", () => {
    expect(dentroDaJanela(new Date("2026-12-05T11:00:00-03:00"), JANELA)).toBe(false);
    expect(
      dentroDaJanela(new Date("2026-12-07T11:00:00-03:00"), { ...JANELA, excludedDates: ["2026-12-07"] }),
    ).toBe(false);
  });

  it("respeita a janela configurada, não 10h–16h", () => {
    const cedo: Janela = { ...JANELA, startMin: 480, endMin: 720 };
    expect(dentroDaJanela(new Date("2026-12-07T08:30:00-03:00"), cedo)).toBe(true);
    expect(dentroDaJanela(new Date("2026-12-07T13:00:00-03:00"), cedo)).toBe(false);
  });
});

describe("avancarEstado", () => {
  const agora = new Date("2026-12-07T11:00:00-03:00");

  it("repasse de agora, no horário → pop-up e entra em novosPopups", () => {
    const r = repasse("a", "2026-12-07T10:59:30-03:00");
    const res = avancarEstado({}, [r], { agora, janelas });
    expect(res.estado).toEqual({ a: "popup" });
    expect(res.novosPopups.map((x) => x.id)).toEqual(["a"]);
  });

  it("repasse já conhecido não avisa de novo (sem duplicado)", () => {
    const r = repasse("a", "2026-12-07T10:59:30-03:00");
    const res = avancarEstado({ a: "popup" }, [r], { agora, janelas });
    expect(res.novosPopups).toEqual([]);
    expect(res.estado).toEqual({ a: "popup" });
    const adiado = avancarEstado({ a: "lista" }, [r], { agora, janelas });
    expect(adiado.estado).toEqual({ a: "lista" });
  });

  it("repasse antigo (mais de 10 min), no horário → lista, calado", () => {
    const r = repasse("a", "2026-12-07T10:40:00-03:00");
    const res = avancarEstado({}, [r], { agora, janelas });
    expect(res.estado).toEqual({ a: "lista" });
    expect(res.novosPopups).toEqual([]);
  });

  it("repasse que chegou fora do horário → 'fora', calado, mesmo recente", () => {
    const noite = new Date("2026-12-07T22:00:10-03:00");
    const r = repasse("a", "2026-12-07T22:00:00-03:00");
    const res = avancarEstado({}, [r], { agora: noite, janelas });
    expect(res.estado).toEqual({ a: "fora" });
    expect(res.novosPopups).toEqual([]);
  });

  it("vendedor sem janela cadastrada: avisa sempre", () => {
    const noite = new Date("2026-12-07T22:00:10-03:00");
    const r = repasse("a", "2026-12-07T22:00:00-03:00", { vendedor_id: "outro" });
    const res = avancarEstado({}, [r], { agora: noite, janelas });
    expect(res.estado).toEqual({ a: "popup" });
  });

  it("repasse que saiu da resposta (respondido) sai do estado", () => {
    const res = avancarEstado({ velho: "lista", a: "popup" }, [repasse("a", "2026-12-07T10:59:30-03:00")], { agora, janelas });
    expect(res.estado).toEqual({ a: "popup" });
  });
});

describe("montarVisao", () => {
  const agora = new Date("2026-12-07T11:00:00-03:00");

  it("no máximo 3 pop-ups, mais antigo primeiro; o resto vai para a lista", () => {
    const rs = ["a", "b", "c", "d"].map((id, i) => repasse(id, `2026-12-07T10:5${5 + i}:00-03:00`));
    const estado = { a: "popup", b: "popup", c: "popup", d: "popup" } as const;
    const v = montarVisao({ ...estado }, rs, { agora, janelas, aberturaPendente: false });
    expect(v.popups.map((x) => x.id)).toEqual(["a", "b", "c"]);
    expect(v.esperando.map((x) => x.id)).toEqual(["d"]);
  });

  it("lista junta adiados e os de fora do horário, mais antigo primeiro", () => {
    const rs = [repasse("n", "2026-12-06T23:00:00-03:00"), repasse("l", "2026-12-07T10:20:00-03:00")];
    const v = montarVisao({ n: "fora", l: "lista" }, rs, { agora, janelas, aberturaPendente: false });
    expect(v.popups).toEqual([]);
    expect(v.esperando.map((x) => x.id)).toEqual(["n", "l"]);
    expect(v.fora).toBe(1);
  });

  it("resumo de fora do horário aparece dentro do horário", () => {
    const rs = [repasse("n", "2026-12-06T23:00:00-03:00")];
    expect(montarVisao({ n: "fora" }, rs, { agora, janelas, aberturaPendente: false }).mostrarResumo).toBe(true);
  });

  it("fora do horário o resumo só aparece ao abrir o CRM", () => {
    const noite = new Date("2026-12-07T22:00:00-03:00");
    const rs = [repasse("n", "2026-12-07T21:00:00-03:00")];
    expect(montarVisao({ n: "fora" }, rs, { agora: noite, janelas, aberturaPendente: false }).mostrarResumo).toBe(false);
    expect(montarVisao({ n: "fora" }, rs, { agora: noite, janelas, aberturaPendente: true }).mostrarResumo).toBe(true);
  });

  it("sem nenhum 'fora' não há resumo", () => {
    const rs = [repasse("l", "2026-12-07T10:20:00-03:00")];
    expect(montarVisao({ l: "lista" }, rs, { agora, janelas, aberturaPendente: true }).mostrarResumo).toBe(false);
  });
});

describe("estado no navegador", () => {
  function memoria(): Storage {
    const m = new Map<string, string>();
    return {
      getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v),
      removeItem: (k) => void m.delete(k), clear: () => m.clear(), key: () => null, length: 0,
    } as Storage;
  }

  it("grava e lê por usuário", () => {
    const s = memoria();
    gravarEstado(s, "u1", { a: "popup" });
    expect(lerEstado(s, "u1")).toEqual({ a: "popup" });
    expect(lerEstado(s, "u2")).toEqual({});
  });

  it("conteúdo estragado vira estado vazio", () => {
    const s = memoria();
    s.setItem("crm:repasse-popup:v1:u1", "{não é json");
    expect(lerEstado(s, "u1")).toEqual({});
    s.setItem("crm:repasse-popup:v1:u1", JSON.stringify({ a: "inventado", b: "lista" }));
    expect(lerEstado(s, "u1")).toEqual({ b: "lista" });
  });
});
