"""
Barridos paramétricos y estudio de ablación para BCP_k (reutilizan `run_experiments`).

1. `epsilon`     — Sensibilidad a ε ∈ {0.00, 0.05, 0.10, 0.15}: curva de compromiso entre el
                   balance de los bloques y el número de aristas cortadas Z = Σ y_ij, incluyendo
                   el desbalance efectivo observado frente al permitido.
2. `scalability` — Escalabilidad en n y k ∈ {2, 3, 4, 5}: identifica el punto de quiebre global
                   y desglosado por familia topológica, resume la actividad de Branch-and-Cut
                   y muestra, a partir de los logs, cómo el MIPGap se estanca en el tiempo.
3. `ablation_r6` — Estudio de ablación de las restricciones de ruptura de simetrías (R6):
                   compara ejecución Con R6 vs Sin R6 en tiempo, nodos B&B, cortes R4 y gap.

Con `--from-csv` no se resuelve nada: solo se analiza un CSV ya generado (por ejemplo, el
traído desde el servidor con rsync junto con su carpeta outputs/logs/).

Ejemplos:
    python experiments/parameter_sweep.py epsilon --solvers gurobi cplex --time-limit 300
    python experiments/parameter_sweep.py scalability --solvers gurobi cplex --time-limit 600
    python experiments/parameter_sweep.py ablation_r6 --solvers gurobi --time-limit 120
    python experiments/parameter_sweep.py scalability --controlled --time-limit 90 --threads 8 --k-values 2 3 4
    python experiments/parameter_sweep.py scalability --from-csv outputs/results/sweep_scalability_<FECHA>.csv
"""

from __future__ import annotations

import argparse
from datetime import datetime
import math
from pathlib import Path
import re
import sys
from typing import Dict, List, Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import pandas as pd

from experiments.generate_profiles import (
    CATEGORICAL,
    FIG_DIR,
    MIN_RUNTIME,
    RESULTS_DIR,
    SOLVED_STATUSES,
    SOLVER_STYLE,
    TEXT_SECONDARY,
    apply_style,
    branch_and_cut_summary,
    drop_errors,
    ordered_solvers,
    plot_branch_and_cut_activity,
    plt,
)

LOGS_DIR = PROJECT_ROOT / "outputs" / "logs"

DEFAULT_ABLATION_INSTANCES = [
    "fem_can_24",
    "karate_club",
    "power_bcspwr01",
    "power_bcspwr02",
    "les_miserables",
    "grid_10x10",
]


def _k_color(k: int, ks: Sequence[int]) -> str:
    return CATEGORICAL[list(ks).index(k) % len(CATEGORICAL)]


def _read_csv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df["solver"] = df["solver"].astype(str).str.upper()
    df["epsilon"] = df["epsilon"].astype(float).round(4)
    df = drop_errors(df)
    df["closed"] = df["status"].isin(SOLVED_STATUSES)
    return df


def _run(
    experiment: str,
    instance_names: Optional[List[str]],
    solvers: Sequence[str],
    k_values: Sequence[int],
    epsilons: Sequence[float],
    time_limit: float,
    threads: Optional[int] = None,
) -> Path:
    from experiments.run_experiments import run_experiments
    from src.instance_loader import load_instances

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_path = RESULTS_DIR / f"sweep_{experiment}_{stamp}.csv"
    run_experiments(
        instances=load_instances(names=instance_names),
        solvers=solvers,
        k_values=k_values,
        epsilons=epsilons,
        time_limit=time_limit,
        threads=threads,
        output_csv=csv_path,
        logs_dir=LOGS_DIR / f"sweep_{experiment}_{stamp}",
    )
    return csv_path


def _run_ablation_r6(
    instance_names: Optional[List[str]],
    solvers: Sequence[str],
    k_values: Sequence[int],
    epsilons: Sequence[float],
    time_limit: float,
    threads: Optional[int] = None,
) -> Path:
    """Ejecuta cada configuración con `use_symmetry_breaking=True` y `False` y consolida en un solo CSV."""
    from experiments.run_experiments import run_experiments
    from src.instance_loader import load_instances

    target_names = instance_names or DEFAULT_ABLATION_INSTANCES
    instances = load_instances(names=target_names)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    csv_path = RESULTS_DIR / f"sweep_ablation_r6_{stamp}.csv"
    log_root = LOGS_DIR / f"sweep_ablation_r6_{stamp}"

    dfs: List[pd.DataFrame] = []
    for use_r6 in (True, False):
        tmp_csv = RESULTS_DIR / f"_tmp_ablation_r6_{'on' if use_r6 else 'off'}_{stamp}.csv"
        df_part = run_experiments(
            instances=instances,
            solvers=solvers,
            k_values=k_values,
            epsilons=epsilons,
            time_limit=time_limit,
            threads=threads,
            use_symmetry_breaking=use_r6,
            output_csv=tmp_csv,
            logs_dir=log_root,
        )
        dfs.append(df_part)
        if tmp_csv.exists():
            tmp_csv.unlink()

    combined = pd.concat(dfs, ignore_index=True)
    combined.to_csv(csv_path, index=False, encoding="utf-8")
    print(f"\nResultados consolidados de ablación R6 guardados en: {csv_path}")
    return csv_path


