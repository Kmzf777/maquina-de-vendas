/**
 * @vitest-environment jsdom
 *
 * S5 (05/12/2026): o cabeçalho da conversa ganha o seletor de segmento e o botão "Lead bom".
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/supabase/client", () => ({ createClient: () => ({}) }));

import { ChatHeader } from "./chat-header";
import type { Conversation } from "@/lib/types";

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn(async () => ({
    ok: true, status: 200,
    json: async () => ({ lead_bom: false, segmento: "atacado", segmento_fonte: null }),
  }));
  global.fetch = fetchMock as unknown as typeof fetch;
});
afterEach(cleanup);

function abrir(leads: Record<string, unknown> | null) {
  return render(
    <ChatHeader
      conversation={{ id: "conv-a", leads, channels: { name: "NUMERO JOAO", mode: "human" } } as unknown as Conversation}
      tags={[]}
      aiEnabled={false}
      onToggleAi={vi.fn()}
      followupEnabled
      onToggleFollowup={vi.fn()}
    />,
  );
}

describe("ChatHeader — lead bom e segmento", () => {
  it("mostra os dois controles, antes de 'Finalizar Conversa'", async () => {
    abrir({ id: "lead-a", name: "Vida Natural", phone: "5531999990000" });
    const leadBom = await screen.findByRole("button", { name: "Lead bom" });
    const segmento = screen.getByRole("button", { name: "Segmento do lead" });
    const finalizar = screen.getByRole("button", { name: "Finalizar Conversa" });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/leads/lead-a/classificacao");
    expect(segmento.compareDocumentPosition(leadBom) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(leadBom.compareDocumentPosition(finalizar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("conversa sem lead: nenhum controle e nenhuma chamada", async () => {
    abrir(null);
    await waitFor(() => expect(screen.getByRole("button", { name: "Finalizar Conversa" })).toBeTruthy());
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Lead bom" })).toBeNull();
  });
});
