"""Student registration fields stored in existing users columns only."""

import re


GRADE_OPTIONS = tuple(
    (f"{school}:{grade}", f"{school} {grade}학년")
    for school, maximum in (("초등", 6), ("중등", 3), ("고등", 3))
    for grade in range(1, maximum + 1)
) + (("기타:0", "미취학·기타"), ("졸업:0", "고등 졸업"))


def normalize_phone(phone, label="연락처"):
    if not isinstance(phone, str) or not re.fullmatch(
        r"[0-9+() -]{8,24}", phone.strip()
    ):
        raise ValueError(f"{label}를 숫자와 하이픈으로 입력해주세요.")
    phone = re.sub(r"[() -]", "", phone.strip())
    if not re.fullmatch(r"\+?[0-9]{8,15}", phone):
        raise ValueError(f"{label}는 8~15자리 전화번호로 입력해주세요.")
    return phone


def student_details(grade, phone, parent_phone=None):
    if grade not in dict(GRADE_OPTIONS):
        raise ValueError("학생의 학년을 선택해주세요.")
    phone = normalize_phone(phone, "학생 연락처")
    education_level, number = grade.split(":")
    details = {"education_level": education_level, "grade": int(number), "phone": phone}
    if parent_phone is not None:
        details["parent_phone"] = normalize_phone(parent_phone, "학부모 연락처")
    return details


def grade_label(user):
    if user.education_level == "졸업":
        return "고등 졸업"
    if user.education_level == "기타":
        return "미취학·기타"
    if user.education_level and user.grade:
        return f"{user.education_level} {user.grade}학년"
    return f"{user.grade}학년" if user.grade else "미등록"
