"""Build editable rows for both identified and unread receipt lines."""

from agent import tools


def editable_row(line: dict) -> dict:
    """Start an editable food line, including an unread line the user identifies."""
    name = line.get("name") or line.get("raw") or "Unnamed item"
    return {"line": line["line"], "item": name, "matched_name": tools.clean_name(name),
            "usda_id": line.get("usda_id"), "usda_match": line.get("usda_match"),
            "place": line.get("place"), "review": line.get("review"), "opened": False, "package_date": None,
            "use_by": line.get("use_by"), "days_left": line.get("days_left"),
            "note": line.get("note", ""), "qty": round(line.get("qty", 1), 2),
            "remind": line.get("use_by") is not None, "tips": line.get("tips", "")}
