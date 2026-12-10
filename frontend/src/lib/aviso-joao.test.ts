import { describe, expect, it } from "vitest";
import {
  DESFAZER_MINUTOS,
  LICENCA_MINUTOS,
  MARCA_DESFAZER,
  NAO_SEI_DIAS,
  type Pendencia,
  aindaVale,
  fila,
  modoDoAviso,
  novaLicenca,
  opcoesDe,
  planoDeGravacao,
  podeDesfazer,
  voltaDoNaoSei,
} from "./aviso-joao";

/**
 * Aviso de tela inteira "João, leia" (decisões H5 e H27 a H31 do Rafael, 07/12/2026).
 * Regras puras: o que aparece, em que ordem, quando a tela cheia cede a vez e o que cada
 * toque manda gravar. Rede, banco e tela ficam fora daqui.
 */

const JOAO = "1c3c78ed-0000-4000-8000-000000000001";
const AGORA = new Date("2026-12-07T13:00:00Z");

function p(extra: Partial<Pendencia>): Pendencia {
  return {
    id: "p1",
    vendedor_id: JOAO,
    tipo: "segmento",
    lead_id: "lead-1",
    alvo_id: "lead-1",
    valor_ordem: 0,
    estado: "aberta",
    volta_em: null,
    criado_em: "2026-12-07T03:00:00Z",
    ...extra,
  };
}

describe("fila: o que o João vê e em que ordem", () => {
  it("põe o cliente de maior valor primeiro", () => {
    const f = fila(
      [p({ id: "a", valor_ordem: 100 }), p({ id: "b", valor_ordem: 43748 }), p({ id: "c", valor_ordem: 900 })],
      AGORA,
    );
    expect(f.map((x) => x.id)).toEqual(["b", "c", "a"]);
  });

  it("só mostra o que está aberto: resolvida, caducada e desfeita-e-reaberta seguem o estado", () => {
    const f = fila(
      [
        p({ id: "a", estado: "resolvida" }),
        p({ id: "b", estado: "caducou" }),
        p({ id: "c", estado: "aberta" }),
      ],
      AGORA,
    );
    expect(f.map((x) => x.id)).toEqual(["c"]);
  });

  it("'não sei' some por 7 dias e volta sozinho depois (H31)", () => {
    const cedo = p({ id: "a", estado: "nao_sei", volta_em: "2026-12-14T13:00:01Z" });
    const venceu = p({ id: "b", estado: "nao_sei", volta_em: "2026-12-07T12:59:59Z" });
    expect(fila([cedo, venceu], AGORA).map((x) => x.id)).toEqual(["b"]);
  });

  it("voltaDoNaoSei soma exatamente 7 dias", () => {
    expect(NAO_SEI_DIAS).toBe(7);
    expect(voltaDoNaoSei(AGORA).toISOString()).toBe("2026-12-14T13:00:00.000Z");
  });

  it("do mesmo cliente, 'é a mesma pessoa?' vem antes de 'defina o segmento'", () => {
    const f = fila(
      [
        p({ id: "seg", tipo: "segmento", lead_id: "x", valor_ordem: 5000 }),
        p({ id: "fus", tipo: "mesma_pessoa", lead_id: "x", valor_ordem: 5000 }),
      ],
      AGORA,
    );
    expect(f.map((x) => x.id)).toEqual(["fus", "seg"]);
  });

  it("empate de valor não embaralha: ordem estável por tipo e depois por id", () => {
    const itens = [
      p({ id: "2", tipo: "motivo_perda", lead_id: "b" }),
      p({ id: "1", tipo: "venda", lead_id: "a" }),
      p({ id: "0", tipo: "venda", lead_id: "c" }),
    ];
    const uma = fila(itens, AGORA).map((x) => x.id);
    const outra = fila([...itens].reverse(), AGORA).map((x) => x.id);
    expect(uma).toEqual(outra);
    expect(uma).toEqual(["0", "1", "2"]);
  });

  it("não mostra pendência de outro vendedor quando se pede a de um", () => {
    const f = fila([p({ id: "a" }), p({ id: "b", vendedor_id: "outro" })], AGORA, JOAO);
    expect(f.map((x) => x.id)).toEqual(["a"]);
  });
});

