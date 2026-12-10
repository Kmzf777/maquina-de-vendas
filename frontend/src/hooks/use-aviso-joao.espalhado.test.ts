/**
 * @vitest-environment jsdom
 *
 * Fatia 3 da S18: o aviso "João, leia" não consulta /api/me/pendencias no mesmo instante em
 * que a tela abre (rajada de renovação do login), nem com a aba escondida.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";
import { ATRASOS } from "@/lib/consulta-espalhada";
import { useAvisoJoao } from "./use-aviso-joao";

vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

let fetchMock: ReturnType<typeof vi.fn>;
let escondida = false;

beforeEach(() => {
  vi.useFakeTimers();
  escondida = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => escondida });
  fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ total: 0, itens: [] }) }));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
});

function pedidosDaFila() {
  return fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/me/pendencias").length;
}

describe("useAvisoJoao: consultas espalhadas", () => {
  it("a 1ª consulta espera ATRASOS.avisoJoao", async () => {
    renderHook(() => useAvisoJoao());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATRASOS.avisoJoao - 1);
    });
    expect(pedidosDaFila()).toBe(0);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(pedidosDaFila()).toBe(1);
  });

  it("com a aba escondida não consulta; ao voltar, consulta uma vez", async () => {
    escondida = true;
    renderHook(() => useAvisoJoao());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60_000);
    });
    expect(pedidosDaFila()).toBe(0);
    escondida = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("focus"));
      await vi.advanceTimersByTimeAsync(ATRASOS.avisoJoao);
    });
    expect(pedidosDaFila()).toBe(1);
  });
});
