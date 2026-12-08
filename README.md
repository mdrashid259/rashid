# EarnSphere Global — secure Telegram task marketplace

This repository contains a Python Telegram bot backed by PostgreSQL. It uses an append-only transaction ledger for available balance, manual admin review for submissions/deposits/withdrawals, and database migrations. It does **not** make, claim, or automate real-world payments. An admin must independently verify deposits and separately send any approved withdrawal through the selected payment provider.

> **Status:** implementation scaffold / not yet certified production-ready. The remote code-writing environment cannot run PostgreSQL or Telegram integration tests, and no deployment/payment provider has been configured. Review the incomplete items and run the checks below before handling real users or money.

## Features implemented

- `/start` registration, user profile/dashboard, Bangla/English preference, referral link/tracking.
- Active tasks, task details, text proof submissions, duplicate pending/approved submission protection, submission limits.
- Admin task create/edit/deactivate; review queue and approve/reject.
- PostgreSQL ledger with unique idempotency keys; approved task rewards and verified deposits are credited transactionally.
- Withdrawals reserve available funds; rejecting a withdrawal refunds through a new ledger entry. Approval is only an approval for a separate manual payout, not proof that money was sent.
- Deposit requests stay pending and never affect balance until manually verified and approved.
- Payment method labels: bKash, Nagad, Rocket, bank transfer, PayPal, Payoneer, Wise, USDT. No payment API/integration or FX conversion is included.
- Admin/super-admin authorization, designated owner from `OWNER_TELEGRAM_ID`, user suspension, audit records, health command.
- PostgreSQL schema migration, environment-based secrets, input validation, logging, starter unit tests.

## Mobile-first setup

You can create/edit repository files on a phone using the GitHub app or browser. Runtime setup still needs a machine or hosting shell with Python and PostgreSQL; you cannot run a persistent bot solely inside the GitHub mobile app.

1. In GitHub, open the repository and switch the branch selector to `copilot/earnsphere-telegram-bot` to inspect these changes. Do not paste a real token into GitHub files or chat.
2. Install Python 3.11+ and PostgreSQL 14+ on a trusted host you control. Create a database and a restricted database user; keep a private backup before production use.
3. Clone the repository and check out the feature branch. In the project folder run:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
   pip install -r requirements.txt
   pip install psycopg[binary] pytest
   ```
4. Copy `.env.example` to `.env`. Edit `.env` locally (never commit it): set the BotFather token, PostgreSQL URL, and the numeric Telegram ID of the one designated owner. Set a strong database password. Example PostgreSQL URL: `postgresql+asyncpg://earnsphere:YOUR_PASSWORD@127.0.0.1:5432/earnsphere`.
5. Run the initial additive migration: `alembic upgrade head`. This creates missing tables and three roles; it does not delete data. Back up the database before future schema changes.
6. Run tests: `pytest -q`. Start the bot: `python -m earnsphere.main`. Message it in Telegram with `/start`; then verify commands using a private test bot and non-production database.
7. For 24/7 operation on a Linux host you control, use a process supervisor such as systemd and enable restart-on-failure. Keep PostgreSQL persistent and private, restrict SSH/firewall access, set up encrypted off-host backups, monitor disk/DB availability, and rotate credentials if exposed. Free hosts may sleep or terminate processes; no free 24/7 availability is guaranteed. No host is selected or configured by this project.

## Admin commands

Use `/admin` to see the command menu. The owner is the numeric ID configured in `OWNER_TELEGRAM_ID`; no user can self-promote. The owner may grant/revoke ordinary admin access with `/admin_add USER_ID` and `/admin_remove USER_ID`. A user must first start the bot to be in the database.

- Create task: `/task_create title|description|reward|submission_limit`
- Edit task: `/task_edit ID|title|description|reward|submission_limit`
- Deactivate: `/task_deactivate ID`
- Review: `/submissions`, then `/approve ID` or `/reject ID reason`
- Deposits: `/deposits`, `/deposit_approve ID` only after external verification, or `/deposit_reject ID`
- Withdrawals: `/withdrawals`, `/withdraw_approve ID` or `/withdraw_reject ID`
- Users/audit: `/users`, `/suspend USER_ID`, `/unsuspend USER_ID`, `/audit`, `/health`

Users: `/tasks`, `/task ID`, `/submit ID proof text`, `/balance`, `/history`, `/deposit METHOD AMOUNT PAYMENT_REFERENCE`, `/withdraw METHOD AMOUNT ACCOUNT_DETAILS`, `/referrals`, `/language bn` or `/language en`.

## Ledger and payment safety

Amounts use `Decimal` and PostgreSQL `NUMERIC(18,2)`. Each balance is the sum of immutable transaction rows. A task approval/deposit approval creates its ledger credit and status update in one database transaction; unique idempotency keys prevent duplicate credits. Pending deposits are not included. Withdrawal request debits/reserves funds; rejection adds a compensating refund entry. Never edit/delete ledger rows manually. Correct mistakes through a reviewed compensating entry and audited admin process. Reconcile the ledger against independently verified payment records before every real payout.

The configured `LEDGER_CURRENCY` is one ledger denomination. Listing USDT/PayPal/etc. does not provide exchange rates or convert between currencies. Clarify payment terms and applicable laws, taxes, consumer protection, and provider rules before public launch.

## Backup and recovery

Use PostgreSQL-native backups on the host, e.g. `pg_dump --format=custom --no-owner --file=earnsphere-$(date +%F).dump "$DATABASE_URL"` (use a properly configured PostgreSQL client URL; do not put credentials in shell history). Encrypt backups, store them separately, restrict access, retain a rotation policy, and regularly test restore into a separate database. A database backup is not useful until restoration has been tested. Stop writes or use a consistent snapshot during recovery, restore to a new database first, validate balances/reconciliation, and only then switch service configuration. Never run `alembic downgrade` on financial data; downgrade is intentionally disabled.

## Current limitations / required before production

- No live PostgreSQL, Telegram, migration, or full workflow tests were executed in this code-writing environment. Unit tests cover only input validation; manually run and add integration tests for registration, task creation/submission/approval, duplicate processing, ledger/history, deposits and withdrawals against a disposable PostgreSQL instance.
- No payment provider integration, payment verification automation, withdrawal execution, FX conversion, payment receipts upload/storage, support ticket system, rate limiting, privacy/data-retention workflow, or account deletion flow is provided. Payments must remain manual and independently reconciled.
- Task proof is plain text (can include a URL); Telegram file/media upload proof is not implemented. Referral attribution exists, but no referral bonus is configured.
- Admin commands do not yet provide every requested screen/report (full ledger browsing and settings management are incomplete). User-facing language preference is stored, but most responses are English; a full Bangla translation catalog is incomplete.
- Add PostgreSQL-backed concurrent/race-condition tests, periodic backup/restore drills, monitoring/alerting, external security review, privacy/legal review, and abuse/rate controls before accepting public users or real funds.
- Hosting costs depend on provider and are not included. No paid service was used, purchased, deployed, or published here.

## Database tables

`users`, `roles`, `tasks`, `submissions`, `transactions`, `deposits`, `withdrawals`, `referrals`, `settings`, and `admin_audit_logs` are defined in `earnsphere/models.py` and created by Alembic revision `0001_initial`.
