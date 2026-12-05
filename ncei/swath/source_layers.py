"""Archive and license filters shared by swath QC and r4 ship products."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

SOURCE_COLUMNS = ["source_archives", "source_licenses", "has_mgds", "has_cc_by_nc_sa"]


@dataclass(frozen=True)
class SourceView:
    suffix: str
    without_mgds: bool = False
    without_nc_sa: bool = False
    open_swath: bool = False

    def path(self, full: Path) -> Path:
        return full.with_stem(f"{full.stem}{self.suffix}")

    def permits(self, units: pd.DataFrame) -> pd.Series:
        keep = pd.Series(True, index=units.index)
        terms = license_terms(units.license)
        if self.without_mgds:
            keep &= units.archive.ne("mgds")
        if self.without_nc_sa:
            keep &= ~terms.str.contains("cc-by-nc-sa", regex=False)
        if self.open_swath:
            keep &= terms.str.fullmatch(r"(?:public-domain|cc0|cc-by(?:-sa)?)(?:-?\d+(?:\.\d+)?)?")
        return keep


def license_terms(licenses: pd.Series) -> pd.Series:
    return licenses.str.strip().str.lower().str.replace(r"[\s_]+", "-", regex=True)


SOURCE_VIEWS = (
    SourceView(""),
    SourceView("_without_mgds", without_mgds=True),
    SourceView("_without_cc_by_nc_sa", without_nc_sa=True),
    SourceView("_without_mgds_or_cc_by_nc_sa", without_mgds=True, without_nc_sa=True),
    SourceView("_open_swath", open_swath=True),
    SourceView("_open_swath_without_mgds", without_mgds=True, open_swath=True),
)
