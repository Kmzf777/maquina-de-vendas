import { describe, expect, it } from "vitest";
import { buscarEnviosComErro, JANELA_DIAS } from "./envios-com-erro";

type Chamada = [string, ...unknown[]];
type Tabelas = Record<string, (chamadas: Chamada[]) => unknown[]>;

/** Dublê do client do Supabase: toda chamada encadeia; `await` devolve as linhas da tabela. */
function sbFalso(tabelas: Tabelas, registro: { tabela: string; chamadas: Chamada[] }[] = []) {
  return {
    from(tabela: string) {
      const chamadas: Chamada[] = [];
      registro.push({ tabela, chamadas });
      const proxy: unknown = new Proxy({}, {
        get(_t, prop: string) {
          if (prop === "then") {
            return (ok: (v: unknown) => unknown) =>
              Promise.resolve({ data: (tabelas[tabela] ?? (() => []))(chamadas), error: null }).then(ok);
          }
          return (...args: unknown[]) => {
            chamadas.push([prop, ...args]);
            return proxy;
          };
        },
      });
      return proxy;
    },
  };
}

const JOAO = "1c3c78ed-0000-0000-0000-000000000001";
const ARTHUR = "c504390c-0000-0000-0000-000000000002";
const AGORA = new Date("2026-12-08T12:00:00Z");

/** Mensagens: as falhas (pedido com 'failed') e as entregues (pedido sem 'failed'). */
function mensagens(falhas: unknown[], entregues: unknown[] = []) {
  return (chamadas: Chamada[]) => {
    const statusPedido = chamadas.find((c) => c[0] === "in" && c[1] === "delivery_status")?.[2] as string[] | undefined;
    return statusPedido?.includes("failed") ? falhas : entregues;
  };
}

function falha(id: string, conv: string, lead: string, criada: string, extra: Record<string, unknown> = {}) {
  return {
    id, conversation_id: conv, lead_id: lead, created_at: criada, message_type: null,
    delivery_status: "failed",
    metadata: { delivery_error: { code: 131042, title: "Business eligibility payment issue" } },
    ...extra,
  };
}

function base(extra: Partial<Tabelas> = {}): Tabelas {
  return {
    channels: () => [
      { id: "canal-joao", owner_user_id: JOAO },
      { id: "canal-arthur", owner_user_id: ARTHUR },
      { id: "canal-valeria", owner_user_id: null },
    ],
    conversations: () => [
      { id: "c1", channel_id: "canal-joao" },
      { id: "c2", channel_id: "canal-arthur" },
    ],
    leads: () => [
      { id: "l1", name: "marcos antônio da silva" },
      { id: "l2", name: "Ana Paula" },
    ],
    messages: mensagens([
      falha("m1", "c1", "l1", "2026-12-08T11:45:00Z"),
      falha("m2", "c2", "l2", "2026-12-08T11:50:00Z", { message_type: "audio", metadata: { delivery_error: { code: 131053 } } }),
    ]),
    ...extra,
  } as Tabelas;
}

