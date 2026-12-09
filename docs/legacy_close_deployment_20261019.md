# Legacy-close deployment: public technical summary

This document replaces an operational report that contained private account balances, position quantities, process identifiers and local infrastructure details. Those values have been removed from the current file. Earlier Git revisions still contain the original report; current redaction does not remove historical exposure.

## Engineering scope

The recorded work covered schema migration, backup/restore verification, startup reconciliation and an optional HOLD/RELEASE barrier. The barrier is intended to allow reconciliation checks before strategy cycles. Existing OPEN/DUST ownership and accounting must remain consistent across SQL and JSON state.

Relevant implementation:

- [Migration](../database/migrations/20261019_legacy_close.sql) and [acceptance queries](../database/migrations/20261019_legacy_close_checks.sql).
- [Live service](../execution/live_trading_service.py).
- [Legacy-close repository](../execution/legacy_close.py).
- [Offline regression tests](../tests/test_legacy_close.py).

## Verification boundaries

This summary does not certify current process state, balances, deployment success or authorization to trade. Historical test totals are intentionally omitted; use the [current portfolio review](PORTFOLIO_REVIEW.md) for tests executed during this documentation task.

Deployment, worker restarts, schema changes, backups of operational data and live execution require a separate operational procedure and explicit authorization. No such action was performed in the portfolio documentation review.
