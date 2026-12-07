/**
 * @vitest-environment jsdom
 *
 * S13 (H11, 07/12/2026): o menu de ramo fecha com Esc e clicando fora, mesmo quando o
 * elemento clicado segura o evento (a lista de mensagens faz isso).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { SegmentoSelector } from "./segmento-selector";

afterEach(cleanup);

function abrir(onEscolher = vi.fn()) {
  render(
    <div>
      <SegmentoSelector segmento="atacado" onEscolher={onEscolher} />
      <div data-testid="fora" onMouseDown={(e) => e.stopPropagation()} onPointerDown={(e) => e.stopPropagation()}>
        conversa
      </div>
    </div>,
  );
  const botao = screen.getByRole("button", { name: "Segmento do lead" });
  fireEvent.click(botao);
  expect(screen.getByRole("menu")).toBeTruthy();
  return { botao, onEscolher };
}

describe("SegmentoSelector — fechar o menu", () => {
  it("Esc fecha, sem escolher nada, e devolve o foco ao botão", () => {
    const { botao, onEscolher } = abrir();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(onEscolher).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(botao);
  });

  it("clicar fora fecha, mesmo se o elemento clicado segura o evento", () => {
    const { onEscolher } = abrir();
    fireEvent.pointerDown(screen.getByTestId("fora"));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(onEscolher).not.toHaveBeenCalled();
  });

  it("clicar dentro do menu não fecha antes da escolha", () => {
    const { onEscolher } = abrir();
    const item = screen.getByRole("menuitem", { name: "Private Label" });
    fireEvent.pointerDown(item);
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.click(item);
    expect(onEscolher).toHaveBeenCalledWith("private_label");
  });

  it("outra tecla não fecha", () => {
    abrir();
    fireEvent.keyDown(document, { key: "a" });
    expect(screen.getByRole("menu")).toBeTruthy();
  });
});
