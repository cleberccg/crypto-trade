# Real frontend captures with synthetic data

| Image | Route | Scope |
| --- | --- | --- |
| dashboard-synthetic.png | / | Existing monitoring UI; synthetic snapshot, no balances, no worker, disabled controls |
| backtests-synthetic.png | /backtests | Existing list/filter UI; one clearly identified synthetic record, no financial results |

Captured from the existing production frontend build using a fresh headless Chrome profile and the loopback-only fixture server in [capture_portfolio.py](../capture_portfolio.py). The backend is never imported. No production configuration, operational database or exchange credential is used. All mutation requests return HTTP 405; unimplemented API routes return 404. External DNS is disabled for the capture browser. CSS entrance animations are disabled only in the served capture HTML to avoid capturing a partially transparent table; application source is unchanged.

The UI is currently in Portuguese. LIVE/MAINNET labels and the sidebar Admin label are existing interface text, not proof of an account connection or an administrator session. The fixture uses a read-only browser role. No screenshot is evidence of end-to-end backend operation or financial performance.

Reproduce after building the frontend, with an already installed browser:

```powershell
python docs/capture_portfolio.py --browser 'C:/Program Files/Google/Chrome/Application/chrome.exe'
```

Review captures visually before publication. Never substitute an operational screenshot without sanitization.
