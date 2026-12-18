/**
 * @vitest-environment jsdom
 */
import { beforeEach, describe, expect, it } from "vitest";
import { avisosParaTocar, gravarTocados, lerTocados } from "@/lib/aviso-em-atencao-som";

/**
 * H124 (Rafael, 18/12/2026, "5) A"): o pop-up "Em atenção" toca o MESMO som dos outros pop-ups
 * (o do repasse, `tocarSomDeLeadNovo`) e com a mesma regra: só quando aparece aviso NOVO, só uma
 * vez por aviso (mesmo recarregando ou com outra aba), e administrador vê calado (E27).
 */

const aviso = (id: string) => ({ id });

beforeEach(() => localStorage.clear());

describe("avisosParaTocar", () => {
  it("aviso que ainda não tocou: toca", () => {
    expect(avisosParaTocar([aviso("a1"), aviso("a2")], [], { admin: false })).toEqual(["a1", "a2"]);
  });

  it("aviso que já tocou não toca de novo; só o novo", () => {
    expect(avisosParaTocar([aviso("a1"), aviso("a2")], ["a1"], { admin: false })).toEqual(["a2"]);
    expect(avisosParaTocar([aviso("a1")], ["a1"], { admin: false })).toEqual([]);
  });

  it("administrador vê calado, como no pop-up de repasse", () => {
    expect(avisosParaTocar([aviso("a1")], [], { admin: true })).toEqual([]);
  });

  it("sem aviso: nada", () => {
    expect(avisosParaTocar([], [], { admin: false })).toEqual([]);
  });
});

describe("lerTocados / gravarTocados (por usuário, no navegador)", () => {
  it("guarda e lê por usuário", () => {
    gravarTocados(localStorage, "joao", ["a1", "a2"]);
    expect(lerTocados(localStorage, "joao")).toEqual(["a1", "a2"]);
    expect(lerTocados(localStorage, "rafa")).toEqual([]);
  });

  it("lixo no armazenamento vira lista vazia, sem erro", () => {
    localStorage.setItem("crm:aviso-em-atencao:tocados:v1:joao", "{quebrado");
    expect(lerTocados(localStorage, "joao")).toEqual([]);
    localStorage.setItem("crm:aviso-em-atencao:tocados:v1:joao", JSON.stringify([1, "a1", null]));
    expect(lerTocados(localStorage, "joao")).toEqual(["a1"]);
  });

  it("não cresce sem fim: guarda no máximo os 500 mais recentes", () => {
    const muitos = Array.from({ length: 600 }, (_, i) => `a${i}`);
    gravarTocados(localStorage, "joao", muitos);
    const lidos = lerTocados(localStorage, "joao");
    expect(lidos).toHaveLength(500);
    expect(lidos[lidos.length - 1]).toBe("a599");
  });
});
