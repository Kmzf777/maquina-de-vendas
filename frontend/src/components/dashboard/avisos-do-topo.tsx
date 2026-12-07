"use client";

import { RepassesEsperandoBloco } from "@/components/repasses-esperando-bloco";
import { PendenciasAdminBloco } from "@/components/aviso-joao/pendencias-admin-bloco";

/**
 * Prateleira de avisos no alto do Dashboard (H10, 07/12/2026).
 *
 * A página do Dashboard só monta `<AvisosDoTopo />`; cada aviso é um filho daqui. Para
 * acrescentar outro (por exemplo, o bloco de administrador do aviso "João, leia"), ponha o
 * componente como mais um filho da grade abaixo: ele ganha uma coluna ao lado.
 *
 * Regras de quem entra aqui:
 * - ocupa lugar na página, nunca flutua (nada de `fixed`);
 * - devolve `null` quando não tem o que dizer. Com todos calados a grade fica vazia e some
 *   (`empty:hidden`), sem deixar vão no topo do Dashboard.
 */
export function AvisosDoTopo() {
  return (
    <div className="mb-8 grid items-start gap-4 empty:hidden md:grid-cols-2">
      {/* Leads repassados ao vendedor que ainda esperam atendimento (o mesmo de /conversas). */}
      <RepassesEsperandoBloco variante="painel" atalho={{ rotulo: "Abrir a fila do dia", href: "/vendas" }} />
      {/* S12: quanto o João já respondeu do aviso "João, leia" (só administrador). */}
      <PendenciasAdminBloco />
      {/* Próximo aviso entra aqui, como irmão. */}
    </div>
  );
}
