"""内部问题码映射到固定类别；不输出原 code、位置或问题正文。"""

from .types import ProblemCode

_GROUPS: dict[ProblemCode, frozenset[str]] = {
    "parse": frozenset({"invalid_json", "truncated"}),
    "schema": frozenset(
        {
            "invalid_choice",
            "unknown_field",
            "invalid_value",
            "missing_field",
            "extra_field",
            "invalid_type",
            "invalid_enum",
            "assemble_failed",
            "duplicate_id",
            "duplicate_name",
            "reserved_role",
            "missing_reason",
        }
    ),
    "reference": frozenset(
        {
            "paragraph_out_of_range",
            "unknown_name",
            "unassigned_mention",
            "unknown_location",
            "unknown_character",
            "unknown_outfit",
            "unknown_speaker",
            "speaker_not_on_screen",
            "source_ref_not_in_episode",
            "source_ref_out_of_range",
            "unknown_line",
            "invalid_speaker",
            "unknown_plot_point",
            "not_kept_plot_point",
            "invalid_merge",
            "id_scene_mismatch",
        }
    ),
    "continuity": frozenset(
        {
            "plot_points_out_of_order",
            "duplicate_order",
            "scene_mismatch",
            "line_from_other_scene",
            "lines_not_contiguous",
            "shots_out_of_order",
            "line_not_covered",
            "line_covered_twice",
            "missing_decision",
            "duplicate_decision",
            "unassigned_plot_point",
            "duplicate_assignment",
            "out_of_order",
            "uncovered_plot_point",
        }
    ),
    "duration": frozenset(
        {
            "duration_exceeds_max",
            "speech_exceeds_duration",
            "episode_too_long",
            "line_too_long",
        }
    ),
    "placeholder": frozenset({"placeholder"}),
    "empty": frozenset({"empty", "unspeakable_line"}),
}


def problem_code(code: str) -> ProblemCode:
    return next(
        (category for category, codes in _GROUPS.items() if code == category or code in codes),
        "other_known",
    )