describe("modoDoAviso: quem ganha a tela", () => {
  const base = { userId: JOAO, admin: false, pendentes: 311, licencaAte: null, repasseNovoNaTela: false, agora: AGORA };

  it("com pendência aberta e nada mais acontecendo, cobre a tela inteira (H31: tudo de uma vez)", () => {
    expect(modoDoAviso(base)).toBe("cheio");
  });

  it("sem pendência, não existe", () => {
    expect(modoDoAviso({ ...base, pendentes: 0 })).toBe("oculto");
  });

  it("quem decide é ser dono da pendência, não o papel: o login do João pode ser admin", () => {
    // `pendentes` já é a fila do usuário logado; o Rafael não é dono de nenhuma.
    expect(modoDoAviso({ ...base, admin: true })).toBe("cheio");
    expect(modoDoAviso({ ...base, admin: true, pendentes: 0 })).toBe("oculto");
  });

  it("sem login identificado, não existe", () => {
    expect(modoDoAviso({ ...base, userId: null })).toBe("oculto");
  });

  it("lead novo na tela: o aviso encolhe para a faixa e o lead ganha", () => {
    expect(modoDoAviso({ ...base, repasseNovoNaTela: true })).toBe("faixa");
  });

  it("com licença de atendimento valendo, fica só a faixa", () => {
    expect(modoDoAviso({ ...base, licencaAte: "2026-12-07T13:10:00Z" })).toBe("faixa");
  });

  it("licença vencida: volta a cobrir a tela", () => {
    expect(modoDoAviso({ ...base, licencaAte: "2026-12-07T12:59:00Z" })).toBe("cheio");
  });

  it("licença com data ilegível não libera nada", () => {
    expect(modoDoAviso({ ...base, licencaAte: "ontem" })).toBe("cheio");
  });

  it("a licença dura 15 minutos", () => {
    expect(LICENCA_MINUTOS).toBe(15);
    expect(novaLicenca(AGORA)).toBe("2026-12-07T13:15:00.000Z");
  });
});

describe("opcoesDe: os botões de cada tela", () => {
  it("segmento: atacado, private label, consumo e não sei", () => {
    expect(opcoesDe("segmento").map((o) => o.valor)).toEqual(["atacado", "private_label", "consumo", "nao_sei"]);
  });

  it("venda: uma tela responde kit, pedido ou 'não é venda real'", () => {
    expect(opcoesDe("venda").map((o) => o.valor)).toEqual(["kit", "pedido", "nao_e_venda", "nao_sei"]);
  });

  it("já chamado: retomar em um dos dois funis ou perder", () => {
    expect(opcoesDe("ja_chamado").map((o) => o.valor)).toEqual([
      "retomar_atacado",
      "retomar_private_label",
      "perdido_nunca_comprou",
      "perdido_outro",
      "nao_sei",
    ]);
  });

  it("mesma pessoa e confirmação do 'pediu para parar': sim, não, não sei", () => {
    expect(opcoesDe("mesma_pessoa").map((o) => o.valor)).toEqual(["sim", "nao", "nao_sei"]);
    expect(opcoesDe("confirma_optout").map((o) => o.valor)).toEqual(["sim", "nao", "nao_sei"]);
  });

  it("toda tela termina em 'não sei' e todo botão tem rótulo", () => {
    for (const tipo of ["segmento", "venda", "ja_chamado", "mesma_pessoa", "motivo_perda", "confirma_optout"] as const) {
      const ops = opcoesDe(tipo, ["sem_resposta", "preco"]);
      expect(ops.at(-1)?.valor).toBe("nao_sei");
      expect(ops.every((o) => o.rotulo.trim().length > 0)).toBe(true);
    }
  });

  it("motivo da perda: usa os motivos que a tela recebe, na ordem", () => {
    expect(opcoesDe("motivo_perda", ["sem_resposta", "preco"]).map((o) => o.valor)).toEqual([
      "sem_resposta",
      "preco",
      "nao_sei",
    ]);
  });
});

