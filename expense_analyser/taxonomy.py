"""The category taxonomy: the single source of truth for categories.

Every category has a group (the top-level line in reports and the
dashboard) and a kind (how reports count it). The backend, the CLI and
the dashboard (through GET /api/taxonomy) all read it from here.

Categories describe what the money was for, never who was paid or how
it was paid. The detailed categories are adapted from Plaid's Personal
Finance Category taxonomy (https://plaid.com/documents/pfc-taxonomy-all.csv),
merged to a size people will actually maintain.

Transactions store the category name as plain text, so nothing here is
in the database. Names from before this taxonomy (LEGACY_RENAMES,
TRANSIT_DETAIL) keep working: they take the group and kind of the
category they map to, so an older database reports the same totals
before and after `expense-analyser migrate-categories`. A category the
user created themselves counts as regular spending and is shown as its
own top-level line.
"""

from dataclasses import dataclass

TAXONOMY_VERSION = 1

# Kinds: how reports count a category.
SPENDING = "spending"  # in the month's regular spending total
SEPARATE = "separate"  # real spending, kept out of the total and shown apart
OUTFLOW = "outflow"  # money that left, but the purchases aren't itemized here
INCOME = "income"  # money coming in
TRANSFER = "transfer"  # money moved between the user's own accounts
KINDS = (SPENDING, SEPARATE, OUTFLOW, INCOME, TRANSFER)


@dataclass(frozen=True)
class Category:
    name: str
    group: str | None  # None only for Income and Account Transfer
    kind: str
    definition: str
    examples: str = ""


GROUPS = [
    "Groceries",
    "Dining",
    "Transportation",
    "Travel",
    "Shopping",
    "Housing",
    "Bills & Utilities",
    "Health & Wellness",
    "Personal Care",
    "Entertainment",
    "Education",
    "Gifts & Donations",
    "Family & Pets",
    "Fees & Finance",
    "Other",
]

INCOME_CATEGORY = "Income"
TRANSFER_CATEGORY = "Account Transfer"
INVESTIGATE_CATEGORY = "To Investigate"
MISCELLANEOUS_CATEGORY = "Miscellaneous"
TUITION_CATEGORY = "Tuition & Fees"