describe("buscarEnviosComErro", () => {
  it("vendedor: só as falhas do número dele, com primeiro nome, tipo e código", async () => {
    const r = await buscarEnviosComErro(sbFalso(base()) as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.papel).toBe("vendedor");
    expect(r.envios).toHaveLength(1);
    expect(r.envios[0]).toMatchObject({
      id: "m1", conversation_id: "c1", lead_id: "l1", primeiro_nome: "Marcos",
      tipo: "texto", codigo: 131042, titulo: "Business eligibility payment issue",
      status: "failed", origem: "meta", created_at: "2026-12-08T11:45:00Z",
    });
    // Só o primeiro nome sai do servidor.
    expect(JSON.stringify(r)).not.toContain("silva");
  });

  it("admin: as falhas de todos os números", async () => {
    const r = await buscarEnviosComErro(sbFalso(base()) as never, { userId: "rafa", admin: true, agora: AGORA });
    expect(r.papel).toBe("admin");
    expect(r.envios.map((e) => e.id).sort()).toEqual(["m1", "m2"]);
    expect(r.envios.find((e) => e.id === "m2")).toMatchObject({ tipo: "audio", codigo: 131053 });
  });

  it("usuário sem número: lista vazia e não lê mensagens", async () => {
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    const r = await buscarEnviosComErro(sbFalso(base(), registro) as never, { userId: "ninguem", admin: false, agora: AGORA });
    expect(r.envios).toEqual([]);
    expect(registro.some((x) => x.tabela === "messages")).toBe(false);
  });

  it("pede só envio do vendedor, com falha ou sem confirmação, nos últimos JANELA_DIAS dias", async () => {
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    await buscarEnviosComErro(sbFalso(base(), registro) as never, { userId: JOAO, admin: false, agora: AGORA });
    const pedido = registro.find((x) => x.tabela === "messages")!.chamadas;
    expect(pedido).toContainEqual(["eq", "role", "assistant"]);
    expect(pedido).toContainEqual(["eq", "sent_by", "seller"]);
    expect(pedido).toContainEqual(["in", "delivery_status", ["failed", "undelivered"]]);
    const desde = new Date(AGORA.getTime() - JANELA_DIAS * 86_400_000).toISOString();
    expect(pedido).toContainEqual(["gte", "created_at", desde]);
    expect(JANELA_DIAS).toBe(30); // Rafael, 09/12 ("17 B"): olhar 30 dias para trás
  });

  it("some sozinho quando o vendedor mandou depois, na mesma conversa, algo que a Meta aceitou", async () => {
    const tabelas = base({
      messages: mensagens(
        [falha("m1", "c1", "l1", "2026-12-08T11:45:00Z")],
        [{ conversation_id: "c1", created_at: "2026-12-08T11:47:00Z" }],
      ),
    });
    const r = await buscarEnviosComErro(sbFalso(tabelas) as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.envios).toEqual([]);
  });

  it("mensagem entregue ANTES da falha não apaga a falha", async () => {
    const tabelas = base({
      messages: mensagens(
        [falha("m1", "c1", "l1", "2026-12-08T11:45:00Z")],
        [{ conversation_id: "c1", created_at: "2026-12-08T11:40:00Z" }],
      ),
    });
    const r = await buscarEnviosComErro(sbFalso(tabelas) as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.envios.map((e) => e.id)).toEqual(["m1"]);
  });

  it("a conferência do reenvio olha só envio do vendedor aceito pela Meta", async () => {
    const registro: { tabela: string; chamadas: Chamada[] }[] = [];
    await buscarEnviosComErro(sbFalso(base(), registro) as never, { userId: JOAO, admin: false, agora: AGORA });
    const pedidos = registro.filter((x) => x.tabela === "messages").map((x) => x.chamadas);
    const reenvio = pedidos.find((p) => p.some((c) => c[0] === "in" && c[1] === "conversation_id"));
    expect(reenvio).toBeDefined();
    expect(reenvio).toContainEqual(["eq", "sent_by", "seller"]);
    expect(reenvio).toContainEqual(["in", "delivery_status", ["accepted", "sent", "delivered", "read"]]);
  });

  it("modelo mandado à mão aparece como 'modelo'; undelivered sem código", async () => {
    const tabelas = base({
      messages: mensagens([
        falha("m1", "c1", "l1", "2026-12-08T11:45:00Z", { metadata: { template: true, template_name: "continuar_conversa", delivery_error: { code: 131042 } } }),
        falha("m3", "c1", "l1", "2026-12-08T11:46:00Z", { delivery_status: "undelivered", metadata: null }),
      ]),
    });
    const r = await buscarEnviosComErro(sbFalso(tabelas) as never, { userId: JOAO, admin: false, agora: AGORA });
    expect(r.envios.find((e) => e.id === "m1")).toMatchObject({ tipo: "modelo" });
    expect(r.envios.find((e) => e.id === "m3")).toMatchObject({ status: "undelivered", codigo: null });
  });
});
