# Learnings

Running notes on non-obvious design decisions and Python/tooling concepts encountered while building this project.

## Money as integer cents, never float

Floats use IEEE 754 binary floating point, which can't exactly represent most base-10 decimal fractions (`0.1 + 0.2 != 0.3`). Errors are tiny individually but compound across many summed transactions, and can break exact-equality checks (e.g. reconciling parsed transactions against a statement's running balance).

Fix: never let an amount touch `float` at any point in the pipeline. Convert straight from the raw string to `decimal.Decimal` (constructed from the string, not from a float — `Decimal("19.99")`, not `Decimal(19.99)`), multiply by 100, then `int()`. This is why APIs like Stripe's represent money as plain integers.

## `ABC` / `abstractmethod`

`ABC` (from the `abc` module) enforces an interface contract at runtime, not just by convention. `StatementParser` has no real parsing logic of its own — there's no generic algorithm that reads every bank's PDF layout — so it's deliberately incomplete. Without `ABC`, that incompleteness would only surface later: someone could instantiate `StatementParser` directly, or write a subclass that forgets to implement `parse`, and the bug wouldn't show up until something actually called `.parse()`. With `ABC` + `@abstractmethod`, Python raises `TypeError` at the moment you try to instantiate an incomplete subclass, catching the mistake immediately instead of downstream.

## `__init__.py`

Makes a directory a proper Python package so dotted imports (`expense_analyser.parsers.base`) resolve reliably. Python does support "implicit namespace packages" (folders without `__init__.py` sometimes still import), but they're inconsistent across tooling. We hit exactly this class of bug once already: pytest couldn't resolve `expense_analyser` until the project root was explicitly added via `pyproject.toml`'s `pythonpath` setting. Keeping every package explicit avoids repeating that.

## The parser registry pattern

`PARSER_REGISTRY` (in `parsers/registry.py`) maps an `account_id` string to the `StatementParser` subclass that knows how to read that account's PDF layout. Without it, the ingestion pipeline would need a growing `if/elif` chain — one branch per bank — meaning every new account requires editing shared ingestion code. With the registry, adding a new bank means: write one new `StatementParser` subclass, add one line to the dict. The ingestion pipeline itself never changes.

## Idempotent inserts via `INSERT OR IGNORE` + `UNIQUE`

Re-running ingestion on overlapping statements is expected (new PDFs added to an already-ingested folder, etc.). Rather than querying "does this transaction already exist" before every insert (racy, extra round-trip), a `UNIQUE` constraint on a `dedup_hash` column lets `INSERT OR IGNORE` handle it in one statement — SQLite silently skips rows that would violate the constraint.

## Generators, `yield`, and FastAPI's `lifespan`

A normal function runs top to bottom and returns once. A function containing `yield` is a **generator** instead: calling it doesn't run the body — it runs *up to* the next `yield`, hands a value back, and then pauses in place. Resuming it later picks up execution right after that `yield`, with all local state intact:

```python
def demo():
    print("before")
    yield "some value"
    print("after")
```

Driving `demo()` to completion prints `before`, yields `"some value"`, then (on resume) prints `after`. Nothing after `yield` runs until something explicitly resumes it.

Wrapping a generator with `@contextmanager` (or `@asynccontextmanager` for `async def`) turns "code before `yield`" into a `with` block's setup, and "code after `yield`" into its guaranteed teardown — the same idea as `open()`, just written by hand.

FastAPI's `lifespan` uses exactly this pattern, but scoped to the whole app's runtime instead of one `with` block:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.repo = TransactionRepository(DB_PATH)   # setup: runs once, at boot
    yield                                               # server serves requests while paused here
    app.state.repo.connection.close()                  # teardown: runs once, at shutdown
```

It's called **once**, not once-per-phase: uvicorn invokes it at startup, execution runs until `yield` and pauses there for the app's entire lifetime, then resumes and finishes on shutdown. This replaced a version of `get_repo` that opened a brand-new, never-closed SQLite connection on every single request — a real connection leak, since nothing called `.close()` on the old per-request repo.

Gotcha hit while building this: `@asynccontextmanager` requires the wrapped function to actually contain `yield` — a typo'd keyword (`yeild` instead of `yield`) means Python parses the function as an ordinary one-shot coroutine, not a generator. Calling `lifespan(app)` then returns a plain coroutine object instead of something pausable, and Starlette's `anext(self.gen)` fails with `TypeError: 'coroutine' object is not an async iterator` — a confusing error whose real cause is a misspelled keyword, not an async/await mistake.

## CI via GitHub Actions

Before this, `pytest` only ran when someone remembered to type it locally — nothing re-checked a change on push. `.github/workflows/tests.yml` fixes that: a YAML file GitHub itself watches for and runs automatically.

```yaml
name: Tests

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.11", "3.12", "3.13"]

    steps:
      - uses: actions/checkout@v4

      - name: Set up Python ${{ matrix.python-version }}
        uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
          cache: "pip"

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Run tests
        run: pytest
