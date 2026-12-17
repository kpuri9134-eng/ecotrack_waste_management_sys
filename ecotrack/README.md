# EcoTrack AI
Run `python app.py` (Python 3.9+, no pip packages), then open http://localhost:8000.

Optional Claude features (chat, photo sorting): set `ANTHROPIC_API_KEY` before running.
Windows PowerShell: `$env:ANTHROPIC_API_KEY="your-key"`. Mac/Linux: `export ANTHROPIC_API_KEY=your-key`.
API use is billed. Questions, operational data and uploaded photos are sent to Anthropic.

| AI feature | Method | Needs key |
|---|---|---|
| Days until each bin is full | Average daily fill rise | No |
| 7-day waste forecast | Same-weekday average, 4 weeks | No |
| Collection route | Nearest neighbour, straight-line | No |
| Unusual collections | More than 2.5 standard deviations above the mean | No |
| Assistant | Claude, or keyword answers offline | Optional |
| Waste sorting | Claude (text and photo), or keywords offline | Photo only |

Limits: local demo with no login. Sample data is generated on first run. Delete `waste.db` to reset.
