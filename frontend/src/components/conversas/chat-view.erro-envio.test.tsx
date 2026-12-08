/**
 * @vitest-environment jsdom
 *
 * H83 (08/12/2026): envio que falha "na hora" sumia calado. A rota /send devolvia 500, a
 * bolha saía e o texto voltava ao campo sem aviso; se o João já tinha trocado de conversa,
 * ele não via nada e o cliente ficava sem resposta. Agora a falha vai para o pop-up global.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import type { Conversation } from "@/lib/types";
import { lerFalhasLocais, registrarFalhaLocal } from "@/lib/erro-envio-local";

vi.mock("@/hooks/use-realtime-messages", () => ({
  useRealtimeMessages: () => ({
    messages: [], loading: false, refetch: () => Promise.resolve(), hasMore: false, loadOlder: () => {}, loadingOlder: false,
  }),
}));

vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    from: () => ({
      select: () => ({ eq: () => ({ order: () => ({ limit: () => ({ maybeSingle: () => Promise.resolve({ data: null }) }) }) }) }),
    }),
  }),
}));

import { ChatView } from "./chat-view";

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {};
});

const conversa: Conversation = {
  id: "conv-pedro", lead_id: "lead-pedro", channel_id: "chan-1", stage: "secretaria", status: "open",
  last_msg_at: new Date().toISOString(), created_at: new Date().toISOString(), agent_profile_id: null,
  last_message_text: null, unread_count: 0, last_customer_message_at: new Date().toISOString(),
  whatsapp_window_expires_at: null, followup_enabled: true, first_seller_response_at: null, last_seller_response_at: null,
  leads: { id: "lead-pedro", name: "pedro henrique", phone: "5534988860000", opt_out: false } as Conversation["leads"],
  channels: { id: "chan-1", name: "Comercial", phone: "5534000000000", provider: "meta_cloud", agent_profile_id: null },
};

const props = { tags: [], aiEnabled: false, onToggleAi: () => {}, followupEnabled: false, onToggleFollowup: () => {} };

let respostaSend: () => Promise<Response>;

beforeEach(() => {
  respostaSend = () => Promise.resolve({ ok: true, json: () => Promise.resolve({ status: "sent" }) } as unknown as Response);
  vi.stubGlobal("fetch", vi.fn((url: string) =>
    String(url).endsWith("/send")
      ? respostaSend()
      : Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as unknown as Response),
  ));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

function enviar(container: HTMLElement, texto: string) {
  const campo = container.querySelector("textarea") as HTMLTextAreaElement;
  fireEvent.change(campo, { target: { value: texto } });
  fireEvent.keyDown(campo, { key: "Enter", shiftKey: false });
  return campo;
}

describe("ChatView: falha de envio vai para o pop-up (H83)", () => {
  it("Meta recusa na hora: registra a falha com o código, primeiro nome e tipo; o texto volta ao campo", async () => {
    respostaSend = () => Promise.resolve({
      ok: false, status: 500,
      json: () => Promise.resolve({ error: 'Meta API error: {"error":{"message":"(#131047) Re-engagement message","code":131047}}' }),
    } as unknown as Response);
    const { container } = render(<ChatView conversation={conversa} {...props} />);
    const campo = enviar(container, "bom dia");

    await waitFor(() => expect(lerFalhasLocais()).toHaveLength(1));
    expect(lerFalhasLocais()[0]).toMatchObject({
      conversation_id: "conv-pedro", lead_id: "lead-pedro", primeiro_nome: "Pedro", tipo: "texto", codigo: 131047, http: 500,
    });
    expect(campo.value).toBe("bom dia");
  });

  it("sem rede: registra a falha como rede", async () => {
    respostaSend = () => Promise.reject(new TypeError("Failed to fetch"));
    const { container } = render(<ChatView conversation={conversa} {...props} />);
    enviar(container, "bom dia");
    await waitFor(() => expect(lerFalhasLocais()).toHaveLength(1));
    expect(lerFalhasLocais()[0]).toMatchObject({ rede: true, codigo: null });
  });

  it("envio que deu certo limpa as falhas na hora daquela conversa", async () => {
    registrarFalhaLocal({ conversation_id: "conv-pedro", lead_id: "lead-pedro", primeiro_nome: "Pedro", tipo: "texto", codigo: null });
    const { container } = render(<ChatView conversation={conversa} {...props} />);
    enviar(container, "bom dia");
    await waitFor(() => expect(lerFalhasLocais()).toEqual([]));
  });
});
