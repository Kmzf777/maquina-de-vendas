import { describe, expect, it } from "vitest";
import {
  buscarAvisosEmAtencao, criarCardDoAviso, marcarAvisosVistos, pendentesPara, FUNIL_REPOSICAO, AvisoInvalido,
  type AvisoBanco,
} from "@/lib/aviso-em-atencao";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";

/**
 * Pop-up "foram para Em atenção" (H79, respostas 12 e 13 A). Cada pessoa (João e admins) vê os
 * avisos que ainda não marcou "Vi". O aviso de cliente SEM card continua até alguém escolher onde
 * o card fica (resposta 12: "o João escolhe").
 */

const AV = (p: Partial<AvisoBanco>): AvisoBanco => ({
  id: "a1", lead_id: "L1", deal_id: "D1", origem: "alerta", precisa_card: false, episodio: "2026-09-21",
  contexto: { valor_12m: 5000, dias_sem_pedido: 79, ciclo_dias: 40 }, criado_em: "2026-12-09T09:00:00Z",
  card_criado_em: null, card_criado_por: null, ...p,
});

describe("pendentesPara", () => {
  it("mostra o que a pessoa ainda não viu, maior valor primeiro", () => {
    const avisos = [AV({ id: "a1", contexto: { valor_12m: 100 } }), AV({ id: "a2", contexto: { valor_12m: 900 } }), AV({ id: "a3" })];
    const vistos = [{ aviso_id: "a3", user_id: "joao" }, { aviso_id: "a1", user_id: "rafael" }];
    expect(pendentesPara(avisos, vistos, "joao").map((a) => a.id)).toEqual(["a2", "a1"]);
  });
  it("cliente sem card fica até o card ser criado, mesmo com 'Vi'", () => {
    const semCard = AV({ id: "s", deal_id: null, precisa_card: true });
    expect(pendentesPara([semCard], [{ aviso_id: "s", user_id: "joao" }], "joao").map((a) => a.id)).toEqual(["s"]);
    const comCard = { ...semCard, deal_id: "D9" };
    expect(pendentesPara([comCard], [{ aviso_id: "s", user_id: "joao" }], "joao")).toEqual([]);
  });
});

type Chamada = { tabela: string; op: string; args: unknown[] };

function bancoFalso(dados: Record<string, unknown[]> = {}) {
  const chamadas: Chamada[] = [];
  const tabelas: Record<string, unknown[]> = {
    vendedores: [{ id: "joao", ativo: true, atende_no_crm: true }, { id: "arthur", ativo: true, atende_no_crm: false }],
    avisos_em_atencao: [], avisos_em_atencao_vistos: [], leads: [], pipeline_stages: [], ...dados,
  };
  const sb = {
    from(tabela: string) {
      const filtros: Array<[string, string, unknown]> = [];
      const q = {
        select: () => q,
        eq: (c: string, v: unknown) => { filtros.push(["eq", c, v]); return q; },
        in: (c: string, v: unknown) => { filtros.push(["in", c, v]); return q; },
        gte: () => q, order: () => q, limit: () => q, is: () => q,
        maybeSingle: () => Promise.resolve({ data: filtrar()[0] ?? null, error: null }),
        insert: (linha: unknown) => {
          chamadas.push({ tabela, op: "insert", args: [linha] });
          return { select: () => ({ single: () => Promise.resolve({ data: { id: "D-novo" }, error: null }) }) };
        },
        upsert: (linha: unknown, opts: unknown) => {
          chamadas.push({ tabela, op: "upsert", args: [linha, opts] });
          return Promise.resolve({ error: null });
        },
        update: (linha: unknown) => {
          chamadas.push({ tabela, op: "update", args: [linha] });
          const u = { eq: () => u, is: () => u, then: (ok: (r: unknown) => unknown) => Promise.resolve({ error: null }).then(ok) };
          return u;
        },
        then: (ok: (r: unknown) => unknown) => Promise.resolve({ data: filtrar(), error: null }).then(ok),
      };
      function filtrar() {
        return (tabelas[tabela] ?? []).filter((linha) => filtros.every(([t, c, v]) => {
          const val = (linha as Record<string, unknown>)[c];
          return t === "eq" ? val === v : (v as unknown[]).includes(val);
        }));
      }
      return q;
    },
  };
  return { sb: sb as never, chamadas };
}

