[![GitHub stars](https://img.shields.io/github/stars/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/stargazers) [![GitHub forks](https://img.shields.io/github/forks/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/forks) [![GitHub issues](https://img.shields.io/github/issues/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/issues) [![License](https://img.shields.io/github/license/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/blob/main/LICENSE) [![Code size](https://img.shields.io/github/languages/code-size/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter)

[![Sponsor on Ko-fi](https://img.shields.io/badge/Sponsor-Ko--fi-ff5e5b?style=for-the-badge&logo=ko-fi)](https://ko-fi.com/tassoman)

# Etichetter

Etichetter is a Telegram bot that turns photos, image files, and static stickers received in a chat into labels for a Brother QL printer. It accepts images from authorized Telegram users, offers separate text/barcode and photo processing modes, creates a monochrome preview for administrators, and sends the processed image to the configured Brother QL device through `brother-ql`. The project also detects common printer problems, reports them in Telegram, and includes optional alert audio and shell utilities for direct image printing.

## Features

- Telegram bot for receiving photos, image documents, and static stickers
- Two image-processing modes:
  - **Text / Barcode:** Otsu-thresholded bi-level output for crisp text and codes
  - **Photo / Image:** Gamma-adjusted grayscale output with monochrome dithering
- Optional Telegram user allowlist and administrator-only previews and audio tests
- Administrator status reports: online/offline transitions with downtime and reason, plus private and public IP addresses
- Print statistics in SQLite: daily and all-time leaderboards, paper usage, and per-roll comparisons
- Brother QL device validation and Telegram alerts for missing paper, open covers, wrong label rolls, permissions, and disconnections
- Linux systemd service example for running the bot continuously
- Bash helpers for direct Brother QL printing and dry-run previews
- Configurable printer model, backend, USB/device target, label size, image width, and log level

## Requirements

- Linux, for the included USB/Linux kernel printer setup and systemd unit
- Python 3.10 or newer
- A Brother QL printer with the required label roll installed
- ImageMagick/Wand native dependencies
- A Telegram bot token from [BotFather](https://t.me/BotFather)
- Access to the printer device, typically `/dev/usb/lp0`

## Installation

1. Clone the repository:

```bash
git clone https://github.com/tassoman/etichetter.git
cd etichetter
```

2. Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

3. Install Python dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

4. Install the ImageMagick native library required by Wand. On Debian or Ubuntu:

```bash
sudo apt update
sudo apt install imagemagick libmagickwand-dev
```

On other operating systems or distributions, install the equivalent ImageMagick development package.

5. Create a local environment file:

```bash
cp env-example.txt .env
```

Set at least `TELEGRAM_BOT_TOKEN` in `.env`. The example configuration also contains printer and access-control settings:

```dotenv
BROTHER_QL_BACKEND=linux_kernel
BROTHER_QL_PRINTER=file:///dev/usb/lp0
BROTHER_QL_MODEL=QL-650TD
BROTHER_QL_LABEL=62
BROTHER_QL_WIDTH=696

LOG_LEVEL=WARNING

ADMIN_TELEGRAM_USER=123456
TELEGRAM_BOT_TOKEN=your_bot_token_here
ALLOWED_TELEGRAM_USERS=

STATUS_STATE_FILE=
STATUS_HEARTBEAT_SECONDS=60
STATUS_FAILURE_THRESHOLD=2
PUBLIC_IP_URL=https://ipv4.myip.wtf/json
PUBLIC_IP_FALLBACK_URL=https://myip.wtf/json
STATS_DB_FILE=
STATS_TIMEZONE=
```

- `BROTHER_QL_MODEL`: Brother QL printer model.
- `BROTHER_QL_PRINTER`: Printer backend identifier or USB device URI.
- `BROTHER_QL_LABEL`: Tape/label size, such as `62`.
- `BROTHER_QL_WIDTH`: Raster width used while preparing images.
- `ADMIN_TELEGRAM_USER`: Numeric Telegram user ID with preview and `/test_audio` access. Leave it unset to disable admin mode.
- `ALLOWED_TELEGRAM_USERS`: Optional comma-separated numeric Telegram user IDs. An empty value allows all users.
- `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`.
- `STATUS_STATE_FILE`: Where the online/offline state is persisted. Defaults to `state/bot_status.json`.
- `STATUS_HEARTBEAT_SECONDS`: Heartbeat interval in seconds. One `WARNING` log line is written per heartbeat.
- `STATUS_FAILURE_THRESHOLD`: Consecutive failed heartbeats required before the bot declares itself offline. `2` means an outage is detected after roughly two minutes.
- `PUBLIC_IP_URL`: Public IP lookup endpoint, IPv4 preferred.
- `PUBLIC_IP_FALLBACK_URL`: Endpoint used only when the IPv4 lookup fails.
- `STATS_DB_FILE`: SQLite database for print statistics. Defaults to `state/stats.sqlite3`.
- `STATS_TIMEZONE`: Timezone that defines where "today" starts for `/today`, such as `Europe/Rome`. Empty means the server's local timezone.

6. Start the bot:

```bash
.venv/bin/python bot.py
```

You can override the environment log level for one run:

```bash
.venv/bin/python bot.py --log-level ERROR
```

## Telegram Usage

Send `/start` to the bot. Authorized users can attach a photo, image document, or static sticker, then choose:

- **Text / Barcode** — preserves text and fine features using a bi-level threshold.
- **Photo / Image** — processes a photo for a grayscale/dithered print.

If `ADMIN_TELEGRAM_USER` is configured, that user also receives **Preview Text** and **Preview Photo** buttons. Administrators can test alert audio with:

```text
/test_audio
/test_audio no_paper
```

## Administrator Status Reports

When `ADMIN_TELEGRAM_USER` is set, the bot reports its own availability to that user:

- **🟢 Bot online** — sent on every successful start, including how long the bot was offline and why, plus the machine's private and public IP addresses.
- **🔴 Bot going offline** — sent on a graceful stop (`systemctl stop`). It is skipped silently if the network is already down.
- **Recovery report** — after a connection outage, the bot stays silent while Telegram is unreachable and sends a single message when it is reachable again, with the measured downtime and reason.
- **🌐 IP address changed** — sent when the private or public address changes while the bot is running.

Offline reasons are reported as `service was stopped`, `connection to Telegram failed`, or `unexpected shutdown (crash or kill)`.

Administrators can query the current state at any time:

```text
/status
```

The reply contains the online/offline state, uptime or current downtime, the last offline reason, and both IP addresses.

### Heartbeat and local logging

A heartbeat calls the Telegram API every `STATUS_HEARTBEAT_SECONDS` (default 60) and writes **one `WARNING` line per attempt** to the journal, for example:

```text
Heartbeat OK (online, uptime 3 days, 4 hours, 12 minutes)
Heartbeat FAILED (1/2): TimedOut - retrying in 60s
```

Because the line is emitted at `WARNING`, it is visible with the default `LOG_LEVEL=WARNING`. A missing line therefore means the process itself is not running, which makes the journal a liveness check independent of Telegram.

The public IP is checked every two heartbeats (driven by minute parity) against `PUBLIC_IP_URL`, falling back to `PUBLIC_IP_FALLBACK_URL` only when the IPv4 lookup fails. The lookup service allows one request per minute per IP address, so the default cadence stays well inside that limit.

## Print Statistics

Every successful print is recorded in a SQLite database (`STATS_DB_FILE`, default `state/stats.sqlite3`). A failed print is never counted. For each print the bot stores the Telegram user id, the timestamp, the print mode (text or photo), the label height in millimetres, and the score it earned.

The label width is fixed at 62 mm, so the height follows from the processed image's pixel aspect ratio. Scoring rewards saving paper and penalises wasting it:

```text
ratio  = max(0.5, height_mm / 62)
points = 10 - (ratio - 1) * 10
```

A square label is worth 10 points, a half-height landscape label 15, a double-height portrait label 0, and a triple-height one −10. Negative scores are kept and summed, so a wasteful print really does cost the participant points.

Four administrator-only commands report on the data:

```text
/today
/stats
/roll
/newroll
```

- **`/today`** — a podium of the three most active participants of the current day, then the day's totals and the text/photo split:

  ```text
  🥇 Mario (13.0 pts)
  🥈 Laura (9.5 pts)
  🥉 Franz (-2.2 pts)

  Today totals: 2.43 m of paper in 53 stickers for 12 participants
  text 33% (3) / photos 67% (6)
  ```

  When nobody has printed yet the reply is simply `No prints today yet.` The day boundary follows `STATS_TIMEZONE`, or the server's local timezone when it is unset.

- **`/stats`** — the same podium and totals for all time, since the bot first started recording.

- **`/roll`** — totals for the current roll, compared with the previous roll and with the average of all closed rolls. Both the reference values and the deltas are shown. No podium is included.

- **`/newroll`** — closes the current roll and starts a new one, replying with a summary of the roll just closed. It refuses when the current roll has no prints, so roll numbers never have gaps. Starting a new roll does not affect `/today`, which stays calendar-based.

Participants are identified by their Telegram user id, because names change. The most recent name is stored for display only, falling back to `@username` and then to the numeric id.

## Printer Permissions

The process needs read and write access to the printer device. When using the included systemd unit, the service belongs to the `lp` group. Verify and configure access for the selected operating user, for example:

```bash
sudo usermod -aG lp YOUR_USER
ls -l /dev/usb/lp0
```

You may need to log out and back in after changing group membership.

## Running as a systemd Service

The repository includes `etichetter-bot.service` as a template. Before installing it, review and update the paths, service user, and group for your system:

```ini
User=tassoman
Group=lp
WorkingDirectory=/home/tassoman/etichetter
EnvironmentFile=/home/tassoman/etichetter/.env
ExecStart=/home/tassoman/etichetter/.venv/bin/python /home/tassoman/etichetter/bot.py
```

Install and enable the service:

```bash
sudo cp etichetter-bot.service /etc/systemd/system/etichetter-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now etichetter-bot.service
```

Useful commands:

```bash
sudo systemctl status etichetter-bot.service
sudo journalctl -u etichetter-bot.service -f
sudo systemctl restart etichetter-bot.service
```

## Direct Printing Utilities

The shell tools can process or print an image outside Telegram. For a preview only:

```bash
./shell/print.sh --dry-run image.png
./shell/print.sh --dry-run --crisp image.png
./shell/print.sh --dry-run --photo image.png
```

Print an image directly:

```bash
./shell/print.sh image.png
```

The utility uses ImageMagick (`magick`) and the local virtual environment's `brother_ql` command. Make sure your `.venv` contains the CLI and is located at the repository root.

## Updating

Stop the bot, pull the latest code, and upgrade all Python packages:

```bash
sudo systemctl stop etichetter-bot.service
cd /path/to/etichetter
git pull --ff-only
.venv/bin/pip install -r requirements.txt
.venv/bin/pip-review -a
sudo systemctl start etichetter-bot.service
```

After updating, compare `env-example.txt` with `.env` and check the service logs:

```bash
sudo systemctl status etichetter-bot.service
sudo journalctl -u etichetter-bot.service -n 100 --no-pager
```

## Troubleshooting

- **Bot will not start:** confirm `TELEGRAM_BOT_TOKEN` exists in `.env` and the virtual environment dependencies are installed.
- **Printer not found:** confirm the printer is powered on, verify `/dev/usb/lp0`, and check read/write permissions.
- **Permission denied:** add the service user to the `lp` group and restart the service.
- **Image processing fails:** verify ImageMagick and the Wand native library are installed.
- **Wrong labels or sizing:** check `BROTHER_QL_MODEL`, `BROTHER_QL_LABEL`, and `BROTHER_QL_WIDTH` in `.env`.
- **Unauthorized users:** set `ALLOWED_TELEGRAM_USERS` to a comma-separated list of Telegram numeric IDs.

## Contributing

Contributions are welcome. Please:

1. Fork the repository and create a focused feature or fix branch.
2. Keep Python changes clear and type-safe where practical.
3. Preserve Telegram authorization checks and printer error handling.
4. Test with a Telegram bot and, when available, a Brother QL printer.
5. Avoid committing `.env`, bot tokens, printer credentials, or generated preview files.
6. Open a pull request with a clear description, test instructions, and relevant configuration changes.

Reporting printer-specific bugs should include the printer model, label size, backend, relevant log output, and sanitized environment settings without secrets.

## Running the Tests

The project ships with a [pytest](https://pytest.org) unit-test suite that covers the
application logic (image processing, printer error handling, network formatting,
status tracking, and configuration parsing). It never contacts Telegram, the
network, or a real printer, and it does not read your `.env` file.

Install the test tools once:

```bash
bin/python -m pip install -r requirements-dev.txt
```

Then run the suite:

```bash
bin/python -m pytest
```

You will get a summary such as `160 passed`, followed by a coverage table showing
which lines of `app/` and `bot.py` the tests executed. A failing test means a
behaviour changed in a way a test did not expect - check the assertion message for
what was expected versus what actually happened.

Useful variations:

```bash
bin/python -m pytest -q --no-cov          # faster: skip the coverage report
bin/python -m pytest tests/test_printer.py  # only one file
bin/python -m pytest -k "ipv6"            # only tests whose name matches "ipv6"
bin/python -m pytest -x                   # stop at the first failure
```

The tests that exercise the image pipeline need the native ImageMagick library.
If it is missing they skip themselves, so the suite still runs on any machine.
CI installs ImageMagick and sets `ETICHETTER_REQUIRE_MAGICK=1`, which turns those
skips into failures: in CI a missing library means a broken pipeline, not a
laptop without ImageMagick.

### Continuous integration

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
interpreter: edit `MINIMUM_MINOR` and the Requirements section above.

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

## Licensing

This project is licensed under the **GNU Affero General Public License v3.0**. See [LICENSE](LICENSE) for the full terms.

## Project Structure

```text
app/                 Telegram handlers, configuration, image processing, and printer logic
audio/               Optional voice/alert audio files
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

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/L3I72B94LT)
