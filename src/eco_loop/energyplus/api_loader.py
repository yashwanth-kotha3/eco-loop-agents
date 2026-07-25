"""Bootstraps access to the pyenergyplus package shipped inside an EnergyPlus install.

pyenergyplus is not pip-installable - it lives alongside the `energyplus`
binary in the install directory and must be reached by adding that directory
to sys.path before importing it.
"""

from __future__ import annotations

import sys
from pathlib import Path


def load_energyplus_api(install_dir: Path) -> EnergyPlusAPI:  # type: ignore[name-defined]  # noqa: F821
    """Import and instantiate EnergyPlusAPI from the given EnergyPlus install dir."""
    install_dir_str = str(install_dir)
    if install_dir_str not in sys.path:
        sys.path.insert(0, install_dir_str)

    try:
        from pyenergyplus.api import EnergyPlusAPI
    except ImportError as exc:
        raise ImportError(
            f"Could not import pyenergyplus from {install_dir!s}. "
            "Check ECO_LOOP_ENERGYPLUS__INSTALL_DIR points at a valid EnergyPlus install."
        ) from exc

    return EnergyPlusAPI()
