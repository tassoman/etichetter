# Contributing to Etichetter

Thanks for taking the time to contribute. This document covers everything a
developer needs: how to propose a change, how to run the test suite, how CI
works, and how the repository is protected.

For installation, configuration, and day-to-day usage, see [README.md](README.md).

## Guidelines

1. Fork the repository and create a focused feature or fix branch.
2. Keep Python changes clear and type-safe where practical.
3. Preserve Telegram authorization checks and printer error handling.
4. Test with a Telegram bot and, when available, a Brother QL printer.
5. Avoid committing `.env`, bot tokens, printer credentials, or generated preview files.
6. Open a pull request with a clear description, test instructions, and relevant configuration changes.

Reporting printer-specific bugs should include the printer model, label size,
backend, relevant log output, and sanitized environment settings without secrets.

## Project Structure

```text
app/                 Telegram handlers, configuration, image processing, and printer logic
app/i18n.py          Translation helpers and locale-aware number/date formatting
audio/               Optional voice/alert audio files
locales/             Translation catalogs (it.po sources; it.mo compiled at startup)
shell/               Direct Brother QL and ImageMagick utilities
bot.py               Telegram application entry point
print.py             Reusable Python image preparation helper
env-example.txt      Example environment configuration
etichetter-bot.service
                     Example systemd service definition
requirements.txt     Python dependencies
requirements-dev.txt Development/test dependencies (pytest)
tests/               Unit tests for the application logic
.github/workflows/   GitHub Actions CI (runs the tests on push and pull request)
```

## Running the Tests

