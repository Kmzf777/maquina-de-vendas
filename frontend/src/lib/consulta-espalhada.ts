/**
 * Consultas dos pop-ups que só leem, espalhadas no tempo (fatia 3 da S18, 10/12/2026).
 *
 * Quando o João abre o CRM com o login vencido, ~16 chamadas saem no mesmo segundo; cada uma
 * tenta renovar o MESMO token e o Supabase devolve 409 ("Too many concurrent token refresh
 * requests"; rajadas em 27/11 e 10/12, log do supabase_auth). Aqui:
 * - a 1ª consulta espera um atraso próprio de cada pop-up (não sai junto com a tela);
 * - com a aba escondida, o relógio não consulta;
 * - ao voltar à aba (foco ou visibilidade), agenda UMA consulta, depois do mesmo atraso.
 *
 * O pop-up de lead novo (repasse) NÃO usa isto: ele avisa pelo navegador com a aba escondida.
 */

/** Atraso da 1ª consulta (ms). Objeto mutável só para os testes antigos zerarem. */
export const ATRASOS = {
  avisoJoao: 2_500,
  enviosComErro: 5_000,
};

export function agendarConsulta(
  consultar: () => void,
  { atrasoMs, intervaloMs }: { atrasoMs: number; intervaloMs: number },
): () => void {
  const escondida = () => typeof document !== "undefined" && document.hidden;
  let espera: ReturnType<typeof setTimeout> | null = null;

  const agendar = () => {
    if (espera) return; // já tem uma marcada: foco + visibilidade viram uma só
    espera = setTimeout(() => {
      espera = null;
      if (!escondida()) consultar();
    }, atrasoMs);
  };
  const aoVoltar = () => {
    if (!escondida()) agendar();
  };

  agendar();
  const relogio = setInterval(() => {
    if (!escondida()) consultar();
  }, intervaloMs);
  window.addEventListener("focus", aoVoltar);
  document.addEventListener("visibilitychange", aoVoltar);

  return () => {
    clearInterval(relogio);
    if (espera) clearTimeout(espera);
    espera = null;
    window.removeEventListener("focus", aoVoltar);
    document.removeEventListener("visibilitychange", aoVoltar);
  };
}