def _generate_controlled_instances(
    families: Sequence[str],
    seed: int = 42,
    grid_sides: Sequence[int] = (5, 6, 7, 8, 9, 10, 11, 12),
    ba_sizes: Sequence[int] = (25, 50, 75, 100, 125, 150, 200),
    er_sizes: Sequence[int] = (25, 40, 55, 70, 85, 100),
    er_avg_degree: float = 6.0,
) -> Dict[str, "nx.Graph"]:
    """
    Genera escaleras homogéneas controladas por familia (ceteris paribus: solo varía n).
    Todos los grafos se verifican conexos y se reindexan en 1..n con `preprocess_graph`.
    """
    import networkx as nx
    from src.utils import preprocess_graph

    instances: Dict[str, nx.Graph] = {}
    fam_set = [f.strip().lower() for f in families]

    if "grid" in fam_set:
        for side in grid_sides:
            g = preprocess_graph(nx.grid_2d_graph(side, side))
            name = f"grid_{side}x{side}"
            g.graph.update({"name": name, "family": "grid_2d", "seed": seed})
            instances[name] = g

    if "ba" in fam_set:
        for n in ba_sizes:
            g = preprocess_graph(nx.barabasi_albert_graph(n, 2, seed=seed))
            name = f"ba_n{n}_m2"
            g.graph.update({"name": name, "family": "ba_m2", "seed": seed})
            instances[name] = g

    if "er" in fam_set:
        for n in er_sizes:
            p = min(1.0, er_avg_degree / max(1, n - 1))
            # Buscar primera semilla determinista que produzca un grafo conexo de n nodos exactos
            chosen = None
            used_seed = seed
            for offset in range(200):
                cand = nx.erdos_renyi_graph(n, p, seed=seed + offset)
                if nx.is_connected(cand) and cand.number_of_nodes() == n:
                    chosen = cand
                    used_seed = seed + offset
                    break
            if chosen is None:
                raise RuntimeError(f"No se pudo generar ER conexo para n={n}, p={p:.4f}")
            g = preprocess_graph(chosen)
            name = f"er_n{n}_d{int(round(er_avg_degree))}"
            g.graph.update({"name": name, "family": f"er_d{int(round(er_avg_degree))}", "seed": used_seed})
            instances[name] = g

    return instances


def _run_controlled_scalability(
    families: Sequence[str],
    solvers: Sequence[str],
    k_values: Sequence[int],
    epsilons: Sequence[float],
    time_limit: float,
    threads: int,
    seed: int = 42,
    resume_csv: Optional[Path] = None,
) -> Path:
    """
    Ejecuta el barrido de escalabilidad controlada con `threads` y `time_limit`
    estrictamente constantes en todas las corridas. Guarda incrementalmente fila a fila.
    """
    from experiments.run_experiments import get_solver_fn
    from src.utils import compute_graph_metrics

    instances = _generate_controlled_instances(families=families, seed=seed)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if resume_csv is not None and resume_csv.exists():
        csv_path = resume_csv
        existing_df = pd.read_csv(csv_path)
        records = existing_df.to_dict("records")
        done_keys = {
            (str(r["instance"]), str(r["solver"]).upper(), int(r["k"]), round(float(r["epsilon"]), 4))
            for r in records
        }
        logs_dir = LOGS_DIR / f"sweep_scalability_controlled_resume_{stamp}"
        print(f"[resume] Cargadas {len(records)} corridas previas desde {csv_path}")
    else:
        csv_path = resume_csv or (RESULTS_DIR / f"sweep_scalability_controlled_{stamp}.csv")
        records = []
        done_keys = set()
        logs_dir = LOGS_DIR / f"sweep_scalability_controlled_{stamp}"

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    total = len(instances) * len(k_values) * len(epsilons) * len(solvers)
    step = 0

    for inst_name, graph in instances.items():
        m = compute_graph_metrics(graph)
        fam = graph.graph.get("family", "unknown")
        for k in k_values:
            if m["num_nodes"] < k:
                continue
            for eps in epsilons:
                for solver in solvers:
                    step += 1
                    s_norm = solver.strip().lower()
                    s_upper = s_norm.upper()
                    key = (inst_name, s_upper, int(k), round(float(eps), 4))
                    if key in done_keys:
                        print(f"[{step}/{total}] SKIP {inst_name} | {s_upper} | k={k} | eps={eps:.2f}")
                        continue

                    log_file = logs_dir / s_norm / f"{inst_name}_k{k}_eps{int(round(eps * 100)):03d}.log"
                    log_file.parent.mkdir(parents=True, exist_ok=True)
                    print(
                        f"[{step}/{total}] {fam} :: {inst_name} (n={m['num_nodes']}, m={m['num_edges']}, "
                        f"d={m['avg_degree']:.2f}) | {s_upper} | k={k} | eps={eps:.2f} | "
                        f"th={threads} | tl={int(time_limit)}s ...",
                        end=" ",
                        flush=True,
                    )

                    res: Dict[str, object] = {"status": "ERROR"}
                    try:
                        res = get_solver_fn(s_norm)(
                            graph=graph,
                            k=k,
                            epsilon=eps,
                            time_limit=time_limit,
                            threads=threads,
                            use_symmetry_breaking=True,
                            use_lazy_connectivity=True,
                            log_file=str(log_file),
                            verbose=False,
                        )
                        if res.get("model") is not None and hasattr(res["model"], "dispose"):
                            res["model"].dispose()
                        gap_pct = 100.0 * float(res["mip_gap"]) if res.get("mip_gap") is not None else float("nan")
                        print(
                            f"-> {res.get('status')} | Z={res.get('objective')} | "
                            f"gap={gap_pct:.2f}% | t={float(res.get('runtime') or 0.0):.2f}s",
                            flush=True,
                        )
                        if res.get("status") == "INTERRUPTED":
                            print("\n[Interrumpido por el usuario — progreso guardado en CSV]")
                            return csv_path
                    except KeyboardInterrupt:
                        print("\n[Interrumpido por el usuario — progreso guardado en CSV]")
                        return csv_path
                    except Exception as exc:
                        res["error"] = f"{type(exc).__name__}: {exc}"
                        print(f"-> ERROR ({res['error']})", flush=True)

                    records.append({
                        "instance": inst_name,
                        "family": fam,
                        "seed": graph.graph.get("seed", seed),
                        "solver": s_upper,
                        "k": int(k),
                        "epsilon": round(float(eps), 4),
                        "threads": int(threads),
                        "time_limit": float(time_limit),
                        "use_symmetry_breaking": True,
                        "use_lazy_connectivity": True,
                        **m,
                        "status": res.get("status"),
                        "objective": res.get("objective"),
                        "best_bound": res.get("best_bound"),
                        "mip_gap": res.get("mip_gap"),
                        "runtime": round(float(res["runtime"]), 4) if res.get("runtime") is not None else None,
                        "node_count": res.get("node_count", 0),
                        "lazy_cuts_added": res.get("lazy_cuts_added", 0),
                        "partition_connected": res.get("is_connected", False),
                        "log_file": str(log_file.relative_to(PROJECT_ROOT)),
                        "error": res.get("error"),
                    })
                    pd.DataFrame(records).to_csv(csv_path, index=False, encoding="utf-8")

    return csv_path


