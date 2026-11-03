"""Suggest a category for a transaction from a merchant that has no rule yet.

Suggestions are only ever proposals: the categorization CLI shows them
for the user to accept or change. Nothing here writes to the database.

Three sources, tried in order:

1. **Your own history.** Rules for other merchants of the same brand
   ("STARBUCKS LIBRAR" -> Eat Out suggests Eat Out for "STARBUCKS COFFEE").
   Strongest signal, because it reflects how *you* categorize.
2. **A keyword table** of well-known merchants ("INSTACART" -> Groceries).
3. **The memo of a Zelle payment** ('for "Cabs"' -> Uber), since a
   person-to-person payment has no merchant to go on.

Only categories the user already has are ever suggested, so a
suggestion never quietly invents a new category.
"""

import re
from collections import Counter
from dataclasses import dataclass

HIGH = "high"
MEDIUM = "medium"


@dataclass(frozen=True)
class Suggestion:
    category: str
    confidence: str  # HIGH or MEDIUM
    reason: str


# Card processors that put their own name in front of the merchant's:
# Toast (TST*), Square (SQ *), Shopify (SP), Instacart (IC*), PayPal.
PROCESSOR_PREFIX = re.compile(r"^(TST|SQ|SP|IC|DD|PAYPAL)\s?\*?\s*")

# (pattern, category). First match wins, so specific patterns come
# before general ones (Uber Eats before Uber).
KEYWORD_RULES: list[tuple[str, str]] = [
    (r"UBER ?\*? ?EATS|DOORDASH|GRUBHUB|SEAMLESS", "Eat Out"),
    (r"STARBUCKS|DUNKIN|CHIPOTLE|SWEETGREEN|RESTAURANT|\bCAFE\b|COFFEE|PIZZ|BAKERY|BAKEHOUSE|\bTST\*", "Eat Out"),
    (r"\bUBER\b|\bUBR\*|\bLYFT\b", "Uber"),
    (r"INSTACART|\bALDI\b|TRADER JOE|WHOLEFDS|WHOLE FOODS|\bWEEE\b|H MART|COSTCO", "Groceries"),
    (r"AMAZON MKTPL|AMZN MKTP|\bEBAY\b|\bETSY\b|\bTEMU\b", "Online purchases"),
    (r"\bCVS\b|DUANE READE|WALGREENS|RITE AID|PHARMACY", "Medicines"),
    (
        r"CLAUDE\.AI|ANTHROPIC|OPENAI|CHATGPT|NETFLIX|SPOTIFY|HULU|APPLE\.COM/BILL|LINKEDIN|"
        r"\bWSJ\b|NYTIMES|PRAGMATICENGINEER|SUBSTACK|PATREON|\bRECURRING\b",
        "Subscriptions",
    ),
    (r"MTA\*LIRR|\bLIRR\b", "LIRR"),
    (r"MTA\*NYCT|\bOMNY\b|PATH TAPP", "Subway"),
    (r"\bNJT\b|NJ TRANSIT", "NJT"),
    (r"AMTRAK", "Amtrak"),
    (
        r"HOTEL|\bINN\b|HOSTEL|AIRBNB|RYOKAN|AIRPORT|KUUKOU|AIRLINES?|AIRWAYS|EXPEDIA|BOOKING\.COM|"
        r"VISA OR CONSULAR|\bTOURS?\b|FERRY|TURBOJET|TRAMWAY",
        "Travel",
    ),
    (r"MAINTENANCE FEE|OVERDRAFT|\bATM FEE\b|WIRE FEE", "Bank Fees"),
]

