import { describe, expect, it } from "vitest";
import { buscarFilaDoDia } from "@/lib/fila-do-dia-leitura";

/**
 * Leitura da fila no servidor. O que importa provar aqui é a permissão (N53): o id que vai
 * para o banco é decidido pelo login, não pelo que o navegador pediu.
 */

const AGORA = new Date("2026-12-07T14:00:00Z");

function linhaDoBanco(leadId: string, vendedorId: string) {
  return {
    vendedor_id: vendedorId, lead_id: leadId, nome: "Carlos Souza", empresa: "Empório", telefone: "5534988887777",
    segmento: "atacado", conversa_id: null, cliente_por_ultimo: false, ultima_do_cliente_em: null,
    ultima_do_cliente: null, repasse_em: new Date(AGORA.getTime() - 3_600_000).toISOString(),
    repasse_motivo: "pediu_vendedor", repasse_preso: false, orcamento_em: null, orcamento_valor: null,
    orcamento_numero: null,
  };
}

function bancoFalso(opcoes: { linhas?: unknown[]; erroRpc?: string } = {}) {
  const rpcs: Array<{ nome: string; args: Record<string, unknown> }> = [];
  const tabelas: Record<string, unknown[]> = {
    vendedores: [
      { id: "joao", nome: "João Brás", ativo: true, atende_no_crm: true },
      { id: "arthur", nome: "Arthur", ativo: true, atende_no_crm: false },
    ],
    sla_seller_config: [{ user_id: "joao", window_start_minute: 600, window_end_minute: 960, active_weekdays: [1, 2, 3, 4, 5] }],
    sla_overrides: [],
  };
  const sb = {
    rpc(nome: string, args: Record<string, unknown>) {
      rpcs.push({ nome, args });
      return Promise.resolve(
        opcoes.erroRpc ? { data: null, error: { message: opcoes.erroRpc } } : { data: opcoes.linhas ?? [], error: null },
      );
    },
    from(tabela: string) {
      const consulta = {
        select: () => consulta,
        eq: () => consulta,
        then: (resolve: (r: { data: unknown[]; error: null }) => unknown) =>
          Promise.resolve({ data: tabelas[tabela] ?? [], error: null }).then(resolve),
      };
      return consulta;
    },
  };
  return { sb, rpcs };
}

describe("buscarFilaDoDia", () => {
  it("vendedor: o banco é consultado com o id do login, mesmo pedindo a fila de outro", async () => {
    const { sb, rpcs } = bancoFalso({ linhas: [linhaDoBanco("l1", "joao")] });
    const fila = await buscarFilaDoDia(sb as never, { userId: "joao", admin: false, pedido: "arthur", agora: AGORA });
    expect(rpcs).toEqual([{ nome: "fila_do_dia", args: { p_vendedor: "joao" } }]);
    expect(fila.papel).toBe("vendedor");
    expect(fila.vendedor_id).toBe("joao");
  });

  it("vendedor: linha de outro vendedor que viesse do banco é descartada", async () => {
    const { sb } = bancoFalso({ linhas: [linhaDoBanco("meu", "joao"), linhaDoBanco("alheio", "arthur")] });
    const fila = await buscarFilaDoDia(sb as never, { userId: "joao", admin: false, pedido: "todos", agora: AGORA });
    expect(fila.itens.map((i) => i.lead_id)).toEqual(["meu"]);
  });

  it("admin sem pedido: fila de todos (p_vendedor nulo)", async () => {
    const { sb, rpcs } = bancoFalso({ linhas: [linhaDoBanco("a", "joao"), linhaDoBanco("b", "arthur")] });
    const fila = await buscarFilaDoDia(sb as never, { userId: "rafa", admin: true, pedido: null, agora: AGORA });
    expect(rpcs[0].args).toEqual({ p_vendedor: null });
    expect(fila.papel).toBe("admin");
    expect(fila.vendedor_id).toBeNull();
    expect(fila.itens).toHaveLength(2);
  });

  it("admin pede um vendedor: só a dele", async () => {
    const { sb, rpcs } = bancoFalso({ linhas: [linhaDoBanco("a", "joao")] });
    await buscarFilaDoDia(sb as never, { userId: "rafa", admin: true, pedido: "joao", agora: AGORA });
    expect(rpcs[0].args).toEqual({ p_vendedor: "joao" });
  });

  it("devolve itens já classificados, contagem por grupo, atrasados e os vendedores do seletor", async () => {
    const { sb } = bancoFalso({ linhas: [linhaDoBanco("a", "joao")] });
    const fila = await buscarFilaDoDia(sb as never, { userId: "rafa", admin: true, pedido: null, agora: AGORA });
    expect(fila.itens[0]).toMatchObject({ lead_id: "a", grupo: "repasse_novo", acao: "abrir_conversa", atrasado: true });
    expect(fila.contagem.repasse_novo).toBe(1);
    expect(fila.atrasados).toBe(1);
    // Só quem atende no CRM aparece no seletor.
    expect(fila.vendedores).toEqual([{ id: "joao", nome: "João Brás" }]);
  });

  it("erro do banco vira exceção (a rota responde 500)", async () => {
    const { sb } = bancoFalso({ erroRpc: "boom" });
    await expect(
      buscarFilaDoDia(sb as never, { userId: "joao", admin: false, pedido: null, agora: AGORA }),
    ).rejects.toThrow();
  });
});
