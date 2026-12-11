[![GitHub stars](https://img.shields.io/github/stars/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/stargazers) [![GitHub forks](https://img.shields.io/github/forks/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/forks) [![GitHub issues](https://img.shields.io/github/issues/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/issues) [![License](https://img.shields.io/github/license/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter/blob/main/LICENSE) [![Code size](https://img.shields.io/github/languages/code-size/tassoman/etichetter?style=for-the-badge)](https://github.com/tassoman/etichetter)

[![Sponsor on Ko-fi](https://img.shields.io/badge/Sponsor-Ko--fi-ff5e5b?style=for-the-badge&logo=ko-fi)](https://ko-fi.com/tassoman)

# Etichettér

Etichettér is a Telegram bot that turns photos, image files, and static stickers received in a chat into labels for a Brother QL printer.

It accepts images from any, or an authorized list of Telegram users, offers separate text/barcode and photo processing modes, creates a monochrome preview for administrators, and sends the processed image to the configured Brother QL device through `brother-ql`. 

The project also detects common printer problems, reports them in Telegram, and includes optional alert audio and shell utilities for direct image printing.

## Features

**For everyone**

- Telegram bot for receiving photos, image documents, and static stickers
- Two image-processing modes:
  - **Text / Barcode:** Otsu-thresholded bi-level output for crisp text and codes
  - **Photo / Image:** Gamma-adjusted grayscale output with monochrome dithering
- Brother QL device validation and Telegram alerts for missing paper, open covers, wrong label rolls, permissions, and disconnections
- Bash helpers for direct Brother QL printing and dry-run previews
- English and Italian interface, following each user's Telegram language

**For administrators**

- Optional Telegram user allowlist
- Monochrome previews before printing, and alert audio tests
- Status reports: online/offline transitions with downtime and reason, plus private and public IP addresses
- Print statistics in SQLite: daily and all-time leaderboards, paper usage, and per-roll comparisons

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
python3 -m venv .
source bin/activate
```

3. Install Python dependencies:

```bash
pip install -r requirements.txt
pip-review -a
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

Set at least `TELEGRAM_BOT_TOKEN` in `.env` and choose your printer model. 

The example file documents every setting with a comment and groups them by purpose:

```dotenv
# Telegram bot
TELEGRAM_BOT_TOKEN=your_bot_token_here
ADMIN_TELEGRAM_USER=123456
ALLOWED_TELEGRAM_USERS=

# Printer
BROTHER_QL_MODEL=QL-650TD
BROTHER_QL_BACKEND=linux_kernel
BROTHER_QL_PRINTER=file:///dev/usb/lp0
BROTHER_QL_LABEL=62
BROTHER_QL_WIDTH=696

# Logging
LOG_LEVEL=WARNING

# Language
BOT_LANGUAGE=en

# Print statistics
STATS_DB_FILE=
STATS_TIMEZONE=Europe/Rome

# Bot status reporting
STATUS_STATE_FILE=
STATUS_HEARTBEAT_SECONDS=60
STATUS_FAILURE_THRESHOLD=2
PUBLIC_IP_URL=https://ipv4.myip.wtf/json
PUBLIC_IP_FALLBACK_URL=https://myip.wtf/json
```

- `TELEGRAM_BOT_TOKEN`: Bot token from [BotFather](https://t.me/BotFather). Required.
- `ADMIN_TELEGRAM_USER`: Numeric Telegram user ID with preview, `/test_audio`, `/status`, `/today`, `/stats`, `/roll`, and `/newroll` access. Leave it unset to disable admin mode.
- `ALLOWED_TELEGRAM_USERS`: Optional comma-separated numeric Telegram user IDs. An empty value allows all users.
- `BROTHER_QL_MODEL`: Brother QL printer model.
- `BROTHER_QL_BACKEND`: Backend used to reach the printer, `linux_kernel` or `pyusb`.
- `BROTHER_QL_PRINTER`: Printer target for the chosen backend: a device file URI, or a USB identifier such as `usb://0x04f9:0x2042`.
- `BROTHER_QL_LABEL`: Tape/label size in millimetres, such as `62`.
- `BROTHER_QL_WIDTH`: Raster width in pixels used while preparing images.
- `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`.
- `BOT_LANGUAGE`: Default language for messages with no user context (admin alerts, heartbeat, startup and shutdown). Supported: `en`, `it`. Messages sent to a user follow that user's Telegram interface language instead.
- `STATS_DB_FILE`: SQLite database for print statistics. Defaults to `state/stats.sqlite3`.
- `STATS_TIMEZONE`: Timezone that defines where "today" starts for `/today`, such as `Europe/Rome`. Empty means the server's local timezone.
- `STATUS_STATE_FILE`: Where the online/offline state is persisted. Defaults to `state/bot_status.json`.
- `STATUS_HEARTBEAT_SECONDS`: Heartbeat interval in seconds. One `WARNING` log line is written per heartbeat.
- `STATUS_FAILURE_THRESHOLD`: Consecutive failed heartbeats required before the bot declares itself offline. `2` means an outage is detected after roughly two minutes.
- `PUBLIC_IP_URL`: Public IP lookup endpoint, IPv4 preferred.
- `PUBLIC_IP_FALLBACK_URL`: Endpoint used only when the IPv4 lookup fails.

6. Start the bot:

```bash
bin/python bot.py
```

You can override the environment log level for one run:

```bash
bin/python bot.py --log-level ERROR
```

## Usage

### Printing a label

Send `/start` to the bot. Any, or authorized users can attach a photo, image document, or static sticker, then choose:

- **Text / Barcode** — preserves text and fine features using a bi-level threshold.
- **Photo / Image** — processes a photo for a grayscale/dithered print.

After a successful print the bot confirms with `Your label was printed, enjoy it!`

## Administration

Everything in this section requires `ADMIN_TELEGRAM_USER` to be set to your numeric Telegram user ID. Other users never see these buttons or receive these messages.

### Previews and alert audio

Administrators get two extra buttons after attaching an image:

- **Preview Text** — renders the label without printing it.
- **Preview Photo** — renders the dithered photo label without printing it.

Alert audio can be tested with:

```text
/test_audio
/test_audio no_paper
```

### Status reports

The bot reports its own availability to the administrator:

- **🟢 Bot online** — sent on every successful start, including how long the bot was offline and why, plus the machine's private and public IP addresses.
- **🔴 Bot going offline** — sent on a graceful stop (`systemctl stop`). It is skipped silently if the network is already down.
- **Recovery report** — after a connection outage, the bot stays silent while Telegram is unreachable and sends a single message when it is reachable again, with the measured downtime and reason.
- **🌐 IP address changed** — sent when the private or public address changes while the bot is running.

Offline reasons are reported as `service was stopped`, `connection to Telegram failed`, or `unexpected shutdown (crash or kill)`.

Administrators can query the current state at any time: `/status`

The reply contains the online/offline state, uptime or current downtime, the last offline reason, and both IP addresses.

### Heartbeat and local logging

A heartbeat calls the Telegram API every `STATUS_HEARTBEAT_SECONDS` (default 60) and writes **one `WARNING` line per attempt** to the journal, for example:

```text
Heartbeat OK (online, uptime 3 days, 4 hours, 12 minutes)
Heartbeat FAILED (1/2): TimedOut - retrying in 60s
```

Because the line is emitted at `WARNING`, it is visible with the default `LOG_LEVEL=WARNING`. A missing line therefore means the process itself is not running, which makes the journal a liveness check independent of Telegram.

The public IP is checked every two heartbeats (driven by minute parity) against `PUBLIC_IP_URL`, falling back to `PUBLIC_IP_FALLBACK_URL` only when the IPv4 lookup fails. The lookup service allows one request per minute per IP address, so the default cadence stays well inside that limit.

### Print statistics

Every successful print is recorded in a SQLite database (`STATS_DB_FILE`, default `state/stats.sqlite3`). A failed print is never counted. For each print the bot stores the Telegram user id, the timestamp, the print mode (text or photo), the label height in millimetres, and the score it earned.

The label width is fixed at 62 mm, so the height follows from the processed image's pixel aspect ratio. Scoring rewards saving paper and penalises wasting it:

```text
ratio  = min(2.5, max(0.5, height_mm / 62))
points = 10 - (ratio - 1) * 20
```

A square label is worth 10 points, a half-height landscape label 20, and a double-height portrait label −10. Negative scores are kept and summed, so a wasteful print really does cost the participant points.

A label taller than 2.5× its width (155 mm) is refused before printing, with a message explaining the measured height and the limit.

Four administrator-only commands report on the data: `/today` `/stats` `/roll` `/newroll`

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

## Languages

The bot speaks English and Italian. English is the source language: every message is written in English in the code, and Italian comes from a translation catalog.

Each user sees the bot in their own Telegram interface language. If that language is not available yet, the bot replies in `BOT_LANGUAGE` (English by default). Messages that have no user behind them — admin alerts, heartbeat reports, startup and shutdown notices — always use `BOT_LANGUAGE`.

Numbers, dates and times follow the same language. Italian users see `6,2 cm` and `13,0 p.ti` with a 24-hour clock, English users see `6.2 cm` and `13.0 pts` with a 12-hour clock. Units are always metric: the bot never converts to inches or ounces.

Adding a language is a translation-only task; see [CONTRIBUTING.md](CONTRIBUTING.md#translations).

## Direct printing utilities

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

## Printer Permissions

The process needs read and write access to the printer device. When using the included systemd unit, the service belongs to the `lp` group. Verify and configure access for the selected operating user, for example:

```bash
sudo usermod -aG lp ${USER}
ls -lah /dev/usb/lp0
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

### Install and enable the service:

```bash
sudo cp etichetter-bot.service /etc/systemd/system/etichetter-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now etichetter-bot.service
```

### Useful commands:

```bash
sudo systemctl status etichetter-bot.service
sudo journalctl -u etichetter-bot.service -f
sudo systemctl restart etichetter-bot.service
```

## Updating

Stop the bot, pull the latest code from `main` branch, or latest release, and upgrade all Python packages:

```bash
sudo systemctl stop etichetter-bot.service
cd /path/to/etichetter
git pull --ff-only
source bin/activate
pip-review -a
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
- **Unauthorized users:** set `ALLOWED_TELEGRAM_USERS` to a comma-separated list of Telegram numeric IDs, or delete this environment variable.

## Contributing

Contributions are welcome. Development setup, the test suite, continuous
integration, and repository security are documented in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licensing

This project is licensed under the **GNU Affero General Public License v3.0**. See [LICENSE](LICENSE) for the full terms.

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/L3I72B94LT)
