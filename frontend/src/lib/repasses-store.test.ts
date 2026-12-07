import { afterEach, describe, expect, it, vi } from "vitest";
import {
  abrirListaDeEsperando,
  lerRepassesEsperando,
  limparRepassesEsperando,
  publicarRepassesEsperando,
  assinarRepassesEsperando,
} from "./repasses-store";
import type { RepassePendente } from "./repasse-popup";

const r = (id: string) => ({ id, lead_id: `lead-${id}` }) as RepassePendente;

afterEach(() => limparRepassesEsperando());

describe("repasses-store (ponte entre o pop-up do shell e o bloco de /conversas)", () => {
  it("começa vazio e fechado", () => {
    expect(lerRepassesEsperando()).toEqual({ esperando: [], agoraMs: 0, aberta: false });
  });

  it("publicar avisa quem assina e guarda a lista", () => {
    const ouvinte = vi.fn();
    const sair = assinarRepassesEsperando(ouvinte);
    publicarRepassesEsperando([r("a"), r("b")], 123);
    expect(ouvinte).toHaveBeenCalledTimes(1);
    expect(lerRepassesEsperando().esperando.map((x) => x.id)).toEqual(["a", "b"]);
    expect(lerRepassesEsperando().agoraMs).toBe(123);
    sair();
    publicarRepassesEsperando([], 456);
    expect(ouvinte).toHaveBeenCalledTimes(1);
  });

  it("publicar a mesma lista e a mesma hora não acorda ninguém (sem render à toa)", () => {
    const lista = [r("a")];
    publicarRepassesEsperando(lista, 1);
    const ouvinte = vi.fn();
    const sair = assinarRepassesEsperando(ouvinte);
    publicarRepassesEsperando(lista, 1);
    expect(ouvinte).not.toHaveBeenCalled();
    sair();
  });

  it("abrir a lista sobrevive a uma nova publicação", () => {
    abrirListaDeEsperando(true);
    publicarRepassesEsperando([r("a")], 1);
    expect(lerRepassesEsperando().aberta).toBe(true);
    abrirListaDeEsperando(false);
    expect(lerRepassesEsperando().aberta).toBe(false);
  });
});
