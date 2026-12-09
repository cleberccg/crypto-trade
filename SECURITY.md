# Security and private data

Do not include credentials, balances, order identifiers, financial exports or raw operational logs in public issues or pull requests. Describe the affected component and reproduce with synthetic data.

For suspected credential exposure, contact the owner privately through an already established channel. No dedicated private reporting address or advisory configuration has been verified. Never post a secret to request help.

Treat committed credentials as compromised: the owner should rotate/revoke them at the provider, review access and coordinate cleanup of published history and copies. Current-file removal and ignore rules are insufficient. History rewriting and credential revocation require separate authorization and were not performed in this review.

Evaluate in a fresh clone with synthetic inputs and a disposable database. Bind API services to loopback, replace development authentication defaults and avoid process-start controls/live launchers. The operational monitor can expose process control even when its configuration says READONLY.

See [the portfolio review](docs/PORTFOLIO_REVIEW.md) for findings and audit limitations. This document does not certify security or readiness for unattended trading.
