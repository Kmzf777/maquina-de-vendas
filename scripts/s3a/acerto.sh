#!/usr/bin/env bash
# scripts/s3a/acerto.sh — roda um acerto da S3a (funil de Degustação) na VPS, FORA da imagem.
#
# Mesmo mecanismo de scripts/f8/acerto.sh (a imagem da API não leva `backend/scripts`): copia a
# pasta para dentro do contêiner da API que está rodando, roda o módulo, guarda a saída em
# /srv/acertos-crm/<data>/ e apaga a cópia. Os acertos que gravam também guardam o REGISTRO
# (.jsonl), que é o que o `--desfazer` lê.
#
# Uso, na VPS, da raiz do repositório (/srv/Maquinadevendascanastra):
#   scripts/s3a/acerto.sh s3a_tipo_das_vendas
#   scripts/s3a/acerto.sh s3a_lista_manuais_kit
#   scripts/s3a/acerto.sh s3a_levar_compradores_de_kit
#   scripts/s3a/acerto.sh s3a_levar_compradores_de_kit --sobra manter   # não apaga a sobra em Reposição
#   scripts/s3a/acerto.sh <modulo> --desfazer /srv/acertos-crm/<data>/<arquivo>.jsonl [--aplicar]
#
# Sem `--aplicar` é SIMULAÇÃO: nada é gravado. Com `--aplicar` grava: só com o ok do Rafael
# para AQUELE acerto, e depois de ele ver a simulação guardada.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
MODULO="${1:?uso: scripts/s3a/acerto.sh <modulo> [argumentos]}"
shift

case "$MODULO" in
  s3a_tipo_das_vendas|s3a_lista_manuais_kit|s3a_levar_compradores_de_kit) ;;
  *) echo "módulo não permitido: $MODULO" >&2; exit 2 ;;
esac
[ -f "$RAIZ/backend/scripts/$MODULO.py" ] || { echo "não achei backend/scripts/$MODULO.py em $RAIZ" >&2; exit 2; }

CONTEINER="$(docker ps -q -f name=canastra_api | head -1)"
[ -n "$CONTEINER" ] || { echo "contêiner da API (canastra_api) não está rodando" >&2; exit 3; }

MODO="simulacao"; DESFAZER=""; ARGS=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --aplicar) MODO="aplicado"; ARGS+=("$1") ;;
    --desfazer) DESFAZER="${2:?--desfazer pede o arquivo do registro}"; shift ;;
    *) ARGS+=("$1") ;;
  esac
  shift
done

PASTA_SAIDA="${ACERTOS_DIR:-/srv/acertos-crm}/$(date +%Y-%m-%d)"
mkdir -p "$PASTA_SAIDA"
[ -n "$DESFAZER" ] && SUFIXO="-desfazer" || SUFIXO=""
NOME="$MODULO$SUFIXO-$MODO-$(date +%H%M%S)"
TEMP="/tmp/acertos-crm-s3a"

limpar() { docker exec -u 0 "$CONTEINER" rm -rf "$TEMP" >/dev/null 2>&1 || true; }
trap limpar EXIT

docker exec -u 0 "$CONTEINER" sh -c "rm -rf $TEMP && mkdir -p $TEMP && chmod 777 $TEMP"
docker cp "$RAIZ/backend/scripts" "$CONTEINER:$TEMP/scripts"

if [ -n "$DESFAZER" ]; then
  [ -f "$DESFAZER" ] || { echo "registro não encontrado: $DESFAZER" >&2; exit 2; }
  docker cp "$DESFAZER" "$CONTEINER:$TEMP/registro-entrada.jsonl"
  ARGS+=(--desfazer "$TEMP/registro-entrada.jsonl")
elif [ "$MODO" = "aplicado" ]; then
  ARGS+=(--saida "$TEMP/registro.jsonl")
fi

echo "== $MODULO ${ARGS[*]:-} [$MODO] commit $(git -C "$RAIZ" rev-parse --short HEAD) em $(date -Is) ==" | tee "$PASTA_SAIDA/$NOME.txt"
docker exec -w /app -e PYTHONPATH="$TEMP:/app" -e PYTHONUTF8=1 "$CONTEINER" \
  python -m scripts."$MODULO" "${ARGS[@]}" 2>&1 | tee -a "$PASTA_SAIDA/$NOME.txt"

if [ -z "$DESFAZER" ] && [ "$MODO" = "aplicado" ]; then
  docker cp "$CONTEINER:$TEMP/registro.jsonl" "$PASTA_SAIDA/$NOME.jsonl" 2>/dev/null \
    && echo "registro para o desfazer: $PASTA_SAIDA/$NOME.jsonl"
fi
echo "saída guardada em $PASTA_SAIDA/$NOME.txt"
