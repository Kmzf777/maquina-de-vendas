"use client";

import { useMemo, useSyncExternalStore } from "react";
import type { AlertasDeCiclo } from "@/lib/alerta-ciclo-leitura";
import type { PedidoDeAcao } from "@/lib/alerta-ciclo-acao";

/**
 * Uma leitura só de `/api/me/alerta-ciclo` por página, dividida entre o grupo da fila do dia e
 * os selos dos cards do quadro (centenas de cards não podem fazer centenas de pedidos).
 * Atualiza a cada 5 minutos enquanto alguém está olhando e logo depois de cada botão.
 */
const INTERVALO_MS = 5 * 60_000;

interface Estado {
  dados: AlertasDeCiclo | null;
  erro: boolean;
  carregando: boolean;
}

let estado: Estado = { dados: null, erro: false, carregando: false };
let emVoo: Promise<void> | null = null;
let ultimaLeitura = 0;
let relogio: ReturnType<typeof setInterval> | null = null;
const ouvintes = new Set<() => void>();

function mudar(parcial: Partial<Estado>) {
  estado = { ...estado, ...parcial };
  for (const f of ouvintes) f();
}

export function recarregarAlertaCiclo(): Promise<void> {
  if (emVoo) return emVoo;
  if (typeof fetch !== "function") return Promise.resolve();
  mudar({ carregando: true });
  emVoo = (async () => {
    try {
      const res = await fetch("/api/me/alerta-ciclo", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      mudar({ dados: (await res.json()) as AlertasDeCiclo, erro: false });
    } catch {
      // Mantém a última leitura boa; só avisa.
      mudar({ erro: true });
    } finally {
      ultimaLeitura = Date.now();
      emVoo = null;
      mudar({ carregando: false });
    }
  })();
  return emVoo;
}

function assinar(f: () => void) {
  ouvintes.add(f);
  if (Date.now() - ultimaLeitura > INTERVALO_MS) void recarregarAlertaCiclo();
  if (!relogio) {
    relogio = setInterval(() => {
      if (typeof document === "undefined" || document.visibilityState === "visible") void recarregarAlertaCiclo();
    }, INTERVALO_MS);
  }
  return () => {
    ouvintes.delete(f);
    if (ouvintes.size === 0 && relogio) {
      clearInterval(relogio);
      relogio = null;
    }
  };
}

const lerEstado = () => estado;
const SERVIDOR: Estado = { dados: null, erro: false, carregando: false };

export function useAlertaCiclo() {
  const atual = useSyncExternalStore(assinar, lerEstado, () => SERVIDOR);
  return {
    ...atual,
    /** Grava a ação e relê. Lança se não gravou (a tela avisa e mantém o cliente). */
    async acao(pedido: PedidoDeAcao): Promise<void> {
      const res = await fetch("/api/me/alerta-ciclo/acao", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pedido),
      });
      if (!res.ok) throw new Error(String(res.status));
      await recarregarAlertaCiclo();
    },
  };
}

/** Os leads com alerta aberto, para o selo do card. */
export function useLeadsPassouDoCiclo(): Set<string> {
  const { dados } = useSyncExternalStore(assinar, lerEstado, () => SERVIDOR);
  return useMemo(() => new Set((dados?.abertos ?? []).map((i) => i.lead_id)), [dados]);
}
