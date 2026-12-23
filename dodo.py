"""
Doit build file for CDS-Bond Basis pipeline.

Run with: doit
"""

import os
import platform
import sys
from pathlib import Path

import chartbook
from doit.tools import run_once

sys.path.insert(1, "./src/")

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
OUTPUT_DIR = BASE_DIR / "_output"
OS_TYPE = "nix" if platform.system() != "Windows" else "windows"



## Helpers for handling Jupyter Notebook tasks
os.environ["PYDEVD_DISABLE_FILE_VALIDATION"] = "1"


# fmt: off
def jupyter_execute_notebook(notebook_path):
    return f"jupyter nbconvert --execute --to notebook --ClearMetadataPreprocessor.enabled=True --inplace {notebook_path}"
def jupyter_to_html(notebook_path, output_dir=OUTPUT_DIR):
    return f"jupyter nbconvert --to html --output-dir={output_dir} {notebook_path}"
# fmt: on


def mv(from_path, to_path):
    from_path = Path(from_path)
    to_path = Path(to_path)
    to_path.mkdir(parents=True, exist_ok=True)
    if OS_TYPE == "nix":
        command = f"mv {from_path} {to_path}"
    else:
        command = f"move {from_path} {to_path}"
    return command


def task_config():
    """Create necessary directories."""
    def create_dirs():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return {
        "actions": [create_dirs],
        "targets": [DATA_DIR, OUTPUT_DIR],
        # doit cannot fingerprint a folder, so without this the task would run every time.
        "uptodate": [run_once],
        "verbosity": 2,
    }


def task_pull_wrds():
    """Pull bonds, CDS spreads, RED codes and Treasury quotes from WRDS, over one login (one Duo request)."""
    targets = [
        DATA_DIR / "wrds_bondret_filtered.parquet",
        DATA_DIR / "wrds_bondret_project.parquet",
        DATA_DIR / "markit_cds.parquet",
        DATA_DIR / "markit_red_crsp_link.parquet",
        DATA_DIR / "markit_cds_subsetted_to_crsp.parquet",
        DATA_DIR / "RED_and_ISIN_mapping.parquet",
        DATA_DIR / "crsp_treasury_quotes.parquet",
    ]
    return {
        "actions": ["python src/pull_wrds.py"],
        "verbosity": 2,
        "task_dep": ["config"],
        "file_dep": [
            "src/pull_wrds.py",
            "src/pull_wrds_bond_ret.py",
            "src/pull_wrds_markit.py",
            "src/pull_markit_mapping.py",
            "src/pull_crsp_treasury.py",
        ],
        "targets": targets,
        "uptodate": [all(t.exists() for t in targets)],
    }


def task_pull_treasury_auctions():
    """Pull the list of Treasury auctions from TreasuryDirect."""
    return {
        "actions": ["python src/pull_treasury_auctions.py"],
        "verbosity": 2,
        "task_dep": ["config"],
        "file_dep": ["src/pull_treasury_auctions.py"],
        "targets": [DATA_DIR / "treasury_auctions.parquet"],
    }


def task_pull_fed_yield_curve():
    """Pull the nominal yield curve of the Federal Reserve."""
    return {
        "actions": ["python src/pull_fed_yield_curve.py"],
        "verbosity": 2,
        "task_dep": ["config"],
        "file_dep": ["src/pull_fed_yield_curve.py"],
        "targets": [DATA_DIR / "fed_yield_curve_all.parquet"],
    }


def task_calc_treasury_panel():
    """Number the Treasury issues from newest to oldest, for the filters of the curve."""
    return {
        "actions": ["python src/calc_treasury_panel.py"],
        "verbosity": 2,
        "file_dep": [
            "src/calc_treasury_panel.py",
            DATA_DIR / "crsp_treasury_quotes.parquet",
            DATA_DIR / "treasury_auctions.parquet",
        ],
        "targets": [DATA_DIR / "treasury_panel.parquet"],
    }


