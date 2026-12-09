# Manual-close reconciliation: public technical summary

This document replaces an account-specific reconciliation report. Real order/fill identifiers, timestamps tied to transactions, balances, quantities, fees, PnL, process identifiers and private infrastructure details have been removed from the current text. Original values remain in earlier Git revisions unless separately remediated.

## Engineering problem

A manual exchange execution can diverge from the platform's persisted position state. Importing that execution safely requires verified ownership, fill identity, fee provenance, idempotent accounting and synchronized SQL/JSON projections. A matching aggregate balance alone is insufficient evidence of ownership or fee provenance.

## Implemented preparation

[execution/manual_close_accounting.py](../execution/manual_close_accounting.py) contains offline calculations and transactional simulation that reuse the legacy-close repository, fill ledger and events. It checks identity, totals and ownership, preserves original evidence and prevents duplicate financial application.

This preparation is restricted to SQLite simulation. It is not a production importer, and the existing guard must not be removed to attempt deployment. The specific importer rejects partial executions for review; this does not change other partial-fill handling.

See [the regression tests](../tests/test_manual_close_accounting.py) and [the portfolio review](PORTFOLIO_REVIEW.md).

## Outstanding operational boundaries

Production integration would require worker composition, concurrency/locking verification in a disposable InnoDB lab, backup and restore checks, provenance acceptance and consistent SQL/JSON recovery. A direct SQL update or worker restart alone is not a reconciliation procedure.

No account state, operation result or present deployment status is asserted by this public summary. No real order or reconciliation write was performed during the portfolio documentation review.