# ---------------------------------------------------------------------------
# 1. Barrido de ε
# ---------------------------------------------------------------------------
def epsilon_tradeoff_table(df: pd.DataFrame) -> pd.DataFrame:
    """
    Para cada (solver, instancia, k): Z_rel(ε) = Z(ε) / Z(ε_ref), con ε_ref el menor ε con solución.
    ahorro_cortes_pct = 100·(1 − Z_rel): cuántos cortes se ahorran al relajar el balance.
    Incluye cotas teóricas [l_min, u_max], tamaños reales y desbalance efectivo si están presentes.
    """
    keys = ["solver", "instance", "k"]
    refs = (df[df["objective"].notna()].sort_values("epsilon")
            .drop_duplicates(subset=keys, keep="first")[keys + ["objective", "epsilon"]]
            .rename(columns={"objective": "z_ref", "epsilon": "eps_ref"}))
    data = df.merge(refs, on=keys, how="left")
    data["z_rel"] = np.where(data["z_ref"] > 0, data["objective"] / data["z_ref"], np.nan)
    data["ahorro_cortes_pct"] = 100.0 * (1.0 - data["z_rel"])

    base_cols = keys + [
        "family", "num_nodes", "epsilon", "status", "closed", "objective", "best_bound",
        "mip_gap", "runtime",
    ]
    extra_cols = [
        c for c in ("l_min", "u_max", "min_block_size", "max_block_size", "observed_imbalance",
                    "lazy_cuts_added", "callback_time", "callback_time_pct")
        if c in data.columns
    ]
    tail_cols = ["eps_ref", "z_ref", "z_rel", "ahorro_cortes_pct"]
    cols = base_cols + extra_cols + tail_cols
    return data[cols].sort_values(keys + ["epsilon"]).reset_index(drop=True)


def plot_epsilon_tradeoff(table: pd.DataFrame, out_path: Path) -> Path:
    """Filas = solver, columnas = familia; una línea por k (mediana sobre las instancias de la familia)."""
    families = sorted(table["family"].dropna().unique())
    solvers = ordered_solvers(table["solver"])
    ks = sorted(table["k"].unique())
    eps_values = sorted(table["epsilon"].unique())

    fig, axes = plt.subplots(len(solvers), len(families), figsize=(3.0 * len(families) + 0.6, 2.9 * len(solvers)),
                             sharex=True, sharey=True, squeeze=False)
    for i, solver in enumerate(solvers):
        for j, fam in enumerate(families):
            ax = axes[i][j]
            sub = table[(table["solver"] == solver) & (table["family"] == fam)]
            for k in ks:
                g = sub[sub["k"] == k].groupby("epsilon").agg(z=("z_rel", "median"), closed=("closed", "all"))
                if g["z"].notna().any():
                    color = _k_color(k, ks)
                    ax.plot(g.index, g["z"], color=color, label=f"k={k}", zorder=2)
                    ax.scatter(g.index, g["z"], s=40, zorder=3, linewidth=1.5, edgecolor=color,
                               facecolor=[color if c else "white" for c in g["closed"]])
            ax.set_xticks(eps_values)
            ax.set_xticklabels([f"{e:.2f}" for e in eps_values])
            if i == 0:
                ax.set_title(fam, fontsize=10)
            if j == 0:
                ax.set_ylabel(f"{solver}\n" + r"$Z(\varepsilon)\,/\,Z(\varepsilon_{ref})$", fontsize=9)
            if i == len(solvers) - 1:
                ax.set_xlabel(r"tolerancia $\varepsilon$")
    handles, labels = next((ax.get_legend_handles_labels() for ax in axes.flat if ax.get_legend_handles_labels()[0]),
                           ([], []))
    fig.legend(handles, labels, loc="lower center", ncol=len(ks), bbox_to_anchor=(0.5, 1.0))
    fig.text(0.5, -0.02, "Marcador hueco: al menos una instancia no cerró la prueba dentro del límite de tiempo.",
             ha="center", fontsize=8, color=TEXT_SECONDARY)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def analyze_epsilon(csv_path: Path) -> Dict[str, Path]:
    df = _read_csv(csv_path)
    table = epsilon_tradeoff_table(df)
    table_path = RESULTS_DIR / "epsilon_tradeoff.csv"
    table.to_csv(table_path, index=False, encoding="utf-8")
    return {"tabla": table_path, "figura": plot_epsilon_tradeoff(table, FIG_DIR / "compromiso_epsilon.png")}


