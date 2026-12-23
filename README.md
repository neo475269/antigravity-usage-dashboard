# Antigravity Usage Dashboard

Interactive usage analytics dashboard hosted on GitHub Pages, automatically updated hourly from local Antigravity telemetry with **zero LLM token usage**.

## Privacy
- All session titles are anonymized (e.g., `Interactive Session #01`, `Garmin Run Sync #02`, `Slack Check-In #03`).
- Raw conversation UUIDs are hashed into short opaque IDs (`s-xxxxxxxx`).
- No prompt contents, file paths, or secrets are exported.

## Local Sync
Run manually anytime:
```powershell
python scripts/sync_usage.py --push
```
