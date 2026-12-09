"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { FilaDoDia } from "@/lib/fila-do-dia-leitura";
import { EVENTO_FILA_MUDOU } from "@/components/fila-do-dia/acoes-cliente";

/** A fila se atualiza sozinha: o item sai quando o vendedor responde, sem ele recarregar. */
const INTERVALO_MS = 60_000;

export interface EstadoDaFila {
  fila: FilaDoDia | null;
  carregando: boolean;
  erro: boolean;
  recarregar: () => void;
}

/** `vendedor`: só faz diferença para admin ("todos" ou o id); o servidor ignora o resto. */
export function useFilaDoDia(vendedor: string | null): EstadoDaFila {
  const [fila, setFila] = useState<FilaDoDia | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState(false);
  const pedido = useRef(0);

  const buscar = useCallback(async () => {
    const meu = ++pedido.current;
    try {
      const query = vendedor ? `?vendedor=${encodeURIComponent(vendedor)}` : "";
      const res = await fetch(`/api/me/fila-do-dia${query}`, { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const corpo = (await res.json()) as FilaDoDia;
      if (meu !== pedido.current) return;
      setFila(corpo);
      setErro(false);
    } catch {
      if (meu !== pedido.current) return;
      // Mantém a última fila boa na tela; só avisa que não conseguiu atualizar.
      setErro(true);
    } finally {
      if (meu === pedido.current) setCarregando(false);
    }
  }, [vendedor]);

  useEffect(() => {
    void buscar();
    const relogio = setInterval(() => {
      if (document.visibilityState === "visible") void buscar();
    }, INTERVALO_MS);
    const aoVoltar = () => {
      if (document.visibilityState === "visible") void buscar();
    };
    // Depois de "Adiar" ou "Desistir deste lead", relê na hora (contagem e retornos).
    const aoMudar = () => void buscar();
    document.addEventListener("visibilitychange", aoVoltar);
    window.addEventListener("focus", aoVoltar);
    window.addEventListener(EVENTO_FILA_MUDOU, aoMudar);
    return () => {
      clearInterval(relogio);
      document.removeEventListener("visibilitychange", aoVoltar);
      window.removeEventListener("focus", aoVoltar);
      window.removeEventListener(EVENTO_FILA_MUDOU, aoMudar);
    };
  }, [buscar]);

  return { fila, carregando, erro, recarregar: () => void buscar() };
}
