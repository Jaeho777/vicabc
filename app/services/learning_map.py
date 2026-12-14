"""Presentation model for a fixed curriculum, not a calendar or attendance chart.

One tile is one curriculum stage. Repeated attempts never add tiles or inflate
progress; only keys in the student's saved scope belong to the denominator.
This module is pure Python so the counting rules can be tested without a DB.
"""

AREAS = (
    ("voca", "VOCA", "단어"),
    ("village", "Village", "회화"),
    ("story", "Bible", "성경 스토리"),
)


def build_learning_map(entries, studied, completions, positions):
    result = []
    for domain, label, description in AREAS:
        groups, seen = {}, set()
        for entry in entries:
            identity = (domain, str(entry["key"]))
            if entry["domain"] != domain or identity in seen:
                continue
            seen.add(identity)
            # Old saved scopes have no stage_key: preserve their saved titles/order.
            group_key = entry.get("stage_key") or entry["stage"]
            if group_key not in groups:
                groups[group_key] = {
                    "key": group_key,
                    "number": entry.get("curriculum_number") or len(groups) + 1,
                    "title": entry["stage"],
                    "semester": entry.get("semester"),
                    "grade": entry.get("grade"),
                    "items": [],
                }
            groups[group_key]["items"].append(entry)

        current = positions.get(domain)
        current_key = str(current["key"]) if current else None
        current_position = None
        stages = list(groups.values())
        for stage in stages:
            keys = {(domain, str(entry["key"])) for entry in stage["items"]}
            stage["total"] = len(keys)
            stage["attempted"] = len(keys & studied)
            stage["done"] = len(keys & completions) if domain != "village" else None
            stage["percent"] = round(100 * stage["attempted"] / stage["total"])
            stage["current"] = (domain, current_key) in keys
            stage["lessons"] = (
                [
                    {
                        "number": e["number"],
                        "studied": (domain, str(e["key"])) in studied,
                    }
                    for e in stage["items"]
                ]
                if domain == "village"
                else []
            )
            # Darkest green means "all items attempted", not an exam pass.
            stage["tone"] = (
                3
                if stage["attempted"] == stage["total"]
                else (
                    2
                    if stage["attempted"] * 2 >= stage["total"]
                    else 1 if stage["attempted"] else 0
                )
            )
            for entry in stage["items"]:
                entry_key = (domain, str(entry["key"]))
                if entry_key[1] == current_key:
                    current_position = {
                        "stage_number": stage["number"],
                        "title": stage["title"],
                        "item_number": entry["number"],
                        "recorded_at": current["recorded_at"],
                    }
            # Don't duplicate every vocabulary object in the rendered template.
            del stage["items"]
        attempted = sum(s["attempted"] for s in stages)
        total = sum(s["total"] for s in stages)
        result.append(
            {
                "domain": domain,
                "label": label,
                "description": description,
                "stages": stages,
                "total": total,
                "attempted": attempted,
                "percent": round(100 * attempted / total, 1) if total else None,
                "touched_stages": sum(s["attempted"] > 0 for s in stages),
                "covered_stages": sum(s["attempted"] == s["total"] for s in stages),
                "position": current_position,
                "outside_scope": bool(current and not current_position),
            }
        )
    total = sum(area["total"] for area in result)
    attempted = sum(area["attempted"] for area in result)
    return {
        "areas": result,
        "total": total,
        "attempted": attempted,
        "percent": round(100 * attempted / total, 1) if total else None,
    }