The project ships with a [pytest](https://pytest.org) unit-test suite that covers
the application logic (image processing, printer error handling, network
formatting, status tracking, print statistics, and configuration parsing). It
never contacts Telegram, the network, or a real printer, and it does not read
your `.env` file.

Install the test tools once:

```bash
bin/python -m pip install -r requirements-dev.txt
```

Then run the suite:

```bash
bin/python -m pytest
```

You will get a summary such as `292 passed`, followed by a coverage table showing
which lines of `app/` and `bot.py` the tests executed. A failing test means a
behaviour changed in a way a test did not expect — check the assertion message for
what was expected versus what actually happened.

Useful variations:

```bash
bin/python -m pytest -q --no-cov            # faster: skip the coverage report
bin/python -m pytest tests/test_printer.py  # only one file
bin/python -m pytest -k "ipv6"              # only tests whose name matches "ipv6"
bin/python -m pytest -x                     # stop at the first failure
```

The tests that exercise the image pipeline need the native ImageMagick library.
If it is missing they skip themselves, so the suite still runs on any machine.
CI installs ImageMagick and sets `ETICHETTER_REQUIRE_MAGICK=1`, which turns those
skips into failures: in CI a missing library means a broken pipeline, not a
laptop without ImageMagick.

### Test layout

| File | Covers |
| --- | --- |
| `tests/test_image_processor.py` | Otsu thresholding, gamma, resizing |
| `tests/test_printer.py` | Printer error classification, raster conversion |
| `tests/test_netinfo.py` | IP collection and formatting |
| `tests/test_status_*.py` | Online/offline state, heartbeat, IP change detection |
| `tests/test_stats.py` | Print statistics: scoring, queries, roll lifecycle, message builders |
| `tests/test_stats_commands.py` | Admin command gating and print recording |
| `tests/test_i18n.py` | Language selection, Italian rendering, locale numbers/dates, catalog integrity, translation safety |
| `tests/test_config.py` | Environment parsing and defaults |
| `tests/test_version.py` | CI Python-version resolver |

`tests/conftest.py` sets fake credentials before any application module is
imported, so the suite never depends on your real `.env`. It also provides the
`stats_db` and `stats_tz` fixtures, which point the statistics database at a
throwaway file and pin the timezone. An autouse fixture pins the language to
English, so a test that switches to Italian cannot leak into the next one.

## Translations

English is the source language. Every user-facing string is written in English
inside `_()` or `ngettext()` in the code, and that English text is the `msgid`
of the catalog. There is no English `.po` file: when a translation is missing,
`gettext` returns the English text.

### For translators

You only ever edit `.po` files. The binary `.mo` files are compiled
automatically when the bot starts, so they are not in git.

```bash
# after a developer adds or changes English strings
make i18n-update          # refresh locales/messages.pot and merge into every .po
# edit locales/it.po with Poedit, Weblate, or any editor
make i18n-check           # report untranslated or fuzzy entries
```

Rules that the test suite enforces:

1. **Keep every `%(name)s` placeholder exactly as it appears in the `msgid`.**
   You may reorder them, but you may not rename, add, or drop one. A mismatch
   makes the bot fall back to English for that message.
2. **Translate every entry and leave none fuzzy.** `make i18n-check` lists what
   is missing.
3. **Units stay metric.** `mm`, `cm` and `m` are SI symbols and are not
   translated. `pts` is a word and is translated (`p.ti` in Italian).
4. **Do not add Telegram markup.** Only the two messages that already use
   `parse_mode` may contain `*`, `_` or backticks, and only where the English
   text does.

### For developers

- Wrap user-facing text in `_("...")` or `ngettext("one", "many", n)`. Never
  pass a variable as the `msgid`: a translated string is data, not a template.
  `tests/test_i18n.py` scans the AST and fails if you do.
- Interpolate with `%`-mapping, never `str.format`:
  `_("Hello %(name)s", name=value)`. `%`-mapping cannot reach into Python
  objects, so a malicious catalog cannot exploit it.
- Format numbers with `format_decimal_local`, percentages with
  `format_percent_local`, and dates with `format_date_local` /
  `format_time_local` / `format_datetime_local`. Do not use f-string number
  formatting: it always uses a dot and ignores the user's language.
- When a message is sent with `parse_mode`, escape every interpolated value with
  `telegram.helpers.escape_markdown(value, version=1)`.
- Add the new English string to `locales/it.po` in the same change.
  `tests/test_i18n.py` fails if a source string is missing from the catalog.

### Adding a language

1. Add the language code to `SUPPORTED_LANGUAGES` in `app/i18n.py`.
2. Create the catalog: `bin/pybabel init -D messages -i locales/messages.pot -o locales/<code>.po -l <code>`.
3. Translate it, then run `make i18n-check`.
4. Add the code to the `BOT_LANGUAGE` documentation in `env-example.txt` and
   `README.md`.

## Continuous Integration

`.github/workflows/tests.yml` runs the suite on every push and every pull
request. It installs ImageMagick and both requirements files, then runs
`python -m pytest`.

**The Python versions are not pinned.** A short resolver job asks python.org for
the published release list and picks the newest release that is *not* an
alpha/beta/rc/dev build, so a new Python minor is tested from the day it ships
without editing the workflow. The matrix contains exactly two entries:

* the **floor** — `MINIMUM_MINOR` in `version.py` (currently `3.12`), the oldest
  interpreter the project supports;
* the **current stable** — resolved at run time.

Both run as separate matrix jobs, so a failure isolated to one minor is
unambiguous: the check name says which. The resolver is unit tested in
`tests/test_version.py`, including the awkward cases (`3.16.0a1` is *not*
stable, `3.14.10` *is*).

Raising the floor is a deliberate decision that drops support for an older
interpreter: edit `MINIMUM_MINOR` and the Requirements section of
[README.md](README.md).

## Repository Security

Three separate checks run on GitHub. They are independent on purpose: each one
catches a different class of mistake.

| Workflow | Answers | Runs on |
| --- | --- | --- |
| `tests.yml` | does the code still work? | every push, every PR |
| `secret-scan.yml` | did a credential get committed? | every push, every PR |
| `dependency-audit.yml` | does a dependency have a known CVE? | dependency changes, plus weekly |

### Secret scanning (gitleaks)

`secret-scan.yml` runs [gitleaks](https://github.com/gitleaks/gitleaks) over the
**full commit history**, not just the current files. That distinction matters: a
token committed and then deleted in the next commit is still readable by anyone
who clones the repository, so scanning only the working tree would give false
comfort.

Allowlists live in `.gitleaks.toml` and are deliberately narrow — only the
documented placeholders in `env-example.txt` and the fake token the unit tests
use. Everything else is a real finding.

If gitleaks fails, **rotate the credential first**. Editing the file or deleting
the commit does not undo the exposure.

### Dependency vulnerabilities (pip-audit + Dependabot)

Two complementary layers:

* **`dependency-audit.yml`** resolves `requirements.txt` and fails if the version
  that would actually be installed has a published advisory. Runs when the
  requirements files change and weekly on a schedule, so a CVE disclosed after a
  dependency was pinned still gets noticed.
* **Dependabot** (`.github/dependabot.yml`) opens pull requests when a dependency
  is outdated or affected by an advisory. Test tooling and production
  dependencies are grouped into separate PRs so a `pytest` bump never hides
  inside a runtime change.

Only `requirements.txt` is audited. `requirements-dev.txt` holds pytest and
friends, which never run in production; auditing them would create noise about a
vulnerability that cannot be exploited here.

### Protecting `main`

Branch protection is configured in the web interface, not in this repository.
Go to **Settings → Rules → New branch ruleset**, target `main`, and enable the
rules below.

> There are two different GitHub screens and the wording differs. The names
> further down in this section are the **ruleset** names. Classic branch
> protection uses different labels for two of them.

**Rules to enable in a ruleset:**

| Rule in the UI | What it does | Notes |
| --- | --- | --- |
| **Require a pull request before merging** | no direct pushes to `main` | set **Required approvals** to `1`, and tick **Dismiss stale pull request approvals when new commits are pushed** |
| **Require status checks to pass before merging** | CI must be green | add the two checks listed below, and tick **Require branches to be up to date before merging** |
| **Restrict deletions** | nobody can delete `main` | on by default |
| **Block force pushes** | no history rewriting | on by default |
| **Require linear history** *(optional)* | squash/rebase merges only | only if you want it — it blocks merge commits |

Then set **Bypass list** to **empty** (or "Organization admin" only, if you are
the sole maintainer). This is the ruleset equivalent of "include administrators":
if you leave the bypass list empty, the rules apply to owners and admins too.

**Required status checks** — these exact names:

* `tests-passed`
* `gitleaks (commit history)`

Require `tests-passed`, **not** the per-version jobs. Those are named
`pytest (Python 3.12)`, `pytest (Python 3.15)`, and so on — and the newest one
changes by itself when a new Python release ships. A required check is matched by
name, so requiring `pytest (Python 3.15)` would block every pull request the day
the matrix moves to 3.16. `tests-passed` is a small gate job with a fixed name
that only succeeds when every matrix entry succeeded.

`dependency-audit` is intentionally *not* in the required list either. It is
path-filtered and scheduled, so it never reports on most pull requests and would
block them forever. Dependabot PRs still trigger it, and the weekly run covers
everything else.

#### If you used "Add classic branch protection rule" instead

Classic protection is fine too, but translate the names:

| What you want | Classic checkbox | Careful |
| --- | --- | --- |
| block force pushes | **Do not allow force pushes** | the wording is inverted — it says *Do not allow* |
| block deletion | **Do not allow deletions** | also inverted |
| apply to admins | **Do not allow bypassing the above settings** | inverted again |
| strict checks | **Require branches to be up to date before merging** | inside the status-checks block |
| linear history | **Require linear history** | optional |

So if you cannot find "Block force pushes" / "Prevent deletion" / "Include
administrators", you are on the **classic** screen — look for the
**"Do not allow…"** checkboxes instead. On the **ruleset** screen the same
intent is expressed as the rules, the **Require branches to be up to date**
checkbox, and an empty **Bypass list**.

Branch protection on **private** repositories requires a paid plan (Pro, Team, or
Enterprise). Rulesets are available on the free plan for private repositories, so
prefer a ruleset if you intend to keep the repository private.
