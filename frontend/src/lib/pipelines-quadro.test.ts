import { describe, expect, it } from "vitest";
import { contarArquivados, pipelinesDoQuadro } from "./pipelines-quadro";

const joao = { id: "joao", archived_at: null };
const frios = { id: "frios", archived_at: "2026-12-01T12:00:00Z" };
const bling = { id: "bling", archived_at: "2026-12-01T12:00:00Z" };
// Linha vinda de um banco ainda sem a coluna (migration não aplicada): campo ausente.
const antigo = { id: "antigo" } as { id: string; archived_at?: string | null };

describe("pipelinesDoQuadro (F8, decisão 48)", () => {
  it("funil arquivado não aparece no quadro do dia a dia", () => {
    expect(pipelinesDoQuadro([joao, frios, bling], false).map((p) => p.id)).toEqual(["joao"]);
  });

  it("com 'mostrar arquivados' aparecem todos, na ordem original", () => {
    expect(pipelinesDoQuadro([joao, frios, bling], true).map((p) => p.id)).toEqual(["joao", "frios", "bling"]);
  });

  it("o funil aberto na tela nunca some do seletor, mesmo arquivado", () => {
    expect(pipelinesDoQuadro([joao, frios, bling], false, "frios").map((p) => p.id)).toEqual(["joao", "frios"]);
  });

  it("banco sem a coluna archived_at: nada é escondido", () => {
    expect(pipelinesDoQuadro([joao, antigo], false).map((p) => p.id)).toEqual(["joao", "antigo"]);
    expect(contarArquivados([joao, antigo])).toBe(0);
  });

  it("conta os arquivados para o botão", () => {
    expect(contarArquivados([joao, frios, bling])).toBe(2);
  });
});
