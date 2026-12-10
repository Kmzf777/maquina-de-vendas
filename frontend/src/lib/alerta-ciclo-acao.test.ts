import { describe, expect, it } from "vitest";
import {
  eventoDaAcao, registrarAcaoDoAlerta, validarAcao, AcaoInvalida, MOTIVOS_PERDIDO, ADIAR_MAXIMO_DIAS,
} from "@/lib/alerta-ciclo-acao";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";

/**
 * Botões do alerta de ciclo (H64: "Falei com ele", "Adiar até…", "Perdido" com motivo). Cada um
 * vira UMA linha em `lead_events` (`event_type = 'alerta_ciclo'`), que a função do banco lê.
 */

const AGORA = new Date("2026-12-08T15:00:00Z"); // 08/12 12h em Brasília
const LEAD = "6f1c2d3e-0000-4000-8000-000000000001";

describe("validarAcao", () => {
  it("'Falei com ele' só precisa do lead", () => {
    expect(validarAcao({ lead_id: LEAD, acao: "contato" }, AGORA)).toEqual({ lead_id: LEAD, acao: "contato" });
  });
  it("'Adiar até…' exige data futura, em até 180 dias", () => {
    expect(validarAcao({ lead_id: LEAD, acao: "adiar", ate: "2026-12-20" }, AGORA))
      .toEqual({ lead_id: LEAD, acao: "adiar", ate: "2026-12-20" });
    expect(() => validarAcao({ lead_id: LEAD, acao: "adiar" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao({ lead_id: LEAD, acao: "adiar", ate: "2026-12-08" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao({ lead_id: LEAD, acao: "adiar", ate: "20/12/2026" }, AGORA)).toThrow(AcaoInvalida);
    expect(ADIAR_MAXIMO_DIAS).toBe(180);
    expect(() => validarAcao({ lead_id: LEAD, acao: "adiar", ate: "2027-07-01" }, AGORA)).toThrow(AcaoInvalida);
  });
  it("'Perdido' exige um motivo da lista; 'Outro' exige o texto", () => {
    expect(validarAcao({ lead_id: LEAD, acao: "perdido", motivo: MOTIVOS_PERDIDO[0].codigo }, AGORA))
      .toEqual({ lead_id: LEAD, acao: "perdido", motivo: MOTIVOS_PERDIDO[0].codigo });
    expect(() => validarAcao({ lead_id: LEAD, acao: "perdido" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao({ lead_id: LEAD, acao: "perdido", motivo: "inventado" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao({ lead_id: LEAD, acao: "perdido", motivo: "outro" }, AGORA)).toThrow(AcaoInvalida);
    expect(validarAcao({ lead_id: LEAD, acao: "perdido", motivo: "outro", detalhe: "  mudou de ramo  " }, AGORA))
      .toEqual({ lead_id: LEAD, acao: "perdido", motivo: "outro", detalhe: "mudou de ramo" });
  });
  it("recusa ação desconhecida e lead que não é id", () => {
    expect(() => validarAcao({ lead_id: LEAD, acao: "apagar" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao({ lead_id: "1 or 1=1", acao: "contato" }, AGORA)).toThrow(AcaoInvalida);
    expect(() => validarAcao(null, AGORA)).toThrow(AcaoInvalida);
  });
});

describe("eventoDaAcao", () => {
  it("monta a linha de lead_events que a função do banco lê", () => {
    expect(eventoDaAcao({ lead_id: LEAD, acao: "adiar", ate: "2026-12-20" }, { userId: "joao", agora: AGORA })).toEqual({
      lead_id: LEAD,
      event_type: "alerta_ciclo",
      new_value: "adiar",
      metadata: { ate: "2026-12-20", por: "joao" },
      occurred_at: AGORA.toISOString(),
      source: "crm_alerta_ciclo",
    });
    expect(eventoDaAcao({ lead_id: LEAD, acao: "perdido", motivo: "outro", detalhe: "x" }, { userId: "joao", agora: AGORA }).metadata)
      .toEqual({ motivo: "outro", detalhe: "x", por: "joao" });
  });
});

function bancoFalso(opcoes: { erroInsert?: string } = {}) {
  const inseridos: unknown[] = [];
  const sb = {
    from(tabela: string) {
      if (tabela === "vendedores") {
        const consulta = {
          select: () => consulta,
          then: (ok: (r: unknown) => unknown) => Promise.resolve({
            data: [{ id: "joao", ativo: true, atende_no_crm: true }, { id: "arthur", ativo: true, atende_no_crm: false }],
            error: null,
          }).then(ok),
        };
        return consulta;
      }
      return {
        insert(linha: unknown) {
          inseridos.push({ tabela, linha });
          return Promise.resolve(opcoes.erroInsert ? { error: { message: opcoes.erroInsert } } : { error: null });
        },
      };
    },
  };
  return { sb: sb as never, inseridos };
}

describe("registrarAcaoDoAlerta", () => {
  it("o João grava uma linha só em lead_events", async () => {
    const { sb, inseridos } = bancoFalso();
    await registrarAcaoDoAlerta(sb, { userId: "joao", admin: false, corpo: { lead_id: LEAD, acao: "contato" }, agora: AGORA });
    expect(inseridos).toEqual([{
      tabela: "lead_events",
      linha: expect.objectContaining({ lead_id: LEAD, event_type: "alerta_ciclo", new_value: "contato" }),
    }]);
  });
  it("quem não atende no CRM não grava; corpo inválido não grava", async () => {
    const { sb, inseridos } = bancoFalso();
    await expect(registrarAcaoDoAlerta(sb, { userId: "arthur", admin: false, corpo: { lead_id: LEAD, acao: "contato" }, agora: AGORA }))
      .rejects.toBeInstanceOf(SemPermissaoAlertaCiclo);
    await expect(registrarAcaoDoAlerta(sb, { userId: "joao", admin: false, corpo: { lead_id: LEAD, acao: "x" }, agora: AGORA }))
      .rejects.toBeInstanceOf(AcaoInvalida);
    expect(inseridos).toHaveLength(0);
  });
  it("admin grava; erro do banco vira erro", async () => {
    const { sb } = bancoFalso({ erroInsert: "falhou" });
    await expect(registrarAcaoDoAlerta(sb, { userId: "rafael", admin: true, corpo: { lead_id: LEAD, acao: "contato" }, agora: AGORA }))
      .rejects.toThrow(/falhou/);
  });
});
