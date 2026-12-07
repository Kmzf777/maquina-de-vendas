import { describe, expect, it } from "vitest";
import { buscarAlertasDeCiclo, SemPermissaoAlertaCiclo, TETO_DA_LEITURA } from "@/lib/alerta-ciclo-leitura";

/**
 * Leitura do alerta de ciclo no servidor. Prova: quem pode ler (admin ou vendedor que atende no
 * CRM), que a função do banco é chamada uma vez e sem parâmetro vindo do navegador, que erro do
 * banco vira erro (nunca "lista vazia", que diria ao João que está tudo em dia) e o aviso de teto.
 */

const AGORA = new Date("2026-12-07T15:00:00Z");

function linhaDoBanco(leadId: string, ultimo: string) {
  return {
    lead_id: leadId, nome: "Carlos", empresa: "Empório", telefone: "5534988887777", segmento: "atacado",
    eh_pdm: false, opt_out: false, n_pedidos: 4,
    dias_pedido: ["2026-06-01", "2026-07-11", "2026-08-20", ultimo],
    valor_12m: "5000.50", card_id: "deal-1", card_funil: "atacado",
    ultimo_contato_em: null, adiar_ate: null, perdido_em: null,
  };
}

function bancoFalso(opcoes: { linhas?: unknown[]; erroRpc?: string; vendedores?: unknown[] } = {}) {
  const rpcs: Array<{ nome: string; args: unknown }> = [];
  const sb = {
    rpc(nome: string, args?: unknown) {
      rpcs.push({ nome, args });
      return Promise.resolve(
        opcoes.erroRpc ? { data: null, error: { message: opcoes.erroRpc } } : { data: opcoes.linhas ?? [], error: null },
      );
    },
    from() {
      const consulta = {
        select: () => consulta,
        then: (ok: (r: unknown) => unknown) => Promise.resolve({
          data: opcoes.vendedores ?? [
            { id: "joao", ativo: true, atende_no_crm: true },
            { id: "arthur", ativo: true, atende_no_crm: false },
          ],
          error: null,
        }).then(ok),
      };
      return consulta;
    },
  };
  return { sb: sb as never, rpcs };
}

describe("buscarAlertasDeCiclo", () => {
  it("vendedor que atende no CRM lê; a função do banco é chamada uma vez, sem argumento", async () => {
    const { sb, rpcs } = bancoFalso({ linhas: [linhaDoBanco("a", "2026-10-01")] });
    const r = await buscarAlertasDeCiclo(sb, { userId: "joao", admin: false, agora: AGORA });
    expect(rpcs).toEqual([{ nome: "alerta_de_ciclo_fatos", args: undefined }]);
    expect(r.papel).toBe("vendedor");
    expect(r.abertos.map((i) => i.lead_id)).toEqual(["a"]);
    expect(r.abertos[0].valor_12m).toBe(5000.5); // numeric do Postgres chega como texto
    expect(r.cortada).toBe(false);
  });
  it("admin lê mesmo sem ser vendedor", async () => {
    const { sb } = bancoFalso();
    const r = await buscarAlertasDeCiclo(sb, { userId: "rafael", admin: true, agora: AGORA });
    expect(r.papel).toBe("admin");
  });
  it("quem não atende no CRM (nem é admin) não lê", async () => {
    const { sb, rpcs } = bancoFalso();
    await expect(buscarAlertasDeCiclo(sb, { userId: "arthur", admin: false, agora: AGORA }))
      .rejects.toBeInstanceOf(SemPermissaoAlertaCiclo);
    await expect(buscarAlertasDeCiclo(sb, { userId: "estranho", admin: false, agora: AGORA }))
      .rejects.toBeInstanceOf(SemPermissaoAlertaCiclo);
    expect(rpcs).toHaveLength(0);
  });
  it("erro do banco vira erro, nunca lista vazia", async () => {
    const { sb } = bancoFalso({ erroRpc: "function alerta_de_ciclo_fatos does not exist" });
    await expect(buscarAlertasDeCiclo(sb, { userId: "joao", admin: false, agora: AGORA })).rejects.toThrow(/alerta_de_ciclo_fatos/);
  });
  it("bateu no teto da leitura: avisa que pode faltar cliente", async () => {
    const linhas = Array.from({ length: TETO_DA_LEITURA }, (_, i) => linhaDoBanco(`l${i}`, "2026-12-01"));
    const { sb } = bancoFalso({ linhas });
    const r = await buscarAlertasDeCiclo(sb, { userId: "joao", admin: false, agora: AGORA });
    expect(r.cortada).toBe(true);
  });
});
