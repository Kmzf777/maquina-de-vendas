#!/usr/bin/env bash
# scripts/f8/acerto.sh — roda um acerto retroativo do CRM na VPS, FORA da imagem.
#
# Por que existe: a imagem da API não leva `backend/scripts` (`backend/.dockerignore` exclui
# `scripts/`), então `python -m scripts.<x>` "dentro do contêiner da API" não acha o módulo
# (validação de 04/12/2026). A rede do serviço (`canastrainteligencia`) não é "attachable",
# por isso um contêiner avulso também não serve. Este executor:
#   1. copia `backend/scripts` do checkout da VPS para uma pasta temporária DENTRO do contêiner
#      da API que já está rodando (mesmo código, mesmas variáveis de ambiente, mesma rede);
#   2. roda o módulo pedido;
#   3. guarda toda a saída em /srv/acertos-crm/<data>/ (a "simulação guardada");
#   4. apaga a pasta temporária do contêiner.
#
# Uso, na VPS, da raiz do repositório (/srv/Maquinadevendascanastra):
#   scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes segmento
#   scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes cards --desde 2026-10-31
#   scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes presos
#   scripts/f8/acerto.sh f8_fechar_cards_de_quem_comprou
#   scripts/f8/acerto.sh f8_alertas_auto_resolver
#
# Sem `--aplicar` é SIMULAÇÃO: nada é gravado no banco. Com `--aplicar` grava: só com o ok do
# Rafael para AQUELE acerto, e depois de ele ver a simulação guardada.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
MODULO="${1:?uso: scripts/f8/acerto.sh <modulo> [argumentos]}"
shift

case "$MODULO" in
  crm_f2_conserto_repasse_botoes|f8_fechar_cards_de_quem_comprou|f8_alertas_auto_resolver) ;;
  *) echo "módulo não permitido: $MODULO" >&2; exit 2 ;;
esac
[ -f "$RAIZ/backend/scripts/$MODULO.py" ] || { echo "não achei backend/scripts/$MODULO.py em $RAIZ" >&2; exit 2; }

CONTEINER="$(docker ps -q -f name=canastra_api | head -1)"
[ -n "$CONTEINER" ] || { echo "contêiner da API (canastra_api) não está rodando" >&2; exit 3; }

MODO="simulacao"
for arg in "$@"; do [ "$arg" = "--aplicar" ] && MODO="aplicado"; done
SUBCOMANDO="${1:-}"
case "$SUBCOMANDO" in -*|"") SUBCOMANDO="" ;; *) SUBCOMANDO="-$SUBCOMANDO" ;; esac

PASTA_SAIDA="${ACERTOS_DIR:-/srv/acertos-crm}/$(date +%Y-%m-%d)"
mkdir -p "$PASTA_SAIDA"
NOME="$MODULO$SUBCOMANDO-$MODO-$(date +%H%M%S)"
TEMP="/tmp/acertos-crm"

limpar() { docker exec -u 0 "$CONTEINER" rm -rf "$TEMP" >/dev/null 2>&1 || true; }
trap limpar EXIT

docker exec -u 0 "$CONTEINER" sh -c "rm -rf $TEMP && mkdir -p $TEMP && chmod 777 $TEMP"
docker cp "$RAIZ/backend/scripts" "$CONTEINER:$TEMP/scripts"

# Só o conserto dos repasses grava o registro por lead (valor de antes de cada campo).
EXTRA=()
[ "$MODULO" = "crm_f2_conserto_repasse_botoes" ] && EXTRA=(--saida "$TEMP/registro.jsonl")

echo "== $MODULO $* [$MODO] commit $(git -C "$RAIZ" rev-parse --short HEAD) em $(date -Is) ==" | tee "$PASTA_SAIDA/$NOME.txt"
docker exec -w /app -e PYTHONPATH="$TEMP:/app" -e PYTHONUTF8=1 "$CONTEINER" \
  python -m scripts."$MODULO" "$@" "${EXTRA[@]}" 2>&1 | tee -a "$PASTA_SAIDA/$NOME.txt"

if [ "${#EXTRA[@]}" -gt 0 ]; then
  docker cp "$CONTEINER:$TEMP/registro.jsonl" "$PASTA_SAIDA/$NOME.jsonl" 2>/dev/null \
    && echo "registro por lead: $PASTA_SAIDA/$NOME.jsonl"
fi
echo "saída guardada em $PASTA_SAIDA/$NOME.txt"