TAXONOMY: list[Category] = [
    Category("Groceries", "Groceries", SPENDING, "Food and household staples for home", "supermarkets, grocery delivery, farmers' markets"),
    Category("Restaurants", "Dining", SPENDING, "Meals out and food ordered in", "restaurants, fast food, bars, takeout and delivery apps"),
    Category("Coffee Shops", "Dining", SPENDING, "Coffee, tea and baked goods", "coffee shops, tea shops, bakeries, dessert shops"),
    Category("Public Transit", "Transportation", SPENDING, "Getting around by public transport", "subway, bus, commuter and regional rail, transit passes"),
    Category("Rideshare & Taxis", "Transportation", SPENDING, "Rides you pay for", "Uber, Lyft, taxis"),
    Category("Gas & EV Charging", "Transportation", SPENDING, "Fuel for a vehicle", "gas stations, EV charging"),
    Category("Parking & Tolls", "Transportation", SPENDING, "Parking and road charges", "parking garages and apps, tolls, congestion charges"),
    Category("Vehicle Maintenance", "Transportation", SPENDING, "Keeping a vehicle running", "repairs, servicing, car wash, registration"),
    Category("Flights", "Travel", SPENDING, "Air travel", "airfare, airline fees"),
    Category("Lodging", "Travel", SPENDING, "Places to stay away from home", "hotels, short-term rentals, hostels"),
    Category("Other Travel", "Travel", SPENDING, "Other costs of a trip", "rental cars, trains and ferries booked for travel, tours, visas, travel insurance"),
    Category("General Merchandise", "Shopping", SPENDING, "Mixed or everyday goods", "online marketplaces, department, discount and big-box stores"),
    Category("Clothing & Accessories", "Shopping", SPENDING, "Things to wear", "clothes, shoes, bags, accessories"),
    Category("Electronics", "Shopping", SPENDING, "Devices and one-time software purchases", "phones, computers, accessories, apps bought outright"),
    Category("Home Goods", "Shopping", SPENDING, "Things for the home", "furniture, kitchenware, décor, household supplies"),
    Category("Rent & Mortgage", "Housing", SPENDING, "Paying for your home", "rent, mortgage payments"),
    Category("Home Maintenance", "Housing", SPENDING, "Looking after your home", "repairs, hardware stores, cleaning and pest services"),
    Category("Utilities", "Bills & Utilities", SPENDING, "Household utility bills", "electricity, gas, water, trash"),
    Category("Internet & Phone", "Bills & Utilities", SPENDING, "Connectivity bills", "home internet, mobile phone plans"),
    Category("Subscriptions", "Bills & Utilities", SPENDING, "Recurring digital services and memberships", "streaming, software, news, apps, memberships"),
    Category("Insurance", "Bills & Utilities", SPENDING, "Insurance premiums", "health, renters or home, auto, life"),
    Category("Pharmacy", "Health & Wellness", SPENDING, "Medicines and health supplies", "prescriptions, drugstores, supplements"),
    Category("Medical & Dental", "Health & Wellness", SPENDING, "Care from health professionals", "doctors, dentist, eye care, labs, hospital"),
    Category("Fitness", "Health & Wellness", SPENDING, "Exercise and sport", "gyms, fitness classes, sports"),
    Category("Hair & Beauty", "Personal Care", SPENDING, "Grooming and beauty", "salons, barbers, spa, cosmetics"),
    Category("Laundry & Dry Cleaning", "Personal Care", SPENDING, "Cleaning clothes", "laundromat, dry cleaning, wash-and-fold"),
    Category("Entertainment", "Entertainment", SPENDING, "Going out and leisure", "events, movies, museums, games, hobbies, nightlife (streaming is Subscriptions)"),
    Category("Courses & Books", "Education", SPENDING, "Learning outside formal schooling", "online courses, certifications, textbooks, learning apps"),
    Category(TUITION_CATEGORY, "Education", SEPARATE, "School and university tuition and fees, kept out of the monthly total", "tuition, university fees"),
    Category("Gifts", "Gifts & Donations", SPENDING, "Presents for other people", "gifts, gift cards for others"),
    Category("Charity", "Gifts & Donations", SPENDING, "Donations", "charities, religious and political giving"),
    Category("Childcare", "Family & Pets", SPENDING, "Care for children", "daycare, babysitting, school activities"),
    Category("Pets", "Family & Pets", SPENDING, "Care for pets", "pet food, supplies, vet"),
    Category("Bank Fees", "Fees & Finance", SPENDING, "Charges from banks", "account, ATM, overdraft, foreign-transaction and interest charges"),
    Category("Loan Payments", "Fees & Finance", SPENDING, "Repaying loans", "car, student and personal loans"),
    Category(
        "Credit Card Payments",
        "Fees & Finance",
        OUTFLOW,
        "Paying off a credit card. The purchases themselves are on the card's statement, which isn't imported, "
        "so this is shown as a cash outflow, not as categorized spending",
        "credit card payments, card autopay",
    ),
    Category("Taxes", "Fees & Finance", SEPARATE, "Tax payments, kept out of the monthly total", "estimated, property and other tax payments"),
    Category(
        "Cash Withdrawal",
        "Other",
        OUTFLOW,
        "Cash taken out. What it was spent on isn't recorded, so this is shown as a cash outflow, not as categorized spending",
        "ATM withdrawals, cash back",
    ),
    Category("Professional Services", "Other", SPENDING, "Paid expert help", "legal, accounting, consulting"),
    Category(MISCELLANEOUS_CATEGORY, "Other", SPENDING, "A temporary holding place; move these to a real category when you can"),
    Category(
        INVESTIGATE_CATEGORY,
        "Other",
        SPENDING,
        "Not recognized yet. Counts as spending so totals aren't understated, and never saved as a merchant rule",
    ),
    Category(INCOME_CATEGORY, None, INCOME, "Money coming in", "salary, deposits, interest, tax refunds"),
    Category(TRANSFER_CATEGORY, None, TRANSFER, "Money moved between your own accounts, including your savings and investment accounts"),
]

BY_NAME: dict[str, Category] = {c.name: c for c in TAXONOMY}