describe("planoDeGravacao: o que cada toque manda gravar", () => {
  it("segmento grava o segmento manual do cliente", () => {
    expect(planoDeGravacao(p({ tipo: "segmento", lead_id: "L" }), "private_label")).toEqual({
      ok: true,
      estado: "resolvida",
      acoes: [{ acao: "segmento", lead_id: "L", segmento: "private_label" }],
    });
  });

  it("venda: kit e pedido gravam o tipo; 'não é venda real' só guarda a resposta", () => {
    const v = p({ tipo: "venda", alvo_id: "S" });
    expect(planoDeGravacao(v, "kit")).toMatchObject({ acoes: [{ acao: "tipo_venda", sale_id: "S", tipo: "kit" }] });
    expect(planoDeGravacao(v, "pedido")).toMatchObject({ acoes: [{ acao: "tipo_venda", sale_id: "S", tipo: "pedido" }] });
    expect(planoDeGravacao(v, "nao_e_venda")).toEqual({ ok: true, estado: "resolvida", acoes: [] });
  });

  it("já chamado: retomar grava segmento e move o card; perdido fecha com motivo", () => {
    const j = p({ tipo: "ja_chamado", lead_id: "L", alvo_id: "D" });
    expect(planoDeGravacao(j, "retomar_atacado")).toMatchObject({
      acoes: [
        { acao: "segmento", lead_id: "L", segmento: "atacado" },
        { acao: "mover_card", deal_id: "D", funil: "João - Atacado", etapa: "respondeu" },
      ],
    });
    expect(planoDeGravacao(j, "retomar_private_label")).toMatchObject({
      acoes: [
        { acao: "segmento", lead_id: "L", segmento: "private_label" },
        { acao: "mover_card", deal_id: "D", funil: "João - Private Label", etapa: "respondeu" },
      ],
    });
    // A lista oficial de motivos não tem "nunca comprou": grava `outro` com o mesmo texto do
    // acerto dos 590 de 06/12 (o CHECK de deals.lost_reason_code recusaria outro código).
    expect(planoDeGravacao(j, "perdido_nunca_comprou")).toMatchObject({
      acoes: [{ acao: "perder_card", deal_id: "D", motivo: "outro", observacao: "Nunca comprou (importação de julho/2026)" }],
    });
    expect(planoDeGravacao(j, "perdido_outro")).toMatchObject({
      acoes: [{ acao: "perder_card", deal_id: "D", motivo: "outro", observacao: null }],
    });
  });

  it("mesma pessoa e confirmação do 'pediu para parar' nunca escrevem fora da pendência", () => {
    expect(planoDeGravacao(p({ tipo: "mesma_pessoa" }), "sim")).toEqual({ ok: true, estado: "resolvida", acoes: [] });
    expect(planoDeGravacao(p({ tipo: "confirma_optout" }), "nao")).toEqual({ ok: true, estado: "resolvida", acoes: [] });
  });

  it("motivo da perda grava o motivo no card", () => {
    expect(planoDeGravacao(p({ tipo: "motivo_perda", alvo_id: "D" }), "preco", ["preco"])).toMatchObject({
      acoes: [{ acao: "motivo_perda", deal_id: "D", motivo: "preco" }],
    });
  });

  it("'não sei' não grava nada e deixa a pendência em espera", () => {
    expect(planoDeGravacao(p({ tipo: "segmento" }), "nao_sei")).toEqual({ ok: true, estado: "nao_sei", acoes: [] });
  });

  it("recusa resposta que não é botão daquela tela", () => {
    expect(planoDeGravacao(p({ tipo: "segmento" }), "kit")).toEqual({ ok: false, erro: "Resposta inválida para esta tela." });
    expect(planoDeGravacao(p({ tipo: "motivo_perda" }), "inventado", ["preco"])).toMatchObject({ ok: false });
  });

  it("recusa responder o que não está na fila (já resolvida ou caducada)", () => {
    expect(planoDeGravacao(p({ estado: "resolvida" }), "atacado")).toEqual({ ok: false, erro: "Esta pendência já foi respondida." });
    expect(planoDeGravacao(p({ estado: "caducou" }), "atacado")).toMatchObject({ ok: false });
  });
});

