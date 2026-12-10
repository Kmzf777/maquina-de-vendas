/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { lerDispensados, registrarFalhaLocal } from "@/lib/erro-envio-local";
import { useEnviosComErro } from "./use-envios-com-erro";
import { ATRASOS } from "@/lib/consulta-espalhada";

const ATRASO_ORIGINAL = ATRASOS.enviosComErro;

const DO_SERVIDOR = {
  id: "m1", conversation_id: "c1", lead_id: "l1", primeiro_nome: "Marcos", tipo: "texto", codigo: 131042,
  titulo: null, status: "failed", origem: "meta", created_at: "2026-12-08T11:45:00Z",
};

let corpo: unknown;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  ATRASOS.enviosComErro = 0; // a espera da 1ª consulta tem teste próprio (abaixo)
  corpo = { user_id: "joao", papel: "vendedor", envios: [DO_SERVIDOR] };
  fetchMock = vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(corpo) } as unknown as Response));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
  ATRASOS.enviosComErro = ATRASO_ORIGINAL;
});

describe("useEnviosComErro", () => {
  it("lê a rota e junta com as falhas na hora deste navegador", async () => {
    registrarFalhaLocal({ conversation_id: "c2", lead_id: "l2", primeiro_nome: "Ana", tipo: "audio", codigo: null });
    const { result } = renderHook(() => useEnviosComErro());
    await waitFor(() => expect(result.current.envios).toHaveLength(2));
    expect(fetchMock).toHaveBeenCalledWith("/api/me/envios-com-erro", expect.objectContaining({ cache: "no-store" }));
    expect(result.current.papel).toBe("vendedor");
    expect(result.current.envios.map((e) => e.id)).toContain("m1");
  });

  it("falha nova registrada depois aparece sem esperar a próxima consulta", async () => {
    const { result } = renderHook(() => useEnviosComErro());
    await waitFor(() => expect(result.current.envios).toHaveLength(1));
    act(() => {
      registrarFalhaLocal({ conversation_id: "c3", lead_id: "l3", primeiro_nome: "Bia", tipo: "texto", codigo: null });
    });
    expect(result.current.envios).toHaveLength(2);
  });

  it("'Ok, vi' grava por usuário e tira da tela", async () => {
    const { result } = renderHook(() => useEnviosComErro());
    await waitFor(() => expect(result.current.envios).toHaveLength(1));
    act(() => result.current.dispensar(["m1"]));
    expect(lerDispensados("joao").has("m1")).toBe(true);
    expect(result.current.dispensados.has("m1")).toBe(true);
  });

  it("rota fora do ar: mantém o que já tinha", async () => {
    const { result } = renderHook(() => useEnviosComErro());
    await waitFor(() => expect(result.current.envios).toHaveLength(1));
    fetchMock.mockImplementation(() => Promise.resolve({ ok: false, json: () => Promise.resolve({}) } as unknown as Response));
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    expect(result.current.envios).toHaveLength(1);
  });

  it("fatia 3: a 1ª consulta espera ATRASOS.enviosComErro e não sai com a aba escondida", async () => {
    ATRASOS.enviosComErro = 4000;
    vi.useFakeTimers();
    renderHook(() => useEnviosComErro());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3999);
    });
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
  });
});