# Names used before this taxonomy, and what they become. Until a
# database is migrated they're read as their new category's group and
# kind, so reports don't change.
LEGACY_RENAMES: dict[str, str] = {
    "Eat Out": "Restaurants",
    "Uber": "Rideshare & Taxis",
    "Medicines": "Pharmacy",
    "Laundry": "Laundry & Dry Cleaning",
    "Salon": "Hair & Beauty",
    "University Payments": TUITION_CATEGORY,
    "Monthly Maintenance Fee": "Bank Fees",
    "Loan": "Loan Payments",
    "Upskill": "Courses & Books",
    "Courses": "Courses & Books",
    "Shopping": "General Merchandise",
    "Online purchases": "General Merchandise",
    "Travel": "Other Travel",
    "Kitchen": "Home Goods",
}

# Older, more detailed transit categories. They stay as they are (shown
# under Transportation) unless the user chooses to merge them into
# Public Transit: merging loses the breakdown by mode.
TRANSIT_DETAIL: dict[str, str] = {name: "Public Transit" for name in ("Subway", "LIRR", "NJT", "Bus", "Amtrak")}

# Categories that keep running whether or not the user is travelling, so
# trip proposals leave them out.
REGULAR_GROUPS = {"Housing", "Bills & Utilities", "Fees & Finance", "Education"}


def _target(name: str | None) -> Category | None:
    if name is None:
        return None
    if name in BY_NAME:
        return BY_NAME[name]
    mapped = LEGACY_RENAMES.get(name) or TRANSIT_DETAIL.get(name)
    return BY_NAME.get(mapped) if mapped else None


def group_of(name: str | None) -> str | None:
    """The group a stored category belongs to, or None for a category the
    user created (shown as its own line), Income, transfers and
    uncategorized."""
    target = _target(name)
    return target.group if target else None


def kind_of(name: str | None) -> str:
    """How a stored category counts. Uncategorized and user-created
    categories count as regular spending."""
    target = _target(name)
    return target.kind if target else SPENDING


def canonical(name: str) -> str:
    """The taxonomy name for a legacy name; anything else unchanged.
    Transit detail stays as it is until the user merges it."""
    return LEGACY_RENAMES.get(name, name)


def is_legacy(name: str) -> bool:
    return name in LEGACY_RENAMES


def is_group_only(name: str) -> bool:
    """A group name that isn't also a category (Groceries and
    Entertainment are both), so it can't be assigned."""
    return name in GROUPS and name not in BY_NAME


def names_of_kind(*kinds: str) -> list[str]:
    """Every name, taxonomy and legacy, whose kind is one of kinds."""
    names = [c.name for c in TAXONOMY if c.kind in kinds]
    names += [old for old in [*LEGACY_RENAMES, *TRANSIT_DETAIL] if kind_of(old) in kinds]
    return names


def pickable_categories() -> list[str]:
    """Taxonomy categories a user can choose, in group order. Income is
    left out: it's assigned automatically."""
    return [c.name for c in TAXONOMY if c.name != INCOME_CATEGORY]


def as_dict() -> dict:
    """The taxonomy for the API, the CLI and the dashboard."""
    return {
        "version": TAXONOMY_VERSION,
        "kinds": {
            SPENDING: "Counted in the month's regular spending.",
            SEPARATE: "Real spending, kept out of the monthly total and shown on its own line.",
            OUTFLOW: "Money that left without itemized purchases (card payments, cash). Shown on its own line.",
            INCOME: "Money coming in. Not spending.",
            TRANSFER: "Money moved between your own accounts. Not spending.",
        },
        "groups": [
            {
                "name": group,
                "categories": [
                    {"name": c.name, "kind": c.kind, "definition": c.definition, "examples": c.examples}
                    for c in TAXONOMY
                    if c.group == group
                ],
            }
            for group in GROUPS
        ],
        "ungrouped": [
            {"name": c.name, "kind": c.kind, "definition": c.definition, "examples": c.examples}
            for c in TAXONOMY
            if c.group is None
        ],
        "legacy_renames": dict(LEGACY_RENAMES),
        "transit_detail": dict(TRANSIT_DETAIL),
        # Every name the dashboard may meet, so it can group and count
        # stored categories without its own copy of these rules.
        "group_of": {name: group_of(name) for name in [*BY_NAME, *LEGACY_RENAMES, *TRANSIT_DETAIL]},
        "kind_of": {name: kind_of(name) for name in [*BY_NAME, *LEGACY_RENAMES, *TRANSIT_DETAIL]},
    }