# ---------------------------------------------------------------------------
# 2. Escalabilidad y punto de quiebre (global y desglosado por familia)
# ---------------------------------------------------------------------------
def breakpoint_table(df: pd.DataFrame, by_family: bool = False) -> pd.DataFrame:
    """
    Por (solver, [family], k, ε): mayor n cerrado y punto de quiebre
    (menor n que no cerró la prueba dentro del límite de tiempo).
    """
    group_cols = ["solver", "family", "k", "epsilon"] if by_family else ["solver", "k", "epsilon"]
    rows = []
    for keys, g in df.groupby(group_cols):
        g = g.sort_values("num_nodes")
        closed, open_ = g[g["closed"]], g[~g["closed"]]
        first = open_.iloc[0] if len(open_) else None
        if by_family:
            solver, family, k, eps = keys
            row: Dict[str, object] = {"solver": solver, "family": family, "k": k, "epsilon": eps}
        else:
            solver, k, eps = keys
            row = {"solver": solver, "k": k, "epsilon": eps}

        row.update({
            "instancias": len(g),
            "cerradas": len(closed),
            "n_max_cerrado": int(closed["num_nodes"].max()) if len(closed) else None,
            "n_quiebre": int(first["num_nodes"]) if first is not None else None,
            "instancia_quiebre": first["instance"] if first is not None else None,
            "gap_en_quiebre_pct": round(100.0 * float(first["mip_gap"]), 2)
            if first is not None and pd.notna(first["mip_gap"]) else None,
        })
        rows.append(row)
    return pd.DataFrame(rows)


def plot_scalability(df: pd.DataFrame, out_path: Path, time_limit: Optional[float]) -> Path:
    """Filas = solver; (a) tiempo vs n, (b) MIPGap final vs n; una línea por k."""
    solvers = ordered_solvers(df["solver"])
    ks = sorted(df["k"].unique())
    data = df.assign(gap_pct=100.0 * df["mip_gap"].astype(float))

    fig, axes = plt.subplots(len(solvers), 2, figsize=(11, 3.6 * len(solvers)), sharex=True, squeeze=False)
    for i, solver in enumerate(solvers):
        ax_t, ax_g = axes[i]
        for k in ks:
            g = (data[(data["solver"] == solver) & (data["k"] == k)]
                 .groupby("num_nodes").agg(t=("runtime", "median"), gap=("gap_pct", "median"),
                                           closed=("closed", "all")))
            if g.empty:
                continue
            color = _k_color(k, ks)
            faces = [color if c else "white" for c in g["closed"]]
            for ax, col in ((ax_t, "t"), (ax_g, "gap")):
                ax.plot(g.index, g[col], color=color, label=f"k={k}", zorder=2)
                ax.scatter(g.index, g[col], s=40, facecolor=faces, edgecolor=color, linewidth=1.5, zorder=3)
        if time_limit:
            ax_t.axhline(time_limit, color=TEXT_SECONDARY, linestyle=":", linewidth=1.2)
            ax_t.annotate("límite de tiempo", xy=(0.0, time_limit), xycoords=("axes fraction", "data"),
                          xytext=(4, 4), textcoords="offset points", fontsize=8, color=TEXT_SECONDARY)
        ax_t.set_yscale("log")
        ax_t.set_ylabel(f"{solver}\ntiempo [s]")
        ax_g.set_ylabel("MIPGap final [%]")
        if i == 0:
            ax_t.set_title("(a) Tiempo de resolución vs n")
            ax_g.set_title("(b) Brecha de optimalidad vs n")
    for ax in axes[-1]:
        ax.set_xlabel("número de nodos n")
    fig.legend(*axes[0][0].get_legend_handles_labels(), loc="lower center", ncol=len(ks), bbox_to_anchor=(0.5, 1.0))
    fig.text(0.5, -0.02, "Marcador hueco: el solver no cerró la prueba (límite de tiempo alcanzado).",
             ha="center", fontsize=8, color=TEXT_SECONDARY)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


_FAMILY_LABELS = {
    "grid_2d": "Mallas 2D",
    "ba_m2": "Barabási–Albert",
    "er_d6": "Erdős–Rényi",
    "mesh_planar": "Mallas / planares",
    "social_scale_free": "Redes sociales",
    "synthetic_random": "Grafos sintéticos",
}

_FAMILY_XTICKS = {
    "grid_2d": [25, 64, 100, 144],
    "ba_m2": [25, 100, 150, 200],
    "er_d6": [25, 55, 70, 100],
}


