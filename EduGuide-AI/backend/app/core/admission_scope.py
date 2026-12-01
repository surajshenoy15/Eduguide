CATEGORY_SETS = {'KCET_OLD_GENERAL': ['1G', '1K', '1R', '2AG', '2AK', '2AR', '2BG', '2BK', '2BR', '3AG', '3AK', '3AR', '3BG', '3BK', '3BR', 'GM', 'GMK', 'GMR', 'SCG', 'SCK', 'SCR', 'STG', 'STK', 'STR'], 'KCET_OLD_HK': ['1H', '1KH', '1RH', '2AH', '2AKH', '2ARH', '2BH', '2BKH', '2BRH', '3AH', '3AKH', '3ARH', '3BH', '3BKH', '3BRH', 'GMH', 'GMKH', 'GMRH', 'SCH', 'SCKH', 'SCRH', 'STH', 'STKH', 'STRH'], 'KCET_2026_GENERAL': ['1G', '1K', '1R', '2AG', '2AK', '2AR', '2BG', '2BK', '2BR', '3AG', '3AK', '3AR', '3BG', '3BK', '3BR', 'GM', 'GMK', 'GMP', 'GMR', 'NRI', 'OPN', 'OTH', 'S1G', 'S1K', 'S1R', 'S2G', 'S2K', 'S2R', 'S3G', 'S3K', 'S3R', 'S4G', 'S4K', 'S4R', 'STG', 'STK', 'STR'], 'KCET_2026_HK': ['1H', '1KH', '1RH', '2AH', '2AKH', '2ARH', '2BH', '2BKH', '2BRH', '3AH', '3AKH', '3ARH', '3BH', '3BKH', '3BRH', 'GMH', 'GMKH', 'GMPH', 'GMRH', 'S1H', 'S1KH', 'S1RH', 'S2H', 'S2KH', 'S2RH', 'S3H', 'S3KH', 'S3RH', 'S4H', 'S4KH', 'S4RH', 'STH', 'STKH', 'STRH'], 'COMEDK': ['GM', 'KKR']}


def allowed_categories(exam, year, quota):
    if exam == "COMEDK":
        return CATEGORY_SETS["COMEDK"] if quota == "GENERAL" else []

    if exam != "KCET" or quota not in {"GENERAL", "HK"}:
        return []

    period = "2026" if year == 2026 else "OLD"
    return CATEGORY_SETS[f"KCET_{period}_{quota}"]


def validate_scope(exam, category, year, round_no, quota):

    if year not in range(2022, 2027):
        raise ValueError("Unsupported historical reference year")

    max_round = 4 if exam == "COMEDK" and year == 2026 else 3

    if round_no not in range(1, max_round + 1):
        raise ValueError("Unsupported counselling round")

    if category not in allowed_categories(exam, year, quota):
        raise ValueError(
            "Category is not supported for this examination, year and quota"
        )