describe("buscarAvisosEmAtencao", () => {
  it("devolve os pendentes da pessoa, com nome e empresa do lead", async () => {
    const { sb } = bancoFalso({
      avisos_em_atencao: [AV({ id: "a1" })],
      leads: [{ id: "L1", name: "Carlos", nome_fantasia: "Empório Serra", company: null, razao_social: null }],
    });
    const r = await buscarAvisosEmAtencao(sb, { userId: "joao", admin: false });
    expect(r.itens).toEqual([expect.objectContaining({ id: "a1", nome: "Carlos", empresa: "Empório Serra", origem: "alerta" })]);
  });
  it("quem não atende no CRM nem é admin não lê", async () => {
    const { sb } = bancoFalso();
    await expect(buscarAvisosEmAtencao(sb, { userId: "arthur", admin: false })).rejects.toBeInstanceOf(SemPermissaoAlertaCiclo);
  });
});

describe("marcarAvisosVistos", () => {
  it("grava um 'visto' por aviso para quem clicou", async () => {
    const { sb, chamadas } = bancoFalso();
    await marcarAvisosVistos(sb, { userId: "joao", admin: false, ids: ["a1", "a2"], agora: new Date("2026-12-09T12:00:00Z") });
    expect(chamadas).toEqual([{
      tabela: "avisos_em_atencao_vistos", op: "upsert",
      args: [[
        { aviso_id: "a1", user_id: "joao", visto_em: "2026-12-09T12:00:00.000Z" },
        { aviso_id: "a2", user_id: "joao", visto_em: "2026-12-09T12:00:00.000Z" },
      ], { onConflict: "aviso_id,user_id", ignoreDuplicates: true }],
    }]);
  });
  it("lista vazia ou id estranho é recusado", async () => {
    const { sb } = bancoFalso();
    await expect(marcarAvisosVistos(sb, { userId: "joao", admin: false, ids: [], agora: new Date() })).rejects.toBeInstanceOf(AvisoInvalido);
  });
});

describe("criarCardDoAviso (o João escolhe onde o card fica)", () => {
  const semCard = AV({ id: "s", deal_id: null, precisa_card: true });
  const etapas = [
    { id: "S-AT-EM", pipeline_id: FUNIL_REPOSICAO.atacado, key: "em_atencao" },
    { id: "S-PL-EM", pipeline_id: FUNIL_REPOSICAO.private_label, key: "em_atencao" },
  ];

  it("cria o card de Reposição do funil escolhido, direto em 'Em atenção', e liga ao aviso", async () => {
    const { sb, chamadas } = bancoFalso({ avisos_em_atencao: [semCard], pipeline_stages: etapas });
    const r = await criarCardDoAviso(sb, { userId: "joao", admin: false, avisoId: "s", funil: "private_label", agora: new Date("2026-12-09T12:00:00Z") });
    expect(r).toEqual({ deal_id: "D-novo" });
    expect(chamadas[0]).toEqual({
      tabela: "deals", op: "insert",
      args: [{ lead_id: "L1", pipeline_id: FUNIL_REPOSICAO.private_label, stage_id: "S-PL-EM", stage: "em_atencao", title: "Reposição" }],
    });
    expect(chamadas[1]).toEqual({
      tabela: "avisos_em_atencao", op: "update",
      args: [{ deal_id: "D-novo", card_criado_em: "2026-12-09T12:00:00.000Z", card_criado_por: "joao" }],
    });
  });
  it("aviso que já tem card não cria outro", async () => {
    const { sb, chamadas } = bancoFalso({ avisos_em_atencao: [AV({ id: "s", deal_id: "D1", precisa_card: true })], pipeline_stages: etapas });
    expect(await criarCardDoAviso(sb, { userId: "joao", admin: false, avisoId: "s", funil: "atacado", agora: new Date() })).toEqual({ deal_id: "D1" });
    expect(chamadas).toEqual([]);
  });
  it("funil fora da lista é recusado", async () => {
    const { sb } = bancoFalso({ avisos_em_atencao: [semCard], pipeline_stages: etapas });
    await expect(criarCardDoAviso(sb, { userId: "joao", admin: false, avisoId: "s", funil: "consumo" as never, agora: new Date() }))
      .rejects.toBeInstanceOf(AvisoInvalido);
  });
});
