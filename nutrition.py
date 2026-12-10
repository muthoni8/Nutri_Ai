"""BMR and daily target calculations (Mifflin-St Jeor).

static/js/main.js has the same formula for the live preview on the profile
form. Keep the two in step.
"""

ACTIVITY_FACTORS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}


def bmr(sex, weight_kg, height_cm, age):
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + 5 if sex == "male" else base - 161


def daily_targets(profile):
    b = bmr(profile["sex"], profile["weight_kg"], profile["height_cm"], profile["age"])
    kcal = b * ACTIVITY_FACTORS.get(profile["activity_level"], 1.2)
    # Default split: 50% carbs, 20% protein, 30% fat.
    return {
        "bmr": round(b),
        "calories": round(kcal),
        "carbs_g": round(kcal * 0.50 / 4),
        "protein_g": round(kcal * 0.20 / 4),
        "fat_g": round(kcal * 0.30 / 9),
        "daily_budget_kes": round(profile["weekly_budget_kes"] / 7),
    }
