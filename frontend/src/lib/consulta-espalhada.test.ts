/**
 * @vitest-environment jsdom
 *
 * Fatia 3 da S18 (10/12/2026): o João abre o CRM com o login vencido e ~16 chamadas saem no
 * mesmo segundo; cada uma tenta renovar o mesmo token e o Supabase devolve 409 ("Too many
 * concurrent token refresh requests"; rajadas em 27/11 e 10/12). Os pop-ups que só leem
 * (aviso "João, leia" e envio com erro) passam a esperar alguns segundos, não consultam com a
 * aba escondida e, na volta à aba, agendam UMA consulta.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { agendarConsulta, ATRASOS } from "./consulta-espalhada";

let escondida = false;

beforeEach(() => {
  vi.useFakeTimers();
  escondida = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => escondida });
});

afterEach(() => {
  vi.useRealTimers();
});

function mostrar() {
  escondida = false;
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("agendarConsulta", () => {
  it("a primeira consulta espera o atraso, não sai no mesmo instante", () => {
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 3000, intervaloMs: 20_000 });
    expect(consultar).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2999);
    expect(consultar).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(consultar).toHaveBeenCalledTimes(1);
    parar();
  });

  it("depois segue no intervalo", () => {
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 1000, intervaloMs: 20_000 });
    vi.advanceTimersByTime(1000 + 20_000 * 2);
    expect(consultar).toHaveBeenCalledTimes(3);
    parar();
  });

  it("com a aba escondida não consulta, nem a primeira", () => {
    escondida = true;
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 1000, intervaloMs: 20_000 });
    vi.advanceTimersByTime(1000 + 20_000 * 3);
    expect(consultar).not.toHaveBeenCalled();
    parar();
  });

  it("voltar à aba agenda uma consulta, depois do atraso", () => {
    escondida = true;
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 2000, intervaloMs: 60_000 });
    vi.advanceTimersByTime(5000);
    mostrar();
    expect(consultar).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2000);
    expect(consultar).toHaveBeenCalledTimes(1);
    parar();
  });

  it("foco e visibilidade juntos na volta viram UMA consulta só", () => {
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 2000, intervaloMs: 60_000 });
    vi.advanceTimersByTime(2000);
    consultar.mockClear();
    mostrar();
    window.dispatchEvent(new Event("focus"));
    window.dispatchEvent(new Event("focus"));
    vi.advanceTimersByTime(2000);
    expect(consultar).toHaveBeenCalledTimes(1);
    parar();
  });

  it("parar desliga tudo: relógio, espera e ouvintes", () => {
    const consultar = vi.fn();
    const parar = agendarConsulta(consultar, { atrasoMs: 1000, intervaloMs: 5000 });
    parar();
    mostrar();
    window.dispatchEvent(new Event("focus"));
    vi.advanceTimersByTime(60_000);
    expect(consultar).not.toHaveBeenCalled();
  });

  it("atrasos diferentes por pop-up, para não saírem juntos", () => {
    expect(ATRASOS.avisoJoao).toBeGreaterThan(0);
    expect(ATRASOS.enviosComErro).toBeGreaterThan(ATRASOS.avisoJoao);
  });
});
