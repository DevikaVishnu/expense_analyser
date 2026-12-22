# Command reference

`expense-analyser --help` and `expense-analyser COMMAND --help` list every option. This file covers what `--help` doesn't: output fields, exit codes and errors.

## Output

Every command prints one JSON object. Every object has `ok`, `command`, and either `data_dir` or `error`:

```json
{"ok": false, "command": "report", "error": {"code": "no_database", "message": "No database at ... yet. Run import first."}}
```

Amounts are integer cents in USD (`-4510` is -$45.10). Money out is negative.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success. |
| 1 | Error, described in `error`. Nothing was changed, except as `error.message` says. |
| 2 | `import` only: some statements were read and stored; those in `failed` weren't. |

## Commands and their main fields

| Command | Fields |
|---|---|
| `init` | `statements_dir`, `statement_folders`, `database`, `database_exists` |
| `status` | `initialized`, `database_exists`, `supported_formats`, `statement_folders` (`folder`, `pdf_count`, `parser`); with a database: `transactions`, `first_date`, `last_date`, `needs_review`, `taxonomy_version`, and `legacy_categories` (`category`, `transactions`, `becomes`) when older names are in use |
| `import` | `status` (`complete` or `partial`), `added`, `statements_read`, `failed` (`path`, `error`), `skipped` (`path`, `reason`), `warnings` (`path`, `message`, plus `detail` with `--details`), `categorized`, `needs_review` |
| `review` | `merchants_waiting`, `transactions_waiting`, `with_suggestion`, `without_suggestion`, `suggested_categories`, `categories`; with `--details`: `merchants` (`id`, `merchant`, `transactions`, `total_cents`, `suggestion`) and `review_token` |
| `confirm` | `confirmed_merchants`, `confirmed_transactions`, `decisions`, `needs_review` |
| `report` | `months` (`month`, `spending_cents`, `groups` (`group`, `total_cents`, `categories` (`category`, `total_cents`)), `kept_separate` (`label`, `total_cents`), `outflows` (`category`, `total_cents`)), `needs_review`; with `--csv`: `csv_files` |
| `categories` | `groups` (`name`, `categories` (`name`, `kind`, `definition`, `examples`)), `ungrouped`, `kinds`, `legacy_renames`, `transit_detail`. Needs no data directory. |
| `migrate-categories` | Preview (default): `preview`, `renames` (`old`, `new`, `transactions`, `merchant_rules`), `kept_transit`, `kept_custom`, `transit_note`. With `--apply`: `applied`, `backup` (path, or null when nothing changed), `verified`. Options: `--merge-transit`, `--map OLD=NEW` (repeatable). |
| `dashboard` | `url`; then keeps running |

`confirm` checks every decision before writing any: if one is invalid, none are saved.

## Errors

| `error.code` | What to do |
|---|---|
| `no_data_dir` | Pass `--data-dir DIR`. |
| `data_dir_not_found`, `not_initialized` | Check the path with the user; run `init` if it's new. |
| `no_database` | Nothing imported yet: run `import`. Only `import` creates the database. |
| `database_error` | The file isn't a valid database, or is locked (for example by another program). Tell the user; nothing was imported past the point described. |
| `bad_aliases_file` | `expense_reports/folder_aliases.toml` isn't valid TOML. Show the user the message. |
| `usage` | Wrong options; check `--help`. |
| `unknown_merchant` | The review list changed. Run `review --details` again. |
| `unknown_category` | Not an existing category. Ask the user; `--allow-new-category` only if they want a new one. |
| `not_a_category` | A group name like `Dining`. Use one of its categories (`categories` lists them). |
| `kind_change` | A `--map` would move a category between spending, kept separate and outflows, which would change totals. Pick a target of the same kind. |
| `verification_failed` | Migration totals didn't match, so everything was rolled back and the database is unchanged. Tell the user. |
| `review_token_required`, `review_changed` | Accepting all suggestions needs the token from the list the user approved. Show the current list and ask again. |
| `port_in_use` | Pass `dashboard --port` with another number. |
| `internal_error` | Unexpected failure; statement text is hidden from the message. Tell the user. |
