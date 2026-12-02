1. `python -m venv .`
2. 

## Logging

Set `LOG_LEVEL` in `.env` to `DEBUG`, `INFO`, `WARNING`, `ERROR`, or
`CRITICAL`. It defaults to `INFO`; the example configuration sets `WARNING`
for production. The `--log-level` flag overrides `.env`, for example:

```bash
bin/python bot.py --log-level ERROR
```
