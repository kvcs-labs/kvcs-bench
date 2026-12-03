# SPDX-License-Identifier: Apache-2.0
"""Baseline registry."""

from __future__ import annotations

from kvcs_bench.baselines.base import Baseline
from kvcs_bench.baselines.kvcs import KvcsBaseline
from kvcs_bench.baselines.naive import NaiveLatestBaseline, VisibleLatestBaseline
from kvcs_bench.baselines.oracle import OracleBaseline

BASELINES: dict[str, type[Baseline]] = {
    "kvcs": KvcsBaseline,
    "naive-latest": NaiveLatestBaseline,
    "visible-latest": VisibleLatestBaseline,
    "oracle": OracleBaseline,
}


def build_baseline(name: str) -> Baseline:
    """Instantiate a baseline by registry name.

    Args:
        name: Registered baseline name.

    Returns:
        A fresh baseline instance.

    Raises:
        ValueError: If the name is unknown.
    """
    try:
        return BASELINES[name]()
    except KeyError as exc:
        raise ValueError(f"unknown baseline {name!r}; choose from {sorted(BASELINES)}") from exc
