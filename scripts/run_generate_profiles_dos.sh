#!/usr/bin/env bash
# ==============================================================================
# Script dedicado para generar Perfiles de Dolan & Moré, boxplots de tiempo,
# diagramas de gap y actividad de Branch-and-Cut (`experiments/generate_profiles.py`)
# uniendo `outputs/results/main_experiments_latest.csv` con los nuevos CSV
# (600s / 1800s), y guardando TODAS las figuras y resultados en `output_dos/`.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

if [[ -f "${PROJECT_ROOT}/.env" ]]; then
    # shellcheck disable=SC1091
    set -a
    source "${PROJECT_ROOT}/.env"
    set +a
fi

DISCORD_WEBHOOK_URL="${DISCORD_WEBHOOK_URL:-}"
HOST_TAG="$(hostname 2>/dev/null || echo 'servidor')"
START_EPOCH="$(date +%s)"

format_elapsed() {
    local secs=$(( $(date +%s) - START_EPOCH ))
    printf "%02dh:%02dm:%02ds" $((secs/3600)) $(( (secs%3600)/60 )) $((secs%60))
}

notify_discord() {
    local title="$1"
    local description="$2"
    local color="$3"

    if [[ -z "${DISCORD_WEBHOOK_URL}" ]]; then
        return 0
    fi

    local payload
    payload=$(python3 -c '
import json, sys
title, desc, color = sys.argv[1], sys.argv[2], int(sys.argv[3])
print(json.dumps({
    "embeds": [{
        "title": title,
        "description": desc,
        "color": color
    }]
}))
' "$title" "$description" "$color" 2>/dev/null || true)

    if [[ -n "$payload" ]]; then
        curl -fsSL -X POST -H "Content-Type: application/json" \
            -d "$payload" \
            "$DISCORD_WEBHOOK_URL" >/dev/null 2>&1 || true
    fi
}

on_error() {
    local exit_code="$?"
    local line_no="${1:-unknown}"
    local elapsed
    elapsed="$(format_elapsed)"
    echo ""
    echo "[ERROR] $(basename "$0") falló en la línea ${line_no} (código: ${exit_code}, tiempo: ${elapsed})." >&2
    notify_discord \
        "❌ Fallo en $(basename "$0") (${HOST_TAG})" \
        "Host: \`${HOST_TAG}\`\nLínea: \`${line_no}\` | Exit code: \`${exit_code}\`\nTiempo transcurrido: \`${elapsed}\`" \
        15158332
    exit "$exit_code"
}

on_interrupt() {
    local elapsed
    elapsed="$(format_elapsed)"
    echo ""
    echo "[INTERRUMPIDO] $(basename "$0") detenido manualmente tras ${elapsed}." >&2
    notify_discord \
        "⚠️ Generación de perfiles interrumpida: $(basename "$0") (${HOST_TAG})" \
        "Host: \`${HOST_TAG}\`\nDetenido manualmente tras \`${elapsed}\`." \
        16753920
    exit 130
}

trap 'on_error $LINENO' ERR
trap 'on_interrupt' INT TERM

VENV_ACTIVATE="${VENV_ACTIVATE:-.venv/bin/activate}"
if [[ -f "$VENV_ACTIVATE" ]]; then
    # shellcheck disable=SC1090
    source "$VENV_ACTIVATE"
fi
export MPLCONFIGDIR="${MPLCONFIGDIR:-/tmp/matplotlib-${USER:-bcp}}"

# Redirige TODAS las salidas (figures/ y results/) a output_dos/
export BCP_OUTPUT_DIR="${PROJECT_ROOT}/output_dos"
OUT_RESULTS_DIR="${BCP_OUTPUT_DIR}/results"
OUT_FIGURES_DIR="${BCP_OUTPUT_DIR}/figures"
mkdir -p "$OUT_RESULTS_DIR" "$OUT_FIGURES_DIR"

TIME_LIMIT="${TIME_LIMIT:-600}"
EXTRA_CSVS=()

usage() {
    cat <<EOF
Uso: $(basename "$0") [archivos_extra.csv ...] [opciones]

Une \`outputs/results/main_experiments_latest.csv\` con los nuevos CSV generados:
  - outputs/results/common_timelimit_600s_latest.csv
  - outputs/results/gurobi_grid10x10_k4_eps000_600s_latest.csv
  - outputs/results/cplex_snap_facebook_k4_eps005_1800s_latest.csv

Y genera todos los perfiles y gráficos en \`output_dos/\`
(sin modificar \`outputs/\`).

Opciones:
  --time-limit SEG  Límite de tiempo de referencia para las líneas punteadas (por defecto: ${TIME_LIMIT}s).
  -h, --help        Muestra esta ayuda.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --time-limit)
            TIME_LIMIT="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            EXTRA_CSVS+=("$1")
            shift
            ;;
    esac
done

CANDIDATES=(
    "${PROJECT_ROOT}/outputs/results/main_experiments_latest.csv"
    "${PROJECT_ROOT}/outputs/results/common_timelimit_600s_latest.csv"
    "${PROJECT_ROOT}/outputs/results/gurobi_grid10x10_k4_eps000_600s_latest.csv"
    "${PROJECT_ROOT}/outputs/results/cplex_snap_facebook_k4_eps005_1800s_latest.csv"
)
if [[ "${#EXTRA_CSVS[@]}" -gt 0 ]]; then
    CANDIDATES+=("${EXTRA_CSVS[@]}")
fi

INPUT_CSVS=()
for f in "${CANDIDATES[@]}"; do
    if [[ -f "$f" ]]; then
        INPUT_CSVS+=("$f")
    fi
done

if [[ "${#INPUT_CSVS[@]}" -eq 0 ]]; then
    echo "ERROR: No se encontraron archivos CSV de resultados para unir." >&2
    exit 1
fi

MERGED_CSV="${OUT_RESULTS_DIR}/merged_experiments_latest.csv"

echo "=============================================================================="
echo " Generando Perfiles de Dolan & Moré y Análisis B&C -> output_dos/"
echo " Archivos CSV unidos (${#INPUT_CSVS[@]}):"
for f in "${INPUT_CSVS[@]}"; do
    echo "   - $f"
done
echo " CSV unificado           : ${MERGED_CSV}"
echo " Carpeta de salida       : ${BCP_OUTPUT_DIR}"
echo " Time limit de referencia: ${TIME_LIMIT}s"
echo "=============================================================================="

python - "$MERGED_CSV" "${INPUT_CSVS[@]}" <<'PYEOF'
import sys
from pathlib import Path
import pandas as pd

out_path = Path(sys.argv[1])
csv_paths = [Path(p) for p in sys.argv[2:]]
dfs = [pd.read_csv(p) for p in csv_paths]
df = pd.concat(dfs, ignore_index=True)
key_cols = [c for c in ("instance", "solver", "k", "epsilon") if c in df.columns]
if key_cols:
    df = df.drop_duplicates(subset=key_cols, keep="last")
df.to_csv(out_path, index=False, encoding="utf-8")
print(f"CSV unificado guardado en: {out_path} ({len(df)} filas)")
PYEOF

python experiments/generate_profiles.py "$MERGED_CSV" --time-limit "$TIME_LIMIT"

ELAPSED_TOTAL="$(format_elapsed)"
notify_discord \
    "✅ Finalizado: $(basename "$0") (${HOST_TAG})" \
    "Carpeta salida: \`output_dos/\`\nCSV unido: \`output_dos/results/merged_experiments_latest.csv\`\nTiempo: \`${ELAPSED_TOTAL}\`" \
    3066993

echo ""
echo "=============================================================================="
echo " Gráficos y resúmenes generados en ${ELAPSED_TOTAL} dentro de ${BCP_OUTPUT_DIR}:"
echo "   - ${OUT_FIGURES_DIR}/perfil_dolan_more_tiempo.png"
echo "   - ${OUT_FIGURES_DIR}/boxplot_tiempo.png"
echo "   - ${OUT_FIGURES_DIR}/diagrama_gap.png"
echo "   - ${OUT_FIGURES_DIR}/actividad_branch_and_cut.png"
echo "   - ${OUT_RESULTS_DIR}/performance_ratios.csv"
echo "   - ${OUT_RESULTS_DIR}/branch_and_cut_summary.csv"
echo "=============================================================================="
