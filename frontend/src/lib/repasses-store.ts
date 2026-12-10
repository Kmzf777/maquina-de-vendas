/**
 * Ponte entre o pop-up de repasse (um só, no shell: consulta, som, estado) e o bloco
 * "esperando atendimento" da coluna de conversas (H1a, 06/12/2026).
 *
 * O bloco não pode abrir um segundo `useRepassesPendentes`: seriam duas consultas a cada
 * 20 s e o som tocaria em dobro. O hook publica aqui a lista de espera; o bloco só lê.
 */
import { useSyncExternalStore } from "react";
import type { RepassePendente } from "@/lib/repasse-popup";

export interface RepassesEsperando {
  esperando: RepassePendente[];
  /** Relógio da última consulta (ms): base do "há X h" sem ler a hora no render. */
  agoraMs: number;
  /** Lista do bloco aberta (o "Ver lista" do resumo de fora do horário abre daqui). */
  aberta: boolean;
}

const VAZIO: RepassesEsperando = { esperando: [], agoraMs: 0, aberta: false };
let atual: RepassesEsperando = VAZIO;
const ouvintes = new Set<() => void>();

function trocar(proximo: RepassesEsperando): void {
  atual = proximo;
  ouvintes.forEach((ouvinte) => ouvinte());
}

export function lerRepassesEsperando(): RepassesEsperando {
  return atual;
}

export function assinarRepassesEsperando(ouvinte: () => void): () => void {
  ouvintes.add(ouvinte);
  return () => {
    ouvintes.delete(ouvinte);
  };
}

export function publicarRepassesEsperando(esperando: RepassePendente[], agoraMs: number): void {
  if (esperando === atual.esperando && agoraMs === atual.agoraMs) return;
  trocar({ ...atual, esperando, agoraMs });
}

export function abrirListaDeEsperando(aberta: boolean): void {
  if (aberta === atual.aberta) return;
  trocar({ ...atual, aberta });
}

/** Volta ao estado inicial (o hook chama ao desmontar; os testes, entre casos). */
export function limparRepassesEsperando(): void {
  if (atual === VAZIO) return;
  trocar(VAZIO);
}

export function useRepassesEsperando(): RepassesEsperando {
  return useSyncExternalStore(assinarRepassesEsperando, lerRepassesEsperando, () => VAZIO);
}
