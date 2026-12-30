"""What the Village list and lesson pages show for one student. Reads only."""

from app.models.village_course_attempt import VillageCourseAttempt
from app.models.village_progress import VillageProgress
from app.services.lessons import lesson_info, short_date
from app.services.village_content import get_village, get_village_catalog


def score_text(score):
    """92.0 as '92' but 92.5 as it is."""
    return f"{score:g}" if score is not None else ""


def course_results(user_id, number=None):
    """Latest finished exam per lesson; 'certified' is true once any was passed."""
    query = VillageCourseAttempt.query.filter_by(user_id=user_id, completed=True)
    if number is not None:
        query = query.filter_by(village_number=number)
    results = {}
    for item in query.order_by(VillageCourseAttempt.id):
        certified = item.passed or results.get(item.village_number, {}).get("certified", False)
        results[item.village_number] = {
            "id": item.id, "score": score_text(item.score), "passed": item.passed,
            "date": short_date(item.completed_at), "certified": certified,
        }
    return results


def positions(user_id):
    """The last talk opened in each Village, most recent first."""
    return {
        item.village_number: item.lesson_number
        for item in VillageProgress.query.filter_by(user_id=user_id)
        .order_by(VillageProgress.last_studied_at.desc(), VillageProgress.id.desc())
    }


def course_cards(user_id):
    """(grade, cards) for every Village, and the place to continue from."""
    results, seen = course_results(user_id), positions(user_id)
    last = next((number for number in seen if lesson_info(number)), None)
    grades = {}
    for item in get_village_catalog():
        number = item["number"]
        info = lesson_info(number)
        if not info:
            continue
        result = results.get(number)
        if result:
            state = "pass" if result["certified"] else "retry"
        else:
            state = "now" if number in seen else "none"
        lessons = get_village(number)["lessons"] if item["available"] else []
        grades.setdefault(info["grade"], []).append({
            "info": info, "state": state, "last": number == last, "result": result,
            "available": bool(lessons),
            "line": lessons[0]["dialogue_lines"][0]["text"] if lessons else "",
        })
    number = last or 1
    lessons = get_village(number)["lessons"]
    talk = min(max(seen.get(number, 1), 1), len(lessons))
    place = {
        "info": lesson_info(number), "talk": talk, "total": len(lessons),
        "started": last is not None, "ask": lessons[talk - 1]["dialogue_lines"][0]["text"],
    }
    return sorted(grades.items()), place
