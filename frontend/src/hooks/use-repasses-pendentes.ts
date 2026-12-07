"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createClient } from "@/lib/supabase/client";
import { onResubscribe } from "@/lib/realtime-resync";
import { limparRepassesEsperando, publicarRepassesEsperando } from "@/lib/repasses-store";
import {
  avancarEstado,
  chaveDoEstado,
  gravarEstado,
  lerEstado,
  montarVisao,
  type Estado,
  type Janela,
  type RepassePendente,
  type Visao,
} from "@/lib/repasse-popup";
import {
  notificarNavegador,
  pedirPermissaoDeNotificacao,
  permissaoDeNotificacao,
  tocarSomDeLeadNovo,
  type Permissao,
} from "@/lib/repasse-aviso";

/** Consulta de segurança: pior caso de atraso do pop-up quando o realtime não avisa. */
export const INTERVALO_MS = 20_000;
/** O card do repasse nasce em 2 ou 3 gravações; espera assentarem para consultar uma vez. */
const ESPERA_REALTIME_MS = 1_500;

interface Resposta {
  user_id: string;
  papel: "admin" | "vendedor";
  recebe_repasse: boolean;
  janelas: (Janela & { user_id: string })[];
  repasses: RepassePendente[];
}

export interface RepassesNaTela extends Visao {
  recebeRepasse: boolean;
  /** Relógio da última consulta (ms): base do "há X min" sem ler a hora no render. */
  agoraMs: number;
  permissao: Permissao;
  /** "Depois" (e "Atender agora"): tira o pop-up da tela e deixa o lead na lista. */
  adiar: (id: string) => void;
  /** Fecha o resumo de fora do horário; os leads dele ficam na lista. */
  reconhecerResumo: () => void;
  pedirPermissao: () => void;
}

/**
 * Repasses esperando atendimento, para o pop-up (E24/E27).
 *
 * A verdade é a rota `/api/me/repasses-pendentes` (lê `lead_events.repasse` no servidor).
 * O realtime de `deals` serve só de despertador: quando o card do repasse entra no funil,
 * a consulta roda na hora em vez de esperar os 20 s. Realtime fora do ar atrasa, não perde.
 */
export function useRepassesPendentes(): RepassesNaTela {
  const supabase = useMemo(() => createClient(), []);
  const [dados, setDados] = useState<Resposta | null>(null);
  const [estado, setEstado] = useState<Estado>({});
  const [agora, setAgora] = useState(() => new Date());
  const [aberturaPendente, setAberturaPendente] = useState(true);
  const [permissao, setPermissao] = useState<Permissao>(() => permissaoDeNotificacao());
  const userIdRef = useRef<string | null>(null);
  const primeiraCargaRef = useRef(true);

  const consultar = useCallback(async (vivo: () => boolean) => {
    let corpo: Resposta;
    try {
      const res = await fetch("/api/me/repasses-pendentes", { cache: "no-store" });
      if (!res.ok) return; // falha passageira: mantém o que está na tela
      corpo = (await res.json()) as Resposta;
    } catch {
      return;
    }
    if (!vivo() || !corpo?.user_id || !Array.isArray(corpo.repasses)) return;

    const momento = new Date();
    const janelas = new Map(corpo.janelas.map((j) => [j.user_id, j]));
    // Relê o estado do navegador a cada consulta: outra aba pode ter avisado ou adiado.
    const anterior = lerEstado(localStorage, corpo.user_id);
    const { estado: novo, novosPopups } = avancarEstado(anterior, corpo.repasses, { agora: momento, janelas });
    gravarEstado(localStorage, corpo.user_id, novo);

    userIdRef.current = corpo.user_id;
    setDados(corpo);
    setEstado(novo);
    setAgora(momento);
    if (primeiraCargaRef.current) {
      primeiraCargaRef.current = false;
      // Nada esperando de fora do horário ao abrir: não há resumo de abertura a mostrar.
      if (!Object.values(novo).includes("fora")) setAberturaPendente(false);
    }

    // Som e notificação só para o responsável; admin vê calado (E27).
    const meus = novosPopups.filter((r) => r.meu);
    if (meus.length > 0) {
      tocarSomDeLeadNovo();
      if (document.hidden) meus.forEach((r) => notificarNavegador(r));
    }
  }, []);

  useEffect(() => {
    let ativo = true;
    const vivo = () => ativo;
    const rodar = () => void consultar(vivo);
    let espera: ReturnType<typeof setTimeout> | null = null;
    const acordar = () => {
      if (espera) clearTimeout(espera);
      espera = setTimeout(rodar, ESPERA_REALTIME_MS);
    };

    rodar();
    const relogio = setInterval(rodar, INTERVALO_MS);
    const canal = supabase
      .channel("repasse-popup-deals")
      .on("postgres_changes", { event: "*", schema: "public", table: "deals" }, acordar)
      .subscribe(onResubscribe(rodar));

    // Outra aba adiou ou reconheceu: esta acompanha.
    const aoGravar = (e: StorageEvent) => {
      const userId = userIdRef.current;
      if (userId && e.key === chaveDoEstado(userId)) setEstado(lerEstado(localStorage, userId));
    };
    window.addEventListener("storage", aoGravar);

    return () => {
      ativo = false;
      clearInterval(relogio);
      if (espera) clearTimeout(espera);
      window.removeEventListener("storage", aoGravar);
      supabase.removeChannel(canal);
    };
  }, [consultar, supabase]);

  const visao = useMemo(() => {
    const janelas = new Map((dados?.janelas ?? []).map((j) => [j.user_id, j]));
    return montarVisao(estado, dados?.repasses ?? [], { agora, janelas, aberturaPendente });
  }, [dados, estado, agora, aberturaPendente]);

  // A lista de espera é desenhada pelo bloco da coluna de /conversas, que lê daqui.
  const agoraMs = agora.getTime();
  useEffect(() => {
    publicarRepassesEsperando(visao.esperando, agoraMs);
  }, [visao.esperando, agoraMs]);
  useEffect(() => limparRepassesEsperando, []);

  // Título da aba: quem está em outra aba vê que há lead novo.
  const pendentesNoTitulo = visao.popups.length + (visao.mostrarResumo ? visao.fora : 0);
  useEffect(() => {
    if (pendentesNoTitulo === 0) return;
    const original = document.title;
    document.title = `(${pendentesNoTitulo}) Lead novo · ${original}`;
    return () => {
      document.title = original;
    };
  }, [pendentesNoTitulo]);

  const mudar = useCallback((transforma: (atual: Estado) => Estado) => {
    const userId = userIdRef.current;
    if (!userId) return;
    const novo = transforma(lerEstado(localStorage, userId));
    gravarEstado(localStorage, userId, novo);
    setEstado(novo);
  }, []);

  const adiar = useCallback(
    (id: string) => mudar((atual) => (atual[id] ? { ...atual, [id]: "lista" } : atual)),
    [mudar],
  );

  const reconhecerResumo = useCallback(() => {
    setAberturaPendente(false);
    mudar((atual) =>
      Object.fromEntries(Object.entries(atual).map(([id, s]) => [id, s === "fora" ? "lista" : s])) as Estado,
    );
  }, [mudar]);

  const pedirPermissao = useCallback(() => {
    void pedirPermissaoDeNotificacao().then(setPermissao);
  }, []);

  return {
    ...visao,
    recebeRepasse: dados?.recebe_repasse ?? false,
    agoraMs,
    permissao,
    adiar,
    reconhecerResumo,
    pedirPermissao,
  };
}
