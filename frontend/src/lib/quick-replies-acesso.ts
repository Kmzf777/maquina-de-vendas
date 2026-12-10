/**
 * Quem mexe nas respostas rápidas (N16, J5, H2): o João (vendedor) e os administradores criam,
 * editam e apagam. Sem login: 401. Login sem papel: 403. A biblioteca é uma só, de todos.
 */
import { NextResponse, type NextRequest } from "next/server";
import { lerSessao } from "@/lib/sessao-papel";

export const MAX_TITULO = 80;
export const MAX_ATALHO = 40;
export const MAX_TEXTO = 4000;

export async function exigirQuemPodeEditar(): Promise<NextResponse | null> {
  const sessao = await lerSessao();
  if (!sessao) return NextResponse.json({ error: "Não autenticado" }, { status: 401 });
  if (!sessao.papel) return NextResponse.json({ error: "Permissão insuficiente" }, { status: 403 });
  return null;
}

export type CamposResposta = { title: string; content: string; shortcut: string | null };

/** Lê e confere o corpo de criar ou editar. Título e texto são obrigatórios. */
export async function lerRespostaRapida(
  request: NextRequest,
): Promise<{ ok: true; campos: CamposResposta } | { ok: false; erro: string }> {
  let corpo: Record<string, unknown>;
  try {
    corpo = (await request.json()) as Record<string, unknown>;
  } catch {
    return { ok: false, erro: "Pedido inválido." };
  }
  const title = typeof corpo?.title === "string" ? corpo.title.trim() : "";
  const content = typeof corpo?.content === "string" ? corpo.content : "";
  const shortcut = typeof corpo?.shortcut === "string" ? corpo.shortcut.trim().replace(/^\//, "") : "";
  if (!title || !content.trim()) return { ok: false, erro: "Título e texto são obrigatórios." };
  if (title.length > MAX_TITULO) return { ok: false, erro: `Título com mais de ${MAX_TITULO} caracteres.` };
  if (shortcut.length > MAX_ATALHO) return { ok: false, erro: `Atalho com mais de ${MAX_ATALHO} caracteres.` };
  if (content.length > MAX_TEXTO) return { ok: false, erro: `Texto com mais de ${MAX_TEXTO} caracteres.` };
  return { ok: true, campos: { title, content, shortcut: shortcut || null } };
}
