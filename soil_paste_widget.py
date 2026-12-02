"""Receive a reviewed clipboard table from the local Streamlit component."""

from pathlib import Path

from streamlit.components.v1 import declare_component


_paste = declare_component("gts_soil_table_paste", path=str(Path(__file__).with_name("soil_paste")))


def soil_table_paste(drawing_id, *, key, grid_draft=None):
    """Return a submitted table for this drawing, preserving quoted plain-text TSV."""
    return _paste(drawing_id=drawing_id, grid_draft=grid_draft, key=key, default=None)
