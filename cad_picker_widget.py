"""Bidirectional CAD section viewer for loads, groundwater and ground materials."""

from pathlib import Path

from streamlit.components.v1 import declare_component


_component = declare_component("gts_cad_picker_v5", path=str(Path(__file__).with_name("cad_picker")))


def cad_picker(geometry, targets, selected, active_id, view_id, *, key, on_change=None,
               overview=None, bounds=None, roads=None, active_road_id=None, water=None, soil=None):
    """Send visible XY linework to the local viewer and return its last click event."""
    linework = [] if overview else [
        {"layer": item.get("layer", ""), "points": item["points"], "closed": bool(item.get("closed")),
         "road_legs": item.get("road_legs", [])}
        for item in geometry
    ]
    return _component(geometry=linework, targets=targets, selected=selected, active_id=active_id,
                      roads=roads, active_road_id=active_road_id, road_line_picker=True, water=water, soil=soil,
                      overview=overview, bounds=bounds, view_id=view_id, key=key, default=None,
                      on_change=on_change)
