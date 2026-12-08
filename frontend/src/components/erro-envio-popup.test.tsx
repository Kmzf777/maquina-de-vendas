/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { EnvioComErro } from "@/lib/erro-envio";

const push = vi.hoisted(() => vi.fn());
const estado = vi.hoisted(() => ({ atual: null as unknown }));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
vi.mock("@/hooks/use-envios-com-erro", () => ({ useEnviosComErro: () => estado.atual }));

import { ErroEnvioPopup } from "./erro-envio-popup";

const AGORA = Date.parse("2026-12-08T12:00:00Z");

function envio(id: string, extra: Partial<EnvioComErro> = {}): EnvioComErro {
  return {
    id, conversation_id: `conv-${id}`, lead_id: `lead-${id}`, primeiro_nome: "Marcos", tipo: "texto",
    codigo: 131047, titulo: null, status: "failed", origem: "meta", created_at: "2026-12-08T11:50:00Z",
    ...extra,
  };
}

function hook(envios: EnvioComErro[], parcial: Record<string, unknown> = {}) {
  estado.atual = { envios, papel: "vendedor", dispensados: new Set<string>(), agoraMs: AGORA, dispensar: vi.fn(), ...parcial };
  return estado.atual as { dispensar: ReturnType<typeof vi.fn> };
}

beforeEach(() => hook([]));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("ErroEnvioPopup", () => {
  it("sem erro não desenha nada", () => {
    const { container } = render(<ErroEnvioPopup />);
    expect(container.textContent).toBe("");
  });

  it("um erro: título, primeiro nome, tipo, motivo e há quanto tempo", () => {
    hook([envio("a", { tipo: "audio", codigo: 131053 })]);
    render(<ErroEnvioPopup />);
    expect(screen.getByText("Mensagem não enviada")).toBeTruthy();
    expect(screen.getByText("Marcos")).toBeTruthy();
    expect(screen.getByText(/Áudio/)).toBeTruthy();
    expect(screen.getByText("O arquivo não subiu para o WhatsApp. Grave ou anexe de novo.")).toBeTruthy();
    expect(screen.getByText("há 10 min")).toBeTruthy();
  });

  it("vários com o mesmo motivo de pagamento: um cartão, motivo uma vez", () => {
    hook([envio("a", { codigo: 131042 }), envio("b", { codigo: 131042, primeiro_nome: "Ana" })]);
    render(<ErroEnvioPopup />);
    expect(screen.getByText("2 mensagens não enviadas")).toBeTruthy();
    expect(screen.getAllByText("Problema de pagamento da conta do WhatsApp. Avise o Rafael.")).toHaveLength(1);
    expect(screen.getByText("Ana")).toBeTruthy();
  });

  it("'Abrir conversa' leva à conversa do lead sem dispensar o aviso", () => {
    const h = hook([envio("a")]);
    render(<ErroEnvioPopup />);
    fireEvent.click(screen.getByRole("button", { name: "Abrir conversa" }));
    expect(push).toHaveBeenCalledWith("/conversas?lead_id=lead-a");
    expect(h.dispensar).not.toHaveBeenCalled();
  });

  it("'Ok, vi' dispensa todos os que estão no cartão", () => {
    const h = hook([envio("a"), envio("b")]);
    render(<ErroEnvioPopup />);
    fireEvent.click(screen.getByRole("button", { name: "Ok, vi" }));
    expect(h.dispensar).toHaveBeenCalledWith(["a", "b"]);
  });

  it("dispensados não aparecem", () => {
    hook([envio("a")], { dispensados: new Set(["a"]) });
    const { container } = render(<ErroEnvioPopup />);
    expect(container.textContent).toBe("");
  });

  it("mais de 5: mostra 5 e diz quantos faltam", () => {
    hook(Array.from({ length: 7 }, (_, i) => envio(`e${i}`)));
    render(<ErroEnvioPopup />);
    expect(screen.getAllByRole("button", { name: "Abrir conversa" })).toHaveLength(5);
    expect(screen.getByText("e mais 2")).toBeTruthy();
  });

  it("nunca puxa o foco: nenhum autoFocus e não é diálogo modal", () => {
    hook([envio("a")]);
    const { container } = render(<ErroEnvioPopup />);
    expect(container.querySelector("[autofocus]")).toBeNull();
    expect(container.querySelector('[aria-modal="true"]')).toBeNull();
    expect(document.activeElement).toBe(document.body);
  });
});