```

The vocabulary: `on` is the trigger (which events cause a run); a **job** (`test`) is a unit of work that gets its own fresh VM (`runs-on`); `strategy.matrix` reruns the same job once per listed value — here, once per Python version, to catch version-specific breakage instead of only testing whatever's installed locally; a **step** is either `uses:` (run a prebuilt, shareable action — `actions/checkout` clones the repo onto the VM, since it starts empty) or `run:` (execute a raw shell command, same as typing it into a terminal on that VM).

Three ways to check a workflow is actually correct, in increasing order of confidence:
1. Read it against the schema above — `on`/`jobs.<id>.runs-on`/`jobs.<id>.steps` present and sensible. Catches obvious structural mistakes; YAML is indentation-sensitive, so this pass is worth doing carefully.
2. Simulate the `run:` steps locally (exactly what CI will do: `pip install -r requirements.txt`, then `pytest`) — catches "do the tests actually pass" and "are dependencies listed correctly," which is most of what breaks. Doesn't catch YAML syntax errors or typos in action names/versions.
3. Push it and watch the Actions tab. The only real ground truth — GitHub validates the YAML itself (a malformed file shows "Invalid workflow file" instead of running), and a valid one gives a genuine pass/fail from an actual run, not a simulation.
## Merchant-key collisions come from boilerplate prefixes

A merchant rule is keyed on the first two words of a description. That works until the first words describe *how* the money moved instead of *who* got it. On Northwind Federal, both transfers to Contoso Bank and tuition payments start with `EFT AUTOMATED CLEARING`, so they shared the key `EFT AUTOMATED`. When that rule was last set to University Payments, the next transfer was silently filed as tuition. Contoso Bank has the same problem in a worse form: `PURCHASE 1205 ...` would key on the purchase date, so every card purchase made on the same day would share one rule.

Fix: strip known prefixes (`NOISE_PREFIXES`) before taking the key. A side benefit is that the same merchant now gets the same key at both banks (`UBER *TRIP`), so rules learned on one account carry over to the other.

Some transactions have no meaningful merchant at all. A Zelle payment's category depends on its memo, not on who received it, so `normalize_description` returns `None` and no rule is ever saved for it. The same goes for a deliberate "I don't know yet" answer: choosing `To Investigate` never saves a rule, or one odd transaction would send every future one from that merchant there too.

## A transfer is not spending, on either side

Money moved from Northwind Federal to Contoso Bank shows up twice: as money going out of one account and money coming into the other. While only Northwind Federal was ingested, counting the outgoing transfer as spending was the best available approximation. Once the Contoso Bank purchases are ingested too, the real spending is those purchases. Counting the transfer as well would count the same money twice.

So both sides are labeled `Account Transfer` and left out of every spending total. A simple sanity check: across all accounts, `Account Transfer` amounts should sum to zero (for example, $1,000 out of Northwind Federal and $1,000 into Contoso Bank). If they don't, one side of a transfer is missing or mislabeled. That check is how the transfer mislabeled as tuition was found.

The switch has to happen for every month at once. Excluding the transfers before the Contoso Bank purchases are ingested understates spending, and counting both overstates it.

## Reconcile a parsed statement against its own summary

Bank statements print a beginning and ending balance. If the parsed transactions don't sum to `ending - beginning`, a line was missed or misread. `ContosoBankStatementParser` checks this on every file, which turns "I hope the regex caught everything" into a verified fact for each statement.

What the check can't catch: a transaction that is parsed correctly but then dropped later. Contoso Bank statements have no running balance, so two genuinely separate purchases with the same date, description and amount get the same `dedup_hash`, and `INSERT OR IGNORE` keeps only the first. The parser's sum still adds up because it saw both. That's why `ingest` separately warns when one statement contains identical transactions. Each check covers a different stage of the pipeline.

## Whitelist continuation lines instead of "anything that isn't a transaction"

Some Contoso Bank transactions spill onto a second line: a reference number, `RECURRING`, or `INTERNATIONAL TRANSACTION FEE`. The tempting rule is "any line after a transaction that isn't itself a transaction belongs to it." But page footers, "continued on the next page" and ads also follow transaction lines, and gluing those on would quietly corrupt descriptions, and with them the merchant keys and dedup hashes. The parser only joins lines that match a known continuation shape (`CONTINUATION`). If a new shape appears, the worst outcome is a description that's missing a few words, rather than one with junk text glued on.

## Suggest, then let a human confirm in bulk

Asking about every new transaction one at a time doesn't scale: a single new bank account brought in 130 uncategorized transactions. Three changes brought that down to one keypress plus 35 questions:

1. **Group before asking.** Transactions with the same merchant key get one question, not one each.
2. **Suggest from the user's own history first.** A new Starbucks location is very likely categorized the same way as the user's other Starbucks rules. `brand_of` reduces a merchant key to its brand word (`IC* INSTACART*ALDI` → `INSTACART`) and the existing rules for that brand vote. If they all agree, the suggestion is high confidence; a clear majority is medium; a split vote gives no suggestion. A keyword table of well-known merchants is the fallback.
3. **Show every suggestion in one list.** The user scans it and accepts everything with Enter, or names the few to decide by hand. Reviewing a list is much faster than answering questions.

Suggestions only ever pick categories the user already has, so accepting one can't quietly create a new category.

## Keep the merchant key stable across orders

`AMAZON MKTPL*NM4EW9IV0` and `AMAZON MKTPL*BI8YD85X0` are the same merchant with different order numbers. Before order ids were stripped, every Amazon order was a "new merchant" with its own rule: 23 Amazon rules, and a question for every order. `normalize_description` now replaces ids inside a token with `*` (and store numbers like `#11` with `#`).

