# Particionamiento Balanceado y Conexo de Grafos (BCP_k)

Proyecto desarrollado para el curso de **Optimización** de la Universidad de Concepción (UdeC). Este repositorio contiene la implementación en Python de un modelo de Programación Lineal Entera (PLE) mediante **Branch-and-Cut** para resolver el problema de particionamiento balanceado y conexo de grafos ($BCP_k$), comparando el rendimiento de los solvers comerciales **Gurobi** y **CPLEX** bajo restricciones avanzadas de ruptura de simetrías (**R6**), cortes perezosos de conectividad por separadores nodales minimales (**R4**) y tolerancia paramétrica de balance (**R2**).

---

## Integrantes
- Sebastián Garcias
- Jesús Guevara
- Francisco Cifuentes
- Rodrigo Bascuñán
- Marcos Martínez

---

## Estructura del Repositorio

```text
bcp_k_optimization/
├── data/
│   ├── raw/                        # Grafos originales comprimidos (SNAP, Matrix Market)
│   ├── processed/                  # 18 instancias preprocesadas en formato .adjlist
│   └── graphml/                    # Grafos exportados a .graphml para Gephi / Cytoscape / yEd
├── src/
│   ├── __init__.py                 # Exportación perezosa (lazy imports) del paquete
│   ├── model_gurobi.py             # Implementación del PLE con gurobipy (R1 - R6)
│   ├── model_cplex.py              # Implementación equivalente con docplex / CPLEX
│   ├── callbacks.py                # Separador BFS/DFS, poda minimal y Lazy Callback (R4)
│   ├── instance_loader.py          # Módulo de carga y generación de instancias de prueba
│   ├── license.py                  # Detección y validación multiplataforma de gurobi.lic
│   └── utils.py                    # Funciones compartidas, cotas R2 y despachador solve_bcp
├── experiments/
│   ├── run_experiments.py          # Motor principal de ejecución por solver, instancia, k y ε
│   ├── parameter_sweep.py          # Barridos de sensibilidad (ε), escalabilidad y ablación R6
│   └── generate_profiles.py        # Perfiles de Dolan y Moré, boxplots y actividad Branch-and-Cut
├── scripts/
│   ├── run_main_experiments.sh     # Script maestro (10 instancias curadas, paralelo o secuencial)
│   ├── run_parameter_sweep.sh      # Script para barridos (epsilon, scalability, ablation_r6)
│   ├── run_generate_profiles.sh    # Script para generar gráficos y perfiles desde CSV
│   ├── run_common_timelimit_experiments.sh # Corridas extendidas (600s) para instancias en TIME_LIMIT
│   ├── run_gurobi_grid10x10.sh     # Corrida dedicada Gurobi en grid_10x10 (k=4, ε=0.00, 600s)
│   ├── run_cplex_snap_facebook.sh  # Corrida dedicada CPLEX en snap_facebook (k=4, ε=0.05, 1800s)
│   ├── run_parameter_sweep_dos.sh  # Barridos consolidados (main + extendidos) en output_dos/
│   ├── run_generate_profiles_dos.sh# Perfiles consolidados (main + extendidos) en output_dos/
│   ├── export_graphml.py           # Convierte los .adjlist de data/processed/ a .graphml
│   ├── visualize_partition.py      # Dibuja particiones (PNG) y exporta .graphml coloreados
│   └── test_server_connection.sh   # Verificación de conexión SSH y entorno remoto
├── tests/
│   ├── __init__.py
│   ├── test_model.py               # Pruebas unitarias de restricciones y factibilidad (Gurobi)
│   ├── test_model_cplex.py         # Pruebas unitarias y validación cruzada (CPLEX)
│   └── test_callbacks.py           # Pruebas unitarias y de estrés para el separador nodal R4
├── outputs/
│   ├── logs/                       # Archivos de registro (.log) nativos de Gurobi y CPLEX
│   ├── results/                    # Tablas CSV consolidadas (tiempos, gaps, quiebres, ablación)
│   └── figures/                    # Gráficos y curvas generadas en alta resolución (300 DPI)
├── .env.example                    # Plantilla para variables de entorno de conexión remota
├── .gitignore
├── README.md
└── requirements.txt
```

---

## Instalación y Configuración

El proyecto requiere **Python 3.9+**.

