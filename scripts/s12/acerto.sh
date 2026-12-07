#!/usr/bin/env bash
# scripts/s12/acerto.sh — carga das pendências do aviso "João, leia" (S12) na VPS, FORA da imagem.
#
# Mesmo mecanismo de scripts/s3a/acerto.sh: copia backend/scripts para dentro do contêiner da API,
# roda o módulo, guarda a saída em /srv/acertos-crm/<data>/ e apaga a cópia.
#
# Uso, na VPS, da raiz do repositório (/srv/Maquinadevendascanastra):
#   scripts/s12/acerto.sh s12_carregar_pendencias                              # SIMULAÇÃO
#   scripts/s12/acerto.sh s12_carregar_pendencias --aplicar                    # grava
#   scripts/s12/acerto.sh s12_carregar_pendencias --desfazer <lote> [--aplicar] # apaga as abertas do lote
#
# Sem `--aplicar` nada é gravado. Com `--aplicar`: só com o ok do Rafael para ESTE passo, depois de
# ele ver a simulação guardada, e com a migração 20261207_s12_pendencias_vendedor já aplicada.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
MODULO="${1:?uso: scripts/s12/acerto.sh <modulo> [argumentos]}"
shift
case "$MODULO" in
  s12_carregar_pendencias) ;;
  *) echo "módulo não permitido: $MODULO" >&2; exit 2 ;;
esac
[ -f "$RAIZ/backend/scripts/$MODULO.py" ] || { echo "não achei backend/scripts/$MODULO.py em $RAIZ" >&2; exit 2; }

CONTEINER="$(docker ps -q -f name=canastra_api | head -1)"
[ -n "$CONTEINER" ] || { echo "contêiner da API (canastra_api) não está rodando" >&2; exit 3; }

MODO="simulacao"
for a in "$@"; do [ "$a" = "--aplicar" ] && MODO="aplicado"; done
case " $* " in *" --desfazer "*) SUFIXO="-desfazer" ;; *) SUFIXO="" ;; esac

PASTA_SAIDA="${ACERTOS_DIR:-/srv/acertos-crm}/$(date +%Y-%m-%d)"
mkdir -p "$PASTA_SAIDA"
NOME="$MODULO$SUFIXO-$MODO-$(date +%H%M%S)"
TEMP="/tmp/acertos-crm-s12"

limpar() { docker exec -u 0 "$CONTEINER" rm -rf "$TEMP" >/dev/null 2>&1 || true; }
trap limpar EXIT

docker exec -u 0 "$CONTEINER" sh -c "rm -rf $TEMP && mkdir -p $TEMP && chmod 777 $TEMP"
docker cp "$RAIZ/backend/scripts" "$CONTEINER:$TEMP/scripts"

echo "== $MODULO $* [$MODO] commit $(git -C "$RAIZ" rev-parse --short HEAD) em $(date -Is) ==" | tee "$PASTA_SAIDA/$NOME.txt"
docker exec -w /app -e PYTHONPATH="$TEMP:/app" -e PYTHONUTF8=1 "$CONTEINER" \
  python -m scripts."$MODULO" "$@" 2>&1 | tee -a "$PASTA_SAIDA/$NOME.jsonl"
echo "saída guardada em $PASTA_SAIDA/$NOME.jsonl (o lote, para o desfazer, está na 1ª linha)"