def plot_scalability_controlled(df: pd.DataFrame, out_path: Path, time_limit: Optional[float]) -> Path:
    """
    Gráfico limpio de escalabilidad separado por familia homogénea (nunca conecta familias distintas):
    Columnas = familias; por solver se muestran Tiempo [s] (log) y Gap [%] vs n.
    """
    from matplotlib.gridspec import GridSpec
    from matplotlib.lines import Line2D

    if df.empty:
        raise ValueError("No hay corridas válidas (todas con ERROR) para graficar la escalabilidad controlada.")
    solvers = ordered_solvers(df["solver"])
    ks = sorted(df["k"].unique())
    fam_order = [f for f in ("grid_2d", "ba_m2", "er_d6") if f in set(df["family"].dropna())]
    other_fams = sorted(set(df["family"].dropna()) - set(fam_order))
    families = fam_order + other_fams
    if not families:
        families = ["all"]
        df = df.assign(family="all")

    data = df.assign(gap_pct=100.0 * df["mip_gap"].astype(float))
    if time_limit is None and "time_limit" in data.columns and data["time_limit"].notna().any():
        time_limit = float(data["time_limit"].dropna().iloc[0])

    n_fams = len(families)
    n_solvers = len(solvers)
    height_ratios: List[float] = []
    solver_rows: List[tuple[int, int]] = []
    cur = 0
    for s_idx in range(n_solvers):
        solver_rows.append((cur, cur + 1))
        height_ratios.extend([2.3, 1.15])
        cur += 2
        if s_idx < n_solvers - 1:
            height_ratios.append(0.30)
            cur += 1

    fig = plt.figure(figsize=(3.73 * n_fams, 4.1 * n_solvers))
    fig.patch.set_facecolor("white")
    gs = GridSpec(
        nrows=len(height_ratios),
        ncols=n_fams,
        figure=fig,
        height_ratios=height_ratios,
        wspace=0.10,
        hspace=0.08,
        left=0.088,
        right=0.985,
        top=0.90,
        bottom=0.095,
    )

    max_gap = max(45.0, float(data["gap_pct"].max()) * 1.24) if data["gap_pct"].notna().any() else 45.0

    for s_idx, solver in enumerate(solvers):
        r_t, r_g = solver_rows[s_idx]
        ax_t_ref = None
        ax_g_ref = None
        for j, fam in enumerate(families):
            ax_t = fig.add_subplot(gs[r_t, j], sharey=ax_t_ref)
            ax_g = fig.add_subplot(gs[r_g, j], sharex=ax_t, sharey=ax_g_ref)
            if j == 0:
                ax_t_ref, ax_g_ref = ax_t, ax_g

            ax_t.set_facecolor("white")
            ax_g.set_facecolor("white")
            fsub = data[(data["solver"] == solver) & (data["family"] == fam)]

            # Franja suave sobre la zona de TIMEOUT (para el k máximo)
            k_max = ks[-1]
            k_open = fsub[(fsub["k"] == k_max) & (~fsub["closed"])].sort_values("num_nodes")
            if not k_open.empty and not fsub.empty:
                n_q = float(k_open["num_nodes"].iloc[0])
                n_max = float(fsub["num_nodes"].max())
                n_min = float(fsub["num_nodes"].min())
                pad_r = max(2.0, (n_max - n_min) * 0.08)
                ax_t.axvspan(n_q - 4, n_max + pad_r, color="#fef2f2", zorder=0)
                ax_g.axvspan(n_q - 4, n_max + pad_r, color="#fef2f2", zorder=0)

            for k in ks:
                g = (
                    fsub[fsub["k"] == k]
                    .groupby("num_nodes", as_index=True)
                    .agg(t=("runtime", "median"), gap=("gap_pct", "max"), closed=("closed", "all"))
                    .sort_index()
                )
                if g.empty:
                    continue
                color = _k_color(k, ks)
                ax_t.plot(g.index, g["t"], color=color, linewidth=2.35, zorder=2)
                ax_g.plot(g.index, g["gap"], color=color, linewidth=2.35, zorder=2)

                ok = g[g["closed"]]
                to = g[~g["closed"]]
                if not ok.empty:
                    ax_t.scatter(ok.index, ok["t"], s=54, marker="o", facecolor=color, edgecolor="white", linewidth=0.8, zorder=4)
                    ax_g.scatter(ok.index, ok["gap"], s=42, marker="o", facecolor=color, edgecolor="white", linewidth=0.7, zorder=4)
                if not to.empty:
                    ax_t.scatter(to.index, to["t"], s=84, marker="X", facecolor=color, edgecolor="#991b1b", linewidth=1.2, zorder=5)
                    ax_g.scatter(to.index, to["gap"], s=72, marker="X", facecolor=color, edgecolor="#991b1b", linewidth=1.1, zorder=5)
                    lx, ly = float(to.index[-1]), float(to["gap"].iloc[-1])
                    lbl = f"{ly:.0f}%" if ly >= 10 else f"{ly:.1f}%".replace(".", ",")
                    y_off = 5 if (fam != "er_d6" or k == k_max) else -13
                    ax_g.annotate(
                        lbl, xy=(lx, ly), xytext=(-1, y_off), textcoords="offset points",
                        ha="right", va="bottom" if y_off > 0 else "top",
                        fontsize=8.8, fontweight="bold", color=color, zorder=6,
                    )

            if time_limit:
                ax_t.axhline(time_limit, color="#b91c1c", linestyle=":", linewidth=1.35, zorder=1)
                if j == 0:
                    ax_t.annotate(
                        f"límite {int(time_limit)} s",
                        xy=(0.02, time_limit), xycoords=("axes fraction", "data"),
                        xytext=(0, 3.5), textcoords="offset points",
                        fontsize=8.5, color="#991b1b", fontweight="bold",
                    )

            ax_t.set_yscale("log")
            if time_limit:
                ax_t.set_ylim(0.015, time_limit * 2.35)
                if abs(time_limit - 90.0) < 1e-6:
                    ax_t.set_yticks([0.1, 1, 10, 90])
                    ax_t.set_yticklabels(["0,1", "1", "10", "90"])
            ax_t.grid(True, axis="y", which="major", color="#e5e7eb", linewidth=0.8)
            ax_t.grid(False, axis="x")
            ax_t.tick_params(axis="x", labelbottom=False)

            ax_g.axhline(0.0, color="#cbd5e1", linewidth=0.85, zorder=1)
            ax_g.set_ylim(-0.08 * max_gap, max_gap)
            ax_g.set_yticks([0, 40])
            if fam in _FAMILY_XTICKS:
                ax_g.set_xticks(_FAMILY_XTICKS[fam])
            ax_g.grid(True, axis="y", which="major", color="#e5e7eb", linewidth=0.75)
            ax_g.grid(False, axis="x")

            if not fsub.empty:
                n_min, n_max = float(fsub["num_nodes"].min()), float(fsub["num_nodes"].max())
                pad = max(2.0, (n_max - n_min) * 0.08)
                ax_t.set_xlim(n_min - pad, n_max + pad)

            if j > 0:
                ax_t.tick_params(axis="y", labelleft=False)
                ax_g.tick_params(axis="y", labelleft=False)
            else:
                ax_t.set_ylabel(f"{solver}\nTiempo [s]", fontsize=10.5, fontweight="bold", color="#0f294a")
                ax_g.set_ylabel("Gap [%]", fontsize=9.5, fontweight="bold", color="#334155")
                ax_t.tick_params(axis="y", labelsize=9.2)
                ax_g.tick_params(axis="y", labelsize=9.0)
            if s_idx == 0:
                ax_t.set_title(_FAMILY_LABELS.get(fam, fam), fontsize=12.5, fontweight="bold", pad=10, color="#0f294a")
            if s_idx == n_solvers - 1:
                ax_g.set_xlabel("nodos (n)", fontsize=9.6, fontweight="bold")
                ax_g.tick_params(axis="x", labelsize=9.2)
            else:
                ax_g.tick_params(axis="x", labelbottom=False)

    tl_lbl = f"TIMEOUT ({int(time_limit)} s)" if time_limit else "TIMEOUT"
    legend_handles = [
        Line2D([0], [0], color=_k_color(k, ks), marker="o", markeredgecolor="white", markersize=8.5, linewidth=2.5, label=f"k = {k}")
        for k in ks
    ] + [
        Line2D([0], [0], color="none", marker="o", markerfacecolor="#475569", markeredgecolor="white", markersize=8.0, label="Óptimo"),
        Line2D([0], [0], color="none", marker="X", markerfacecolor="#ef4444", markeredgecolor="#991b1b", markeredgewidth=1.2, markersize=8.5, label=tl_lbl),
    ]
    fig.legend(
        handles=legend_handles, loc="upper center", ncol=len(legend_handles),
        bbox_to_anchor=(0.52, 0.985), frameon=False, fontsize=10.2, columnspacing=1.5, handletextpad=0.45,
    )

    tl_note = f" de {int(time_limit)} s" if time_limit else ""
    eps_vals = sorted(data["epsilon"].dropna().unique())
    eps_txt = ", ".join(f"{e:.2f}".replace(".", ",") for e in eps_vals)
    th_vals = sorted(data["threads"].dropna().astype(int).unique()) if "threads" in data.columns else []
    th_txt = f"; {', '.join(str(t) for t in th_vals)} hilos" if th_vals else ""
    fig.text(
        0.52, 0.014,
        f"Marcador ×: el solver alcanzó el límite de tiempo{tl_note} sin demostrar optimalidad (ε = {eps_txt}{th_txt}).",
        ha="center", fontsize=8.5, color=TEXT_SECONDARY,
    )

    fig.savefig(out_path, dpi=300, facecolor="white")
    plt.close(fig)
    return out_path