```bash
# 1. Crear y activar entorno virtual
python3 -m venv .venv
source .venv/bin/activate

# 2. Actualizar pip e instalar dependencias
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Pruebas Unitarias

Para verificar la formulación del modelo, cotas de balance y cortes de conectividad:

```bash
pytest tests/test_model.py tests/test_callbacks.py
```

---

## Ejecución con Scripts Bash (`scripts/`)

Los scripts en `scripts/` automatizan la activación del entorno virtual (`.venv`), la gestión de logs en `outputs/logs/`, la ejecución paralela o secuencial (sintonizada para **`Intel(R) Xeon(R) Gold 5320T CPU @ 2.30GHz`** con 20 núcleos físicos / 40 hilos) y las notificaciones opcionales vía `DISCORD_WEBHOOK_URL` en `.env`.

Si es la primera vez que los ejecutas, asegúrate de darles permisos de ejecución:

```bash
chmod +x scripts/*.sh
```

Por defecto evalúan la selección curada de **10 instancias** representativas de las tres familias topológicas (`fem_can_24`, `karate_club`, `fem_can_61`, `les_miserables`, `grid_10x10`, `ba_n100_m2`, `er_n100_p006`, `power_bcspwr03`, `ba_n150_m2`, `snap_facebook`).

### Flujo principal en 4 pasos (reutilizando el CSV maestro)

#### 1. Ejecutar el experimento maestro (~40 – 45 min)
Corre Gurobi (8 hilos físicos) y CPLEX (8 hilos físicos) en paralelo para todas las combinaciones de $k \in \{2, 3, 4\}$ y $\varepsilon \in \{0.00, 0.05, 0.10, 0.15\}$ con límite de 90 s por corrida, y guarda el resultado consolidado en `outputs/results/main_experiments_latest.csv`:

```bash
./scripts/run_main_experiments.sh --parallel
```

Opciones útiles de `run_main_experiments.sh`:
- `./scripts/run_main_experiments.sh` — modo secuencial (un solver a la vez con 16 hilos dedicados).
- `--all-instances` — evalúa las 18 instancias de `data/processed/` en lugar de las 10 curadas.
- `--gurobi-only` / `--cplex-only` — ejecuta un único solver.
- `--time-limit SEG` — sobrescribe el límite de tiempo por corrida (por defecto `90`).

#### 2. Generar análisis de sensibilidad ($\varepsilon$) y escalabilidad desde el CSV maestro (~5 s)
Reutiliza `outputs/results/main_experiments_latest.csv` mediante `--from-csv` sin volver a resolver las instancias:

```bash
# Curva y tabla de compromiso de balance (outputs/figures/compromiso_epsilon.png)
./scripts/run_parameter_sweep.sh epsilon --from-csv

# Escalabilidad, puntos de quiebre (global y por familia) y gap vs tiempo
./scripts/run_parameter_sweep.sh scalability --from-csv
```

*(Si deseas ejecutar los barridos desde cero en lugar de usar un CSV previo, omite `--from-csv`; también puedes pasar `--parallel`, `--all-instances`, `--gurobi-only`, `--cplex-only` o `--time-limit SEG`, o usar `all` para correr `epsilon`, `scalability` y `ablation_r6` en secuencia).*

#### 3. Ejecutar el estudio de ablación de Ruptura de Simetrías R6 (~12 – 15 min)
Compara el desempeño **Con R6 vs. Sin R6** ($k \in \{2, 3, 4\}$, $\varepsilon = 0.05$, límite 60 s por defecto) sobre las instancias pequeñas y medianas:

```bash
./scripts/run_parameter_sweep.sh ablation_r6 --gurobi-only
```

#### 4. Generar Perfiles de Dolan & Moré, actividad de Branch-and-Cut y particiones (~10 s)
Genera `perfil_dolan_more_tiempo.png`, `boxplot_tiempo.png`, `diagrama_gap.png`, `actividad_branch_and_cut.png` y las figuras comparativas de grafos particionados en `outputs/figures/`:

```bash
./scripts/run_generate_profiles.sh --with-partitions --time-limit 90
```

*(También puedes pasar rutas de CSV específicos como argumentos posicionales antes de las opciones).*

### Scripts adicionales (corridas extendidas y consolidación en `output_dos/`)
- `./scripts/run_common_timelimit_experiments.sh` — re-ejecuta con 600 s las instancias que alcanzaron `TIME_LIMIT` en común (`er_n100_p006`, $k \in \{3, 4\}$).
- `./scripts/run_gurobi_grid10x10.sh` — corrida dedicada de Gurobi en `grid_10x10` ($k=4$, $\varepsilon=0.00$, 600 s).
- `./scripts/run_cplex_snap_facebook.sh` — corrida dedicada de CPLEX en `snap_facebook` ($k=4$, $\varepsilon=0.05$, 1800 s).
- `./scripts/run_parameter_sweep_dos.sh {epsilon|scalability|all}` y `./scripts/run_generate_profiles_dos.sh` — combinan `main_experiments_latest.csv` con los CSV extendidos y guardan todas las tablas y gráficos en `output_dos/`.

---

## Ejecución Directa Sólo con Archivos Python

Si prefieres prescindir de los scripts `.sh` (por ejemplo, en Windows, en otro entorno local o para corridas puntuales), asegúrate primero de tener activo el entorno virtual y ubicarte en la raíz del repositorio:

```bash
source .venv/bin/activate
```

### 1. Ejecutar experimentos (`experiments/run_experiments.py`)

**Prueba rápida personalizada:**
```bash
python experiments/run_experiments.py \
    --solvers gurobi \
    --instances karate_club \
    --k-values 2 3 \
    --epsilons 0.05 \
    --threads 4 \
    --time-limit 30
```

**Corrida maestra equivalente (10 instancias curadas, Gurobi + CPLEX):**
```bash
python experiments/run_experiments.py \
    --solvers gurobi cplex \
    --instances fem_can_24 karate_club fem_can_61 les_miserables grid_10x10 ba_n100_m2 er_n100_p006 power_bcspwr03 ba_n150_m2 snap_facebook \
    --k-values 2 3 4 \
    --epsilons 0.00 0.05 0.10 0.15 \
    --time-limit 90 \
    --threads 8 \
    --output-csv outputs/results/main_experiments_latest.csv
```

Otras banderas disponibles en `experiments/run_experiments.py`:
- Omitir `--instances` ejecuta todas las instancias de `data/processed/`.
- `--no-symmetry-breaking` desactiva las restricciones de ruptura de simetrías (**R6**).
- `--no-lazy-connectivity` desactiva los cortes perezosos de conectividad (**R4**).

### 2. Barridos paramétricos y ablación R6 (`experiments/parameter_sweep.py`)

**Opción A — Analizar un CSV ya generado (`--from-csv`, sin volver a resolver):**
```bash
python experiments/parameter_sweep.py epsilon --from-csv outputs/results/main_experiments_latest.csv
python experiments/parameter_sweep.py scalability --from-csv outputs/results/main_experiments_latest.csv --time-limit 90
```

**Opción B — Ejecutar los solvers directamente desde `parameter_sweep.py`:**
```bash
# Barrido de sensibilidad a epsilon
python experiments/parameter_sweep.py epsilon \
    --solvers gurobi cplex \
    --k-values 2 3 \
    --epsilons 0.00 0.05 0.10 0.15 \
    --time-limit 90 \
    --threads 8

# Barrido de escalabilidad
python experiments/parameter_sweep.py scalability \
    --solvers gurobi cplex \
    --k-values 2 3 4 \
    --epsilons 0.05 \
    --time-limit 90 \
    --threads 8

# Estudio de ablación Con R6 vs Sin R6
python experiments/parameter_sweep.py ablation_r6 \
    --solvers gurobi \
    --k-values 2 3 4 \
    --epsilons 0.05 \
    --time-limit 60 \
    --threads 8
```

### 3. Perfiles de Dolan & Moré y actividad Branch-and-Cut (`experiments/generate_profiles.py`)
Recibe uno o más archivos CSV generados por `run_experiments.py` o `parameter_sweep.py`:

```bash
python experiments/generate_profiles.py outputs/results/main_experiments_latest.csv --time-limit 90
```

Las tablas se guardan en `outputs/results/` (`performance_ratios.csv`, `branch_and_cut_summary.csv`) y los gráficos en `outputs/figures/` (`perfil_dolan_more_tiempo.png`, `boxplot_tiempo.png`, `diagrama_gap.png`, `actividad_branch_and_cut.png`).

### 4. Exportación a GraphML y visualización de particiones (`scripts/*.py`)
Para convertir los 18 grafos de `data/processed/` a `.graphml` (compatibles con **Gephi**, **Cytoscape** y **yEd**):
```bash
python scripts/export_graphml.py
```

Para resolver una instancia, dibujar su partición en `.png` (`outputs/figures/`) y exportar el `.graphml` (`data/graphml/partitions/`) con atributos de bloque (`partition`, `block_size`) y aristas cortadas (`is_cut_edge`):
```bash
# Partición simple
python scripts/visualize_partition.py --instance grid_10x10 --k 2 --epsilon 0.05 --solver gurobi

# Comparar visualmente Sin R4 (desconectado) vs Con R4 (conexo)
python scripts/visualize_partition.py --instance karate_club --k 2 --epsilon 0.05 --compare-r4

# Comparar el efecto de relajar el balance (eps=0.00 vs eps=0.15)
python scripts/visualize_partition.py --instance karate_club --k 2 --compare-epsilons 0.00 0.15
```

---

## Ejecución Remota en Servidor (Chome / Luthier)

1. **Verificación rápida de conexión SSH y entorno remoto:**
   ```bash
   chmod +x scripts/test_server_connection.sh
   ./scripts/test_server_connection.sh
   ```
2. **Sincronización de resultados desde el servidor a tu máquina local:**
   *(El servidor `chome` no cuenta con `rsync`, por lo que se recomienda transferir comprimido vía `ssh` + `tar` o con `scp`)*:
   ```bash
   # Traer figuras, resultados y logs comprimidos al vuelo
   ssh grupo12@chome.inf.udec.cl "tar -czf - -C ~/BCP-K-Optimization outputs/figures outputs/results outputs/logs" | tar -xzf -

   # Alternativa directa con scp (incluyendo opcionalmente una carpeta de ejecución específica)
   scp -r \
     grupo12@chome.inf.udec.cl:~/BCP-K-Optimization/outputs/figures \
     grupo12@chome.inf.udec.cl:~/BCP-K-Optimization/outputs/results \
     grupo12@chome.inf.udec.cl:~/BCP-K-Optimization/outputs/logs \
     ./outputs/
   ```
