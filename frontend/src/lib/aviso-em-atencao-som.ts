/**
 * Som do pop-up "Em atenção" (H124, Rafael, 18/12/2026, "5) A").
 *
 * O MESMO som e a MESMA regra do pop-up de repasse (`tocarSomDeLeadNovo`, em `lib/repasse-aviso.ts`):
 * toca só quando aparece aviso NOVO, uma vez por aviso (guardado no navegador, por usuário, para
 * outra aba ou um recarregar não tocar de novo), e administrador vê calado (E27).
 */

/** Guardar mais que isto não serve: os avisos vistos somem da lista. */
const MAX_GUARDADOS = 500;

const chave = (userId: string) => `crm:aviso-em-atencao:tocados:v1:${userId}`;

/** Ids dos avisos que ainda não tocaram. Vazio para administrador. */
export function avisosParaTocar(
  itens: ReadonlyArray<{ id: string }>,
  jaTocados: ReadonlyArray<string>,
  { admin }: { admin: boolean },
): string[] {
  if (admin) return [];
  const tocados = new Set(jaTocados);
  return itens.map((i) => i.id).filter((id) => !tocados.has(id));
}

export function lerTocados(storage: Pick<Storage, "getItem">, userId: string): string[] {
  try {
    const cru = JSON.parse(storage.getItem(chave(userId)) ?? "[]") as unknown;
    return Array.isArray(cru) ? cru.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function gravarTocados(storage: Pick<Storage, "setItem">, userId: string, ids: ReadonlyArray<string>): void {
  try {
    storage.setItem(chave(userId), JSON.stringify(ids.slice(-MAX_GUARDADOS)));
  } catch {
    // Armazenamento cheio ou bloqueado: no pior caso o som toca de novo.
  }
}
