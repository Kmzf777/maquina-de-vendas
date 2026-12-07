/**
 * @vitest-environment jsdom
 *
 * S13 (H11, 07/12/2026): o botão da faixa de avisos mostra o texto que o guia do João manda
 * clicar, "Ativar avisos de lead novo". Antes o texto visível era só "Ativar" (o nome
 * inteiro existia apenas para leitor de tela).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const estado = vi.hoisted(() => ({ atual: null as unknown }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("@/hooks/use-repasses-pendentes", () => ({ useRepassesPendentes: () => estado.atual }));

import { RepassePopup } from "./repasse-popup";

afterEach(cleanup);

describe("RepassePopup — faixa de avisos", () => {
  it("o texto visível do botão é 'Ativar avisos de lead novo'", () => {
    estado.atual = {
      popups: [], esperando: [], fora: 0, mostrarResumo: false, recebeRepasse: true, agoraMs: Date.now(),
      permissao: "default", adiar: vi.fn(), reconhecerResumo: vi.fn(), pedirPermissao: vi.fn(),
    };
    render(<RepassePopup />);
    const botao = screen.getByRole("button", { name: "Ativar avisos de lead novo" });
    expect(botao.textContent?.trim()).toBe("Ativar avisos de lead novo");
    expect(screen.getByRole("button", { name: "Agora não" })).toBeTruthy();
  });
});
