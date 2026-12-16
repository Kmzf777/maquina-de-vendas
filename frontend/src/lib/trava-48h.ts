/**
 * Trava 1 da H117 (16/12/2026) no lado da tela: quem recebeu mensagem automática do João nas
 * últimas 48 h sai do disparo (o worker garante). Aqui só se lê quem sai e se libera
 * ("Enviar mesmo assim"). Ver /api/broadcasts/[id]/trava-48h.
 */
export type SaiDoDisparo = {
  lead_id: string;
  nome: string | null;
  telefone: string;
  ultimo_toque_em: string;
  template: string | null;
};

/** Quem sai do disparo pela trava. LEVANTA se o servidor não conseguiu conferir. */
export async function lerTrava48h(broadcastId: string): Promise<SaiDoDisparo[]> {
  const res = await fetch(`/api/broadcasts/${broadcastId}/trava-48h`);
  if (!res.ok) throw new Error(`trava-48h HTTP ${res.status}`);
  const data = (await res.json()) as { saem?: SaiDoDisparo[] };
  return data.saem ?? [];
}

/** "Enviar mesmo assim": libera todos os que saem. Devolve quantos voltaram. LEVANTA em erro. */
export async function liberarTrava48h(broadcastId: string): Promise<number> {
  const res = await fetch(`/api/broadcasts/${broadcastId}/trava-48h`, { method: "POST" });
  if (!res.ok) throw new Error(`trava-48h HTTP ${res.status}`);
  const data = (await res.json()) as { liberados?: number };
  return data.liberados ?? 0;
}

export function quandoCurto(iso: string): string {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
