"""Synthetic VOCA, Village and Bible curriculum; no production data."""


def curriculum():
    entries = []
    for number in range(1, 17):
        for domain in ("voca", "village"):
            count = 12 if domain == "village" else 8
            for item in range(1, count + 1):
                entries.append(
                    {
                        "domain": domain,
                        "key": f"{number}:{item}",
                        "stage": f"Village {number}",
                        "stage_key": f"{domain}:{number}",
                        "number": item,
                    }
                )
    return entries
