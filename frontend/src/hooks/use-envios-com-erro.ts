"use client";

import { useCallback, useEffect, useState } from "react";
import type { EnvioComErro, Papel } from "@/lib/erro-envio";
import {
  dispensar as dispensarNoNavegador,
  EVENTO_ERRO_ENVIO,
  lerDispensados,
  lerFalhasLocais,
} from "@/lib/erro-envio-local";
import { agendarConsulta, ATRASOS } from "@/lib/consulta-espalhada";

/** Pior caso de atraso entre o webhook gravar `failed` e o pop-up aparecer. */
export const INTERVALO_MS = 20_000;

interface Resposta {
  user_id: string;
  papel: Papel;
  envios: EnvioComErro[];
}

export interface EnviosNaTela {
  envios: EnvioComErro[];
  papel: Papel;
  dispensados: Set<string>;
  agoraMs: number;
  dispensar: (ids: string[]) => void;
}

/**
 * Envios com erro para o pop-up (H83): o que a Meta recusou depois (rota
 * `/api/me/envios-com-erro`, a cada 20 s com a aba à vista e uma vez na volta à aba) junto com o que a rota do
 * CRM recusou na hora neste navegador (`erro-envio-local`, na hora, por evento).
 */
export function useEnviosComErro(): EnviosNaTela {
  const [servidor, setServidor] = useState<Resposta | null>(null);
  const [locais, setLocais] = useState<EnvioComErro[]>([]);
  const [dispensados, setDispensados] = useState<Set<string>>(new Set());
  const [agoraMs, setAgoraMs] = useState(() => Date.now());

  const userId = servidor?.user_id ?? "anonimo";

  const relerLocal = useCallback(() => {
    setLocais(lerFalhasLocais());
    setDispensados(lerDispensados(userId));
    setAgoraMs(Date.now());
  }, [userId]);

  useEffect(() => {
    let vivo = true;
    async function consultar() {
      try {
        const res = await fetch("/api/me/envios-com-erro", { cache: "no-store" });
        if (!res.ok) return; // falha passageira: mantém o que está na tela
        const corpo = (await res.json()) as Resposta;
        if (!vivo || !corpo?.user_id || !Array.isArray(corpo.envios)) return;
        setServidor(corpo);
        setAgoraMs(Date.now());
      } catch {
        // sem rede: tenta de novo no próximo ciclo
      }
    }
    // Fatia 3: espera alguns segundos ao abrir a tela, pula com a aba escondida, uma consulta
    // na volta à aba (rajada de renovação do login, 409).
    const parar = agendarConsulta(() => void consultar(), {
      atrasoMs: ATRASOS.enviosComErro,
      intervaloMs: INTERVALO_MS,
    });
    return () => {
      vivo = false;
      parar();
    };
  }, []);

  useEffect(() => {
    // Primeira leitura fora do corpo do efeito (o localStorage só existe no navegador).
    const primeira = setTimeout(relerLocal, 0);
    const aoMudar = () => relerLocal();
    window.addEventListener(EVENTO_ERRO_ENVIO, aoMudar);
    window.addEventListener("storage", aoMudar); // outra aba registrou ou dispensou
    return () => {
      clearTimeout(primeira);
      window.removeEventListener(EVENTO_ERRO_ENVIO, aoMudar);
      window.removeEventListener("storage", aoMudar);
    };
  }, [relerLocal]);

  const dispensar = useCallback(
    (ids: string[]) => {
      dispensarNoNavegador(userId, ids);
      setDispensados(lerDispensados(userId));
      setLocais(lerFalhasLocais());
    },
    [userId],
  );

  return {
    envios: [...(servidor?.envios ?? []), ...locais],
    papel: servidor?.papel ?? "vendedor",
    dispensados,
    agoraMs,
    dispensar,
  };
}