def task_process_pipeline():
    """Run the CDS-bond basis pipeline (merges + Z-spread + basis)."""
    return {
        "actions": ["python src/process_pipeline.py"],
        "verbosity": 2,
        "task_dep": ["pull_wrds"],
        "file_dep": [
            "src/process_pipeline.py",
            "src/merge_cds_bond.py",
            "src/merge_z_spread_bond.py",
            "src/process_z_spread.py",
            "src/gsw2006_yield_curve.py",
            "src/process_final_product.py",
            DATA_DIR / "wrds_bondret_project.parquet",
            DATA_DIR / "RED_and_ISIN_mapping.parquet",
            DATA_DIR / "markit_cds.parquet",
            DATA_DIR / "markit_red_crsp_link.parquet",
            DATA_DIR / "treasury_panel.parquet",
            DATA_DIR / "fed_yield_curve_all.parquet",
        ],
        "targets": [
            DATA_DIR / "Final_data.parquet",
            DATA_DIR / "final_data_with_z_spread.parquet",
            DATA_DIR / "cds_basis_aggregated.parquet",
            DATA_DIR / "cds_basis_non_aggregated.parquet",
            DATA_DIR / "cds_basis_summary_stats.csv",
        ],
    }


def task_calc():
    """Create FTSFR datasets from the CDS-bond basis outputs."""
    return {
        "actions": ["python src/create_ftsfr_datasets.py"],
        "verbosity": 2,
        "task_dep": ["process_pipeline"],
        "file_dep": [
            "src/create_ftsfr_datasets.py",
            "src/merge_cds_bond.py",
            DATA_DIR / "cds_basis_aggregated.parquet",
            DATA_DIR / "cds_basis_non_aggregated.parquet",
        ],
        "targets": [
            DATA_DIR / "ftsfr_cds_bond_basis_aggregated.parquet",
            DATA_DIR / "ftsfr_cds_bond_basis_non_aggregated.parquet",
        ],
    }


notebook_tasks = {
    "summary_cds_bond_basis_ipynb": {
        "path": "./src/summary_cds_bond_basis_ipynb.py",
        "file_dep": [
            DATA_DIR / "cds_basis_aggregated.parquet",
            DATA_DIR / "cds_basis_summary_stats.csv",
        ],
        "targets": [],
    },
}
notebook_files = []
for notebook in notebook_tasks.keys():
    pyfile_path = Path(notebook_tasks[notebook]["path"])
    notebook_files.append(pyfile_path)


def task_run_notebooks():
    """Execute summary notebooks."""
    for notebook in notebook_tasks.keys():
        pyfile_path = Path(notebook_tasks[notebook]["path"])
        notebook_path = pyfile_path.with_suffix(".ipynb")
        yield {
            "name": notebook,
            "actions": [
                f"jupytext --to notebook --output {notebook_path} {pyfile_path}",
                jupyter_execute_notebook(notebook_path),
                jupyter_to_html(notebook_path),
                mv(notebook_path, OUTPUT_DIR),
            ],
            "file_dep": [
                pyfile_path,
                *notebook_tasks[notebook]["file_dep"],
            ],
            "targets": [
                OUTPUT_DIR / f"{notebook}.html",
                *notebook_tasks[notebook]["targets"],
            ],
            "clean": True,
            "task_dep": ["process_pipeline"],
        }


def task_generate_charts():
    """Generate interactive HTML charts."""
    return {
        "actions": ["python src/generate_chart.py"],
        "file_dep": [
            "src/generate_chart.py",
            DATA_DIR / "ftsfr_cds_bond_basis_aggregated.parquet",
        ],
        "targets": [
            OUTPUT_DIR / "cds_bond_basis_replication.html",
        ],
        "verbosity": 2,
        "task_dep": ["calc"],
    }


def task_generate_pipeline_site():
    """Generate pipeline documentation site."""
    return {
        "actions": ["chartbook docs build -f"],
        "verbosity": 2,
        "task_dep": ["run_notebooks", "generate_charts"],
        "file_dep": [
            BASE_DIR / "chartbook.toml",
            *notebook_files,
            OUTPUT_DIR / "cds_bond_basis_replication.html",
        ],
        "targets": [
            BASE_DIR / "docs" / "index.html",
        ],
    }