It *replaces* rather than removes them on purpose. The key is the first two tokens, so deleting a token would shift a different word into the key and change it. Because the token count stays the same, the same cleanup can be applied to keys that were already saved (`clean_merchant_key`), which re-keyed the existing rules without needing the original descriptions.

## Suggested vs confirmed: make review optional, not a gate

The first version of suggestions still blocked on the user: nothing was categorized until someone sat down and answered. Now import applies suggestions straight away with `category_status = "suggested"`. They count in every total immediately, so the dashboard is useful the moment statements are imported. Review becomes a quality check you can do whenever you like, rather than a step you must finish first.

Three rules keep this honest:

- **A suggestion never creates a merchant rule.** Only a confirmation does. Otherwise an unchecked guess would quietly turn into "your" rule and be applied forever.
- **Rules and income are confirmed, not suggested.** A rule is a decision the user already made, so asking again would be noise.
- **Old data is upgraded on open.** `_add_category_status_column` adds the column to databases created before it existed and marks everything already categorized as confirmed, since a person chose those.

## Grid columns need `minmax(0, 1fr)` to shrink

A CSS grid track sized `1fr` can't shrink below its content's minimum width. A long unbreakable line (a statement description with `white-space: nowrap`) made the first column wider than the screen and pushed the category picker and Confirm button out of view. `minmax(0, 1fr)` (plus `min-width: 0` on the grid item) lets the column shrink, so `text-overflow: ellipsis` gets a chance to work. This only showed up with real, long descriptions, and it was caught by driving the page in a real browser and looking at a screenshot rather than by the API tests.

## A trip is a tag, not a category

Holiday spending is still food, transport and shopping. Filing it all under one "Travel" category would answer "how much was the trip?" but lose "how much did I spend eating out?", and it would make August look like a month where you suddenly stopped buying groceries. So a trip is a second, independent label (`trip_id`): the category says *what* was bought, the trip says *why*. Reports split trip transactions out of regular spending (`spend_by_month_category_and_trip`) and show the trip as its own line, the same way University Payments is kept out of the headline number.

## Use the purchase date, not the posting date

Card charges post days after the purchase. On the real data, meals and airport purchases made on the last day of the trip (Aug 21) posted on Aug 24, after the trip's end date, while a regular subway fare posted on Aug 22. A plain date range on posting dates would have dropped the first and could easily include the second. Many banks print the purchase date in the description (`CHECKCARD 0821 ...`), so `purchase_date()` reads that, with one edge case: a December purchase posted in January belongs to the previous year.

The date range still isn't the whole answer, because regular life continues during a trip: subscriptions renew, a course gets paid for, money moves between accounts. So the app *proposes* membership with a reason per transaction, and the user ticks or unticks. It's the same suggest-then-confirm pattern as categorization.
