/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QuickReplyMenu } from "@/components/conversas/quick-reply-menu";

afterEach(cleanup);

describe("QuickReplyMenu (menu do '/')", () => {
  it("o rodapé diz que ali se gerencia: criar, editar e apagar", () => {
    const onCreate = vi.fn();
    render(<QuickReplyMenu items={[]} highlightedIndex={0} onSelect={() => {}} onCreate={onCreate} onHighlight={() => {}} />);
    const rodape = screen.getByRole("button", { name: "Gerenciar respostas (criar, editar, apagar)" });
    fireEvent.mouseDown(rodape);
    expect(onCreate).toHaveBeenCalledTimes(1);
  });
});
