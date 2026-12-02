"""Bidirectional CAD building and road selector embedded in the Streamlit section view."""

from pathlib import Path

from streamlit.components.v1 import declare_component


_component = declare_component("gts_cad_picker_v2", path=str(Path(__file__).with_name("cad_picker")))


def cad_picker(geometry, targets, selected, active_id, view_id, *, key, on_change=None,
               overview=None, bounds=None, roads=None, active_road_id=None):
    """Send visible XY linework to the local viewer and return its last click event."""
    linework = [] if overview else [
        {"layer": item.get("layer", ""), "points": item["points"], "closed": bool(item.get("closed"))}
        for item in geometry if item.get("points")
    ]
    return _component(geometry=linework, targets=targets, selected=selected, active_id=active_id,
                      roads=roads, active_road_id=active_road_id,
                      overview=overview, bounds=bounds, view_id=view_id, key=key, default=None,
                      on_change=on_change)