# Words people write in a Zelle memo. Checked before KEYWORD_RULES.
ZELLE_MEMO_RULES: list[tuple[str, str]] = [
    (r"\bCABS?\b|\bUBER\b|\bLYFT\b|\bRIDES?\b", "Uber"),
    (r"GROCER|\bWEEE?\b|\bALDI\b|TRADER|INSTACART|COSTCO|WHOLE ?FOODS", "Groceries"),
    (
        r"DINNER|LUNCH|BREAKFAST|BRUNCH|\bFOOD\b|TACO|PIZZA|CHIPOTLE|CHILLI|\bCAKE\b|"
        r"\bTEA\b|COFFEE|BOBA|DRINKS",
        "Eat Out",
    ),
    (r"AMAZON", "Online purchases"),
    (r"\bCVS\b|PHARMAC|MEDICINE", "Medicines"),
    (r"BIRTHDAY|\bGIFTS?\b", "Gifts"),
]

ZELLE_MEMO = re.compile(r'\bfor "(?P<memo>[^"]+)"', re.IGNORECASE)


# Words that start many unrelated merchant names ("THE UPS STORE",
# "THE PARISIAN MACAO", "NEW YORK ..."), so they can't identify a brand.
NOT_A_BRAND = {"THE", "NEW", "LOS", "SAN", "SANTA", "LAS", "SAINT", "NORTH", "SOUTH", "EAST", "WEST", "CITY"}


def brand_of(merchant_key: str) -> str | None:
    """The brand word of a merchant key, for matching across a brand's
    many locations and order numbers:
    "AMAZON.COM*7Z0Z7 440" -> "AMAZON", "IC* INSTACART*ALDI" -> "INSTACART",
    "STARBUCKS LIBRAR" -> "STARBUCKS"."""
    stripped = PROCESSOR_PREFIX.sub("", merchant_key.upper())
    if not stripped:
        return None
    first = re.split(r"[*.\s/#]", stripped, maxsplit=1)[0]
    brand = re.sub(r"[^A-Z]", "", first)
    # 1-2 letter "brands" are too generic to vote on.
    if len(brand) < 3 or brand in NOT_A_BRAND:
        return None
    return brand


def zelle_memo(description: str) -> str | None:
    match = ZELLE_MEMO.search(description)
    return match.group("memo") if match else None


def suggest(
    description: str,
    merchant_key: str | None,
    rules: dict[str, str],
    known_categories: set[str],
) -> Suggestion | None:
    """Best guess for a transaction with no exact merchant rule, or None.

    merchant_key is normalize_description(description); None means a
    payment with no merchant (Zelle), which only the memo can explain.
    rules is every saved merchant rule (key -> category).
    """
    if merchant_key is None:
        memo = zelle_memo(description)
        if memo is None:
            return None
        match = _match_table(memo, ZELLE_MEMO_RULES + KEYWORD_RULES, known_categories)
        if match is None:
            return None
        return Suggestion(match, MEDIUM, f'Zelle memo "{memo}"')

    from_history = _suggest_from_history(merchant_key, rules, known_categories)
    if from_history is not None:
        return from_history

    match = _match_table(description, KEYWORD_RULES, known_categories)
    if match is not None:
        return Suggestion(match, MEDIUM, "known merchant name")
    return None


def _suggest_from_history(
    merchant_key: str, rules: dict[str, str], known_categories: set[str]
) -> Suggestion | None:
    brand = brand_of(merchant_key)
    if brand is None:
        return None

    votes = Counter(
        category
        for key, category in rules.items()
        if brand_of(key) == brand and category in known_categories
    )
    if not votes:
        return None

    category, count = votes.most_common(1)[0]
    total = sum(votes.values())
    if count == total:
        confidence = HIGH
        reason = f"your other {brand} purchases are {category}"
    elif count / total >= 0.6:
        confidence = MEDIUM
        reason = f"{count} of your {total} {brand} rules are {category}"
    else:
        return None  # too mixed to guess; let the keyword table try
    return Suggestion(category, confidence, reason)


def _match_table(text: str, table: list[tuple[str, str]], known_categories: set[str]) -> str | None:
    upper = text.upper()
    for pattern, category in table:
        if category in known_categories and re.search(pattern, upper):
            return category
    return None