describe("aindaVale: a pendência sai sozinha se alguém já resolveu por fora", () => {
  it("segmento: vale enquanto o segmento for o mesmo de quando a pendência nasceu", () => {
    expect(aindaVale("segmento", { segmento_na_carga: null }, { existe: true, segmento: null, segmento_fonte: null })).toBe(true);
    expect(aindaVale("segmento", { segmento_na_carga: "consumo" }, { existe: true, segmento: "consumo", segmento_fonte: null })).toBe(true);
  });

  it("segmento: caduca se o segmento mudou (acerto) ou se já foi marcado à mão", () => {
    expect(aindaVale("segmento", { segmento_na_carga: "consumo" }, { existe: true, segmento: "private_label", segmento_fonte: "automatico" })).toBe(false);
    expect(aindaVale("segmento", { segmento_na_carga: "atacado" }, { existe: true, segmento: "atacado", segmento_fonte: "manual" })).toBe(false);
  });

  it("segmento: o 'manual' gravado pelo desfazer do próprio aviso não conta como resolvido por fora", () => {
    // O gatilho da S5 só deixa um segmento manual mudar por outra escrita manual: o desfazer
    // devolve o valor de antes marcado com MARCA_DESFAZER, e a pendência volta a valer.
    expect(
      aindaVale("segmento", { segmento_na_carga: null }, {
        existe: true, segmento: null, segmento_fonte: "manual", segmento_por: `${MARCA_DESFAZER} rafael@x`,
      }),
    ).toBe(true);
    expect(
      aindaVale("segmento", { segmento_na_carga: null }, {
        existe: true, segmento: null, segmento_fonte: "manual", segmento_por: "joao@x",
      }),
    ).toBe(false);
  });

  it("venda: caduca quando ganha tipo ou é cancelada", () => {
    expect(aindaVale("venda", {}, { existe: true, tipo: null, status: "registrada" })).toBe(true);
    expect(aindaVale("venda", {}, { existe: true, tipo: "kit", status: "registrada" })).toBe(false);
    expect(aindaVale("venda", {}, { existe: true, tipo: null, status: "cancelada" })).toBe(false);
  });

  it("já chamado: caduca quando o card sai da etapa", () => {
    expect(aindaVale("ja_chamado", {}, { existe: true, etapa: "chamado_reposicao" })).toBe(true);
    expect(aindaVale("ja_chamado", {}, { existe: true, etapa: "fechado_perdido" })).toBe(false);
  });

  it("motivo da perda: caduca quando o card ganha motivo ou deixa de estar perdido", () => {
    expect(aindaVale("motivo_perda", {}, { existe: true, etapa: "fechado_perdido", tem_motivo: false })).toBe(true);
    expect(aindaVale("motivo_perda", {}, { existe: true, etapa: "fechado_perdido", tem_motivo: true })).toBe(false);
    expect(aindaVale("motivo_perda", {}, { existe: true, etapa: "novo", tem_motivo: false })).toBe(false);
  });

  it("mesma pessoa: caduca quando um dos dois cadastros deixa de existir", () => {
    expect(aindaVale("mesma_pessoa", {}, { existe: true, outro_existe: true })).toBe(true);
    expect(aindaVale("mesma_pessoa", {}, { existe: true, outro_existe: false })).toBe(false);
  });

  it("confirmação do 'pediu para parar': caduca se o bloqueio já saiu", () => {
    expect(aindaVale("confirma_optout", {}, { existe: true, opt_out: true })).toBe(true);
    expect(aindaVale("confirma_optout", {}, { existe: true, opt_out: false })).toBe(false);
  });

  it("alvo que não existe mais caduca em qualquer tipo", () => {
    for (const tipo of ["segmento", "venda", "ja_chamado", "mesma_pessoa", "motivo_perda", "confirma_optout"] as const) {
      expect(aindaVale(tipo, {}, { existe: false })).toBe(false);
    }
  });
});

describe("podeDesfazer: quem desfaz e até quando", () => {
  const respondida = p({ estado: "resolvida", respondida_por: JOAO, respondida_em: "2026-12-07T12:58:00Z" });

  it("o dono desfaz a própria resposta por alguns minutos", () => {
    expect(DESFAZER_MINUTOS).toBe(10);
    expect(podeDesfazer(respondida, { userId: JOAO, admin: false, agora: AGORA })).toBe(true);
    expect(podeDesfazer(respondida, { userId: JOAO, admin: false, agora: new Date("2026-12-07T13:09:00Z") })).toBe(false);
  });

  it("administrador desfaz a qualquer hora; outro vendedor nunca", () => {
    const tarde = new Date("2026-12-20T13:00:00Z");
    expect(podeDesfazer(respondida, { userId: "rafael", admin: true, agora: tarde })).toBe(true);
    expect(podeDesfazer(respondida, { userId: "outro", admin: false, agora: AGORA })).toBe(false);
  });

  it("'não sei' também se desfaz; aberta e caducada não", () => {
    expect(podeDesfazer({ ...respondida, estado: "nao_sei" }, { userId: JOAO, admin: false, agora: AGORA })).toBe(true);
    expect(podeDesfazer({ ...respondida, estado: "aberta" }, { userId: JOAO, admin: true, agora: AGORA })).toBe(false);
    expect(podeDesfazer({ ...respondida, estado: "caducou" }, { userId: JOAO, admin: true, agora: AGORA })).toBe(false);
  });
});