# ---------------------------------------------------------------------------
# 2b. Estancamiento del MIPGap en el tiempo (desde los logs de los solvers)
# ---------------------------------------------------------------------------
# Gurobi: "  7259   649 infeasible   12        18.00000   13.15197  26.9%  92.8   10s"
_GUROBI_ROW = re.compile(r"\s(\S+)\s+(\S+)\s+([\d.]+)%\s+\S+\s+(\d+)s\s*$")
# CPLEX: las filas del árbol terminan en "52.00%" y el tiempo aparece aparte en "Elapsed time = 12.34 sec."
_CPLEX_ROW = re.compile(r"\s([\d.]+)%\s*$")
_CPLEX_TIME = re.compile(r"Elapsed time\s*=\s*([\d.]+)\s*sec")


def parse_gap_trace(log_path: Path, solver: str) -> pd.DataFrame:
    """
    Evolución (tiempo [s], gap [%]) leída del log del solver.
    Resolución temporal: 1 s en Gurobi; en CPLEX cada gap toma el último "Elapsed time" impreso.
    """
    points = []
    elapsed = 0.0
    with open(log_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if solver == "GUROBI":
                m = _GUROBI_ROW.search(line)
                if m:
                    points.append((float(m.group(4)), float(m.group(3))))
            else:
                mt = _CPLEX_TIME.search(line)
                if mt:
                    elapsed = float(mt.group(1))
                    continue
                m = _CPLEX_ROW.search(line)
                if m:
                    points.append((elapsed, float(m.group(1))))
    return pd.DataFrame(points, columns=["time", "gap_pct"])


def plot_gap_vs_time(df: pd.DataFrame, out_path: Path, time_limit: Optional[float]) -> Optional[Path]:
    """Filas = solver, columnas = k; una curva por instancia que alcanzó el límite de tiempo."""
    runs = df[~df["closed"] & df["log_file"].notna()]
    traces = []
    for _, row in runs.iterrows():
        path = PROJECT_ROOT / row["log_file"]
        if path.exists():
            tr = parse_gap_trace(path, row["solver"])
            if len(tr):
                traces.append((row, tr))
    if not traces:
        print("[aviso] No hay logs con trayectoria de gap para corridas no cerradas: se omite gap vs tiempo.")
        return None

    solvers = ordered_solvers(r["solver"] for r, _ in traces)
    ks = sorted({r["k"] for r, _ in traces})
    fig, axes = plt.subplots(len(solvers), len(ks), figsize=(3.4 * len(ks) + 0.6, 3.0 * len(solvers)),
                             sharex=True, sharey=True, squeeze=False)
    for row, tr in traces:
        ax = axes[solvers.index(row["solver"])][ks.index(row["k"])]
        ax.step(tr["time"], tr["gap_pct"], where="post", linewidth=1.5, alpha=0.8,
                color=SOLVER_STYLE.get(row["solver"], {"color": CATEGORICAL[2]})["color"])
        ax.annotate(f"{row['instance']} (n={row['num_nodes']})", xy=(tr["time"].iloc[-1], tr["gap_pct"].iloc[-1]),
                    xytext=(-2, 4), textcoords="offset points", ha="right", fontsize=7, color=TEXT_SECONDARY)
    for i, solver in enumerate(solvers):
        axes[i][0].set_ylabel(f"{solver}\nMIPGap [%]")
    for j, k in enumerate(ks):
        axes[0][j].set_title(f"k={k}", fontsize=10)
        axes[-1][j].set_xlabel("tiempo [s]")
        if time_limit:
            for i in range(len(solvers)):
                axes[i][j].axvline(time_limit, color=TEXT_SECONDARY, linestyle=":", linewidth=1.2)
    fig.suptitle("Estancamiento del MIPGap en corridas que alcanzan el límite de tiempo", fontsize=11,
                 fontweight="bold", y=1.02)
    fig.text(0.5, -0.02, "Resolución temporal: 1 s en Gurobi; en CPLEX, la del último 'Elapsed time' del log.",
             ha="center", fontsize=8, color=TEXT_SECONDARY)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def analyze_scalability(csv_path: Path, time_limit: Optional[float]) -> Dict[str, Path]:
    df = _read_csv(csv_path)
    bp = breakpoint_table(df, by_family=False)
    bp_path = RESULTS_DIR / "scalability_breakpoints.csv"
    bp.to_csv(bp_path, index=False, encoding="utf-8")
    print(bp.to_string(index=False))

    bp_fam = breakpoint_table(df, by_family=True)
    bp_fam_path = RESULTS_DIR / "scalability_breakpoints_by_family.csv"
    bp_fam.to_csv(bp_fam_path, index=False, encoding="utf-8")

    bc_summary = branch_and_cut_summary(df)
    bc_summary_path = RESULTS_DIR / "branch_and_cut_summary.csv"
    bc_summary.to_csv(bc_summary_path, index=False, encoding="utf-8")

    outputs: Dict[str, Path] = {
        "quiebres": bp_path,
        "quiebres_fam": bp_fam_path,
        "bc_resumen": bc_summary_path,
        "figura": plot_scalability(df, FIG_DIR / "escalabilidad.png", time_limit),
        "bc_figura": plot_branch_and_cut_activity(df, FIG_DIR / "actividad_branch_and_cut.png"),
    }
    gap_fig = plot_gap_vs_time(df, FIG_DIR / "gap_vs_tiempo.png", time_limit)
    if gap_fig:
        outputs["gap_vs_tiempo"] = gap_fig
    return outputs


def analyze_scalability_controlled(csv_path: Path, time_limit: Optional[float]) -> Dict[str, Path]:
    """
    Análisis del barrido controlado (familias homogéneas, solo varía n). Escribe en archivos propios
    para no sobrescribir los resultados del barrido sobre las instancias del benchmark.
    """
    df = _read_csv(csv_path)
    bp = breakpoint_table(df, by_family=True)
    bp_path = RESULTS_DIR / "scalability_controlled_breakpoints.csv"
    bp.to_csv(bp_path, index=False, encoding="utf-8")
    print(bp.to_string(index=False))
    return {
        "quiebres": bp_path,
        "figura": plot_scalability_controlled(df, FIG_DIR / "escalabilidad_controlada.png", time_limit),
    }


# ---------------------------------------------------------------------------
# 3. Estudio de ablación de Ruptura de Simetrías (R6)
# ---------------------------------------------------------------------------
def ablation_r6_table(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compara lado a lado Con R6 (`use_symmetry_breaking=True`) vs Sin R6 (`False`)
    por (solver, instance, family, num_nodes, k, epsilon).
    Calcula factor de aceleración `speedup_r6 = t_sin_R6 / t_con_R6` y reducción de nodos B&B.
    """
    if "use_symmetry_breaking" not in df.columns:
        raise ValueError("El CSV no contiene la columna 'use_symmetry_breaking' requerida para analizar ablación R6.")

    data = df.copy()
    data["use_symmetry_breaking"] = data["use_symmetry_breaking"].astype(bool)
    keys = ["solver", "instance", "family", "num_nodes", "k", "epsilon"]
    val_cols = ["status", "closed", "objective", "mip_gap", "runtime", "node_count", "lazy_cuts_added"]
    if "callback_time" in data.columns:
        val_cols.append("callback_time")

    on_df = data[data["use_symmetry_breaking"]][keys + val_cols].rename(
        columns={c: f"{c}_r6_on" for c in val_cols}
    )
    off_df = data[~data["use_symmetry_breaking"]][keys + val_cols].rename(
        columns={c: f"{c}_r6_off" for c in val_cols}
    )

    merged = pd.merge(on_df, off_df, on=keys, how="outer")
    t_on = merged["runtime_r6_on"].clip(lower=MIN_RUNTIME)
    t_off = merged["runtime_r6_off"].clip(lower=MIN_RUNTIME)
    merged["speedup_r6"] = np.where(t_on.notna() & t_off.notna(), (t_off / t_on).round(3), np.nan)

    n_on = merged["node_count_r6_on"].astype(float)
    n_off = merged["node_count_r6_off"].astype(float)
    merged["node_reduction_pct"] = np.where(
        n_off.notna() & (n_off > 0) & n_on.notna(),
        (100.0 * (1.0 - n_on / n_off)).round(2),
        np.nan,
    )
    return merged.sort_values(["solver", "k", "num_nodes", "instance"]).reset_index(drop=True)


def plot_ablation_r6(df: pd.DataFrame, out_path: Path, time_limit: Optional[float]) -> Path:
    """
    Compara Con R6 vs Sin R6 por valor de k:
      (a) Tiempo de resolución [s] (escala log)
      (b) Nodos explorados en el árbol B&B (escala log)
    """
    data = df.copy()
    data["use_symmetry_breaking"] = data["use_symmetry_breaking"].astype(bool)
    ks = sorted(data["k"].unique())
    variants = [(True, "Con R6 (Simetría rota)", CATEGORICAL[0]), (False, "Sin R6 (Con simetría)", CATEGORICAL[1])]

    fig, (ax_t, ax_n) = plt.subplots(1, 2, figsize=(11.2, 4.3))
    width = 0.35

    for idx, (flag, label, color) in enumerate(variants):
        pos = np.arange(len(ks)) + (idx - 0.5) * width
        sub = data[data["use_symmetry_breaking"] == flag]

        t_series = []
        n_series = []
        for k in ks:
            t_arr = sub[sub["k"] == k]["runtime"].dropna().clip(lower=MIN_RUNTIME).to_numpy()
            n_arr = sub[sub["k"] == k]["node_count"].dropna().clip(lower=1).to_numpy()
            t_series.append(t_arr if t_arr.size else np.array([np.nan]))
            n_series.append(n_arr if n_arr.size else np.array([np.nan]))

        for ax, series in ((ax_t, t_series), (ax_n, n_series)):
            bp = ax.boxplot(
                series,
                positions=pos,
                widths=width * 0.85,
                patch_artist=True,
                medianprops={"color": "#0b0b0b", "linewidth": 1.5},
                flierprops={"marker": "o", "markersize": 3, "markerfacecolor": color, "markeredgecolor": color},
            )
            for patch in bp["boxes"]:
                patch.set(facecolor=color, edgecolor=color, alpha=0.78)
            ax.plot([], [], color=color, linewidth=6, alpha=0.78, label=label)

    if time_limit:
        ax_t.axhline(time_limit, color=TEXT_SECONDARY, linestyle=":", linewidth=1.2)
        ax_t.annotate("límite de tiempo", xy=(1.0, time_limit), xycoords=("axes fraction", "data"),
                      xytext=(-4, 4), textcoords="offset points", ha="right", fontsize=8, color=TEXT_SECONDARY)

    for ax in (ax_t, ax_n):
        ax.set_xticks(np.arange(len(ks)))
        ax.set_xticklabels([f"k={k}\n({math.factorial(int(k))} perm.)" if k <= 6 else f"k={k}" for k in ks])
        ax.set_yscale("log")

    ax_t.set_ylabel("tiempo de resolución [s]")
    ax_t.set_title("(a) Impacto de R6 en tiempo de cómputo")
    ax_t.legend(loc="upper left")

    ax_n.set_ylabel("nodos B&B explorados (escala log, mín=1)")
    ax_n.set_title("(b) Impacto de R6 en nodos explorados")

    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def analyze_ablation_r6(csv_path: Path, time_limit: Optional[float]) -> Dict[str, Path]:
    df = _read_csv(csv_path)
    table = ablation_r6_table(df)
    table_path = RESULTS_DIR / "ablation_r6_comparison.csv"
    table.to_csv(table_path, index=False, encoding="utf-8")
    print(table.to_string(index=False))
    fig_path = plot_ablation_r6(df, FIG_DIR / "ablacion_r6.png", time_limit)
    return {"ablacion_tabla": table_path, "ablacion_figura": fig_path}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Barridos paramétricos y ablación R6 de BCP_k.")
    sub = parser.add_subparsers(dest="experiment", required=True)
    for name, k_default, eps_default, tl_default, inst_default in [
        ("epsilon", [2, 3], [0.00, 0.05, 0.10, 0.15], 300.0, None),
        ("scalability", [2, 3, 4, 5], [0.05], 600.0, None),
        ("ablation_r6", [2, 3, 4], [0.05], 120.0, DEFAULT_ABLATION_INSTANCES),
    ]:
        p = sub.add_parser(name)
        p.add_argument("--solvers", nargs="+", default=["gurobi", "cplex"])
        p.add_argument("--instances", nargs="+", default=inst_default, help="Nombres de instancias")
        p.add_argument("--k-values", nargs="+", type=int, default=k_default)
        p.add_argument("--epsilons", nargs="+", type=float, default=eps_default)
        p.add_argument("--time-limit", type=float, default=tl_default)
        p.add_argument("--threads", type=int, default=None, help="Hilos máximos por solver")
        p.add_argument("--from-csv", type=Path, default=None, help="Solo analiza un CSV existente, sin resolver")
        if name == "scalability":
            p.add_argument("--controlled", action="store_true",
                           help="Escaleras homogéneas por familia generadas al vuelo (solo varía n)")
            p.add_argument("--families", nargs="+", default=["grid", "ba", "er"], choices=["grid", "ba", "er"],
                           help="Familias para --controlled (default: grid ba er)")
            p.add_argument("--seed", type=int, default=42, help="Semilla de los grafos sintéticos de --controlled")
            p.add_argument("--resume-csv", type=Path, default=None,
                           help="Retoma un CSV parcial de --controlled sin repetir corridas")
    args = parser.parse_args()
    controlled = args.experiment == "scalability" and args.controlled

    apply_style()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    if args.from_csv:
        csv_path = args.from_csv
    elif controlled:
        csv_path = _run_controlled_scalability(
            families=args.families,
            solvers=args.solvers,
            k_values=args.k_values,
            epsilons=args.epsilons,
            time_limit=args.time_limit,
            threads=args.threads if args.threads is not None else 8,
            seed=args.seed,
            resume_csv=args.resume_csv,
        )
    elif args.experiment == "ablation_r6":
        csv_path = _run_ablation_r6(
            args.instances, args.solvers, args.k_values, args.epsilons, args.time_limit, args.threads
        )
    else:
        csv_path = _run(
            args.experiment, args.instances, args.solvers, args.k_values, args.epsilons, args.time_limit, args.threads
        )

    if args.experiment == "epsilon":
        outputs = analyze_epsilon(csv_path)
    elif controlled:
        outputs = analyze_scalability_controlled(csv_path, args.time_limit)
    elif args.experiment == "scalability":
        outputs = analyze_scalability(csv_path, args.time_limit)
    else:
        outputs = analyze_ablation_r6(csv_path, args.time_limit)

    for key, path in outputs.items():
        print(f"  {key:15s} -> {path}")


if __name__ == "__main__":
    main()
