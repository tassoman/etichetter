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
request, against Python 3.12 and 3.14. It installs ImageMagick and both
requirements files, then runs `python -m pytest`.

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
