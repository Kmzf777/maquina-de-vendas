/**
 * Quem está logado e com que papel, para rotas que decidem permissão no servidor.
 * O `proxy.ts` já barra quem não tem login; aqui é a segunda tranca, perto do dado.
 */
import { createClient as createServerClient } from "@/lib/supabase/server";

export interface Sessao {
  userId: string;
  /** Só "admin" e "vendedor" valem; qualquer outro papel chega como `null`. */
  papel: "admin" | "vendedor" | null;
}

export async function lerSessao(): Promise<Sessao | null> {
  try {
    const { data, error } = await (await createServerClient()).auth.getUser();
    if (error || !data.user?.id) return null;
    const role = data.user.app_metadata?.role;
    return { userId: data.user.id, papel: role === "admin" || role === "vendedor" ? role : null };
  } catch {
    return null;
  }
}
