"""Summarize within- and cross-branch evidence for approved cell quality rules."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd

from .policy_rules import Rule

PAIR_LABELS = ("mb_vs_mrar", "mb_vs_sb", "mrar_vs_sb")


DUP_RATIO_BINS = [0.0, 0.01, 0.1, 0.5, 1.0]


N_UNIQUE_TRIPLES_BINS = [1, 10, 100, 1000, 10000, float("inf")]


def right_open_bins(values: pd.Series, bins: Sequence[float]) -> pd.DataFrame:
    arr = pd.to_numeric(values, errors="coerce").to_numpy(dtype=np.float64)
    edges = np.asarray(bins, dtype=np.float64)
    idx = np.searchsorted(edges, arr, side="right") - 1
    idx = np.where(np.isnan(arr), -1, idx)
    idx = np.clip(idx, 0, len(edges) - 2)
    lo = np.where(np.isnan(arr), np.nan, edges[idx])
    hi = np.where(np.isnan(arr), np.nan, edges[idx + 1])
    return pd.DataFrame({"lo": lo, "hi": hi}, index=values.index)


class SliceTables:
    def __init__(self, lat_depth: pd.DataFrame, source_pair: pd.DataFrame):
        self.lat_depth = lat_depth.copy()
        self.source_pair = source_pair.copy()
        self._normalize()

    def _normalize(self) -> None:
        if not self.lat_depth.empty:
            for col in ["lat_band_10deg", "depth_bin_lo", "depth_bin_hi"]:
                if col in self.lat_depth.columns:
                    self.lat_depth[col] = pd.to_numeric(self.lat_depth[col], errors="coerce").astype("Int64")
        if not self.source_pair.empty:
            for col in ["dup_bin_lo", "dup_bin_hi", "n_unique_lo", "n_unique_hi"]:
                if col in self.source_pair.columns:
                    self.source_pair[col] = pd.to_numeric(self.source_pair[col], errors="coerce")

    @staticmethod
    def load(calibration_dir: Path) -> SliceTables:
        return SliceTables(
            pd.read_parquet(calibration_dir / "quality_calibration_by_lat_depth.parquet"),
            pd.read_parquet(calibration_dir / "quality_calibration_by_source_pair.parquet"),
        )

    def lookup_lat_depth(self, cells: pd.DataFrame, slice_key: str, slice_field: str) -> pd.Series:
        if self.lat_depth.empty:
            return pd.Series(np.nan, index=cells.index, dtype="float64")
        key_cols = ["branch", "lat_band_10deg", "depth_bin_lo", "depth_bin_hi"]
        missing = [col for col in key_cols if col not in self.lat_depth.columns]
        if missing:
            raise ValueError(f"by_lat_depth calibration missing join keys: {missing}")
        col = self._lat_depth_column(slice_key, slice_field)
        if col is None or col not in self.lat_depth.columns:
            return pd.Series(np.nan, index=cells.index, dtype="float64")
        lookup = self.lat_depth[key_cols + [col]].copy().rename(columns={col: "__slice_value"})
        merged = cells.reset_index(names="__idx")[ ["__idx"] + key_cols ].merge(lookup, on=key_cols, how="left")
        return merged.set_index("__idx")["__slice_value"].reindex(cells.index)

    def _lat_depth_column(self, slice_key: str, slice_field: str) -> str | None:
        if slice_key == "within_or_cross" and slice_field == "abs_residual_p95":
            return "__within_or_cross_abs_residual_p95"
        if slice_key == "within_branch" and slice_field in {"abs_residual_p95", "within_branch_abs_residual_p95"}:
            return "within_branch_residual_p95"
        if slice_key == "cross_branch" and slice_field in {"abs_residual_p95", "cross_branch_abs_residual_p95", "cross_branch_abs_residual_max_p95"}:
            for col in ("cross_branch_abs_residual_p95", "cross_branch_residual_max_p95"):
                if col in self.lat_depth.columns:
                    return col
        if slice_key == "cross_branch" and slice_field == "abs_residual_p99":
            for col in ("cross_branch_abs_residual_p99", "cross_branch_residual_max_p99", "cross_branch_residual_p99"):
                if col in self.lat_depth.columns:
                    return col
        return None

    def prepare_lat_depth_for_within_or_cross(self) -> None:
        if self.lat_depth.empty or "__within_or_cross_abs_residual_p95" in self.lat_depth.columns:
            return
        candidates = []
        if "within_branch_residual_p95" in self.lat_depth.columns:
            candidates.append(pd.to_numeric(self.lat_depth["within_branch_residual_p95"], errors="coerce"))
        for col in ("cross_branch_abs_residual_p95", "cross_branch_residual_max_p95"):
            if col in self.lat_depth.columns:
                candidates.append(pd.to_numeric(self.lat_depth[col], errors="coerce"))
                break
        if not candidates:
            self.lat_depth["__within_or_cross_abs_residual_p95"] = np.nan
        else:
            self.lat_depth["__within_or_cross_abs_residual_p95"] = pd.concat(candidates, axis=1).min(axis=1, skipna=True)

    def lookup_source_pair(self, cells: pd.DataFrame, slice_key: str, slice_field: str) -> pd.Series:
        if slice_key not in PAIR_LABELS:
            return pd.Series(np.nan, index=cells.index, dtype="float64")
        if self.source_pair.empty:
            return pd.Series(np.nan, index=cells.index, dtype="float64")
        col = self._source_pair_column(slice_field)
        if col is None or col not in self.source_pair.columns:
            return pd.Series(np.nan, index=cells.index, dtype="float64")

        work = cells[["duplicate_ratio_cell", "n_unique_triples_total", "in_cross_pair"]].copy()
        dup_bins = right_open_bins(pd.to_numeric(work["duplicate_ratio_cell"], errors="coerce").clip(0.0, 1.0), DUP_RATIO_BINS)
        uniq_bins = right_open_bins(pd.to_numeric(work["n_unique_triples_total"], errors="coerce").clip(lower=1), N_UNIQUE_TRIPLES_BINS)
        work["dup_bin_lo"] = dup_bins["lo"]
        work["dup_bin_hi"] = dup_bins["hi"]
        work["n_unique_lo"] = uniq_bins["lo"]
        work["n_unique_hi"] = uniq_bins["hi"]
        work["pair_label"] = slice_key
        work["__has_pair"] = work["in_cross_pair"].fillna("").astype(str).str.split("|").apply(lambda vals: slice_key in vals)

        key_cols = ["pair_label", "dup_bin_lo", "dup_bin_hi", "n_unique_lo", "n_unique_hi"]
        missing = [key for key in key_cols if key not in self.source_pair.columns]
        if missing:
            raise ValueError(f"by_source_pair calibration missing join keys: {missing}")
        lookup = self.source_pair[key_cols + [col]].copy().rename(columns={col: "__slice_value"})
        merged = work.reset_index(names="__idx").merge(lookup, on=key_cols, how="left")
        out = merged.set_index("__idx")["__slice_value"].reindex(cells.index)
        out = out.where(work["__has_pair"], np.nan)
        return out

    @staticmethod
    def _source_pair_column(slice_field: str) -> str | None:
        if slice_field in {"abs_residual_p95", "cross_branch_abs_residual_p95", "cross_branch_abs_residual_max_p95"}:
            return "abs_residual_p95"
        if slice_field in {"abs_residual_p99", "cross_branch_abs_residual_p99"}:
            return "abs_residual_p99"
        if slice_field == "rmse":
            return "rmse"
        return None


class EvalContext:
    def __init__(self, cells: pd.DataFrame, tables: SliceTables, rule: Rule):
        self.cells = cells
        self.tables = tables
        self.rule = rule
        self.cache: dict[tuple[str, str, str], pd.Series] = {}
        self.tables.prepare_lat_depth_for_within_or_cross()

    def lookup_slice(self, slice_key: str, slice_field: str) -> pd.Series:
        cache_key = (self.rule.slice_lookup_table, slice_key, slice_field)
        if cache_key in self.cache:
            return self.cache[cache_key]
        if self.rule.slice_lookup_table == "none":
            out = pd.Series(np.nan, index=self.cells.index, dtype="float64")
        elif self.rule.slice_lookup_table == "by_lat_depth":
            out = self.tables.lookup_lat_depth(self.cells, slice_key, slice_field)
        elif self.rule.slice_lookup_table == "by_source_pair":
            out = self.tables.lookup_source_pair(self.cells, slice_key, slice_field)
        else:
            raise ValueError(f"unsupported slice_lookup_table {self.rule.slice_lookup_table!r}")
        self.cache[cache_key] = out
        return out
