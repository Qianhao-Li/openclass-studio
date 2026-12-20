"""Normalize the generated interface contract before its immutable checkpoint."""
import math
import re

from .models import InteractiveVisualSpec


def normalize_planned_spec(spec: InteractiveVisualSpec) -> InteractiveVisualSpec:
    controls, timeline_controls = [], set()
    for control in spec.controls:
        name = control.id.casefold().replace("_", "")
        axis = spec.timeline
        duplicate_seek = (axis and name in {"time", "seek", "timeline", "progress"} and control.kind == "range"
                          and control.minimum == 0 and math.isclose(control.maximum, axis.duration)
                          and (not control.unit or control.unit == axis.unit))
        duplicate_playback = ((name in {"playing", "playpause", "playback"} and control.kind == "toggle") or
                              (name in {"playbackrate", "playbackspeed"} and control.kind in {"range", "select"}))
        if axis and (duplicate_seek or duplicate_playback):
            timeline_controls.add(control.id)
            continue
        # Wire keys identify returned observations. Prose stays in the goals.
        controls.append(control if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", control.observable)
                        else control.model_copy(update={"observable": control.id}))
    goals = [goal.model_copy(update={"control_ids": list(dict.fromkeys(
        "timeline" if key in timeline_controls else key for key in goal.control_ids))}) for goal in spec.goals]
    return InteractiveVisualSpec.model_validate({**spec.model_dump(), "controls": controls, "goals": goals})
