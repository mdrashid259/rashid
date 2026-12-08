from __future__ import annotations

from decimal import Decimal, InvalidOperation
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from .models import AdminAuditLog, Deposit, Referral, Role, Submission, Task, Transaction, User, Withdrawal

PAYMENT_METHODS = {"bkash", "nagad", "rocket", "bank_transfer", "paypal", "payoneer", "wise", "usdt"}


def parse_amount(raw: str) -> Decimal:
    try:
        amount = Decimal(raw).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ValueError("Amount must be a valid number, e.g. 50 or 125.50.")
    if not amount.is_finite() or amount <= 0 or amount > Decimal("9999999999999999.99"):
        raise ValueError("Amount must be greater than zero and within the supported limit.")
    return amount


def normalize_method(raw: str) -> str:
    method = raw.strip().lower().replace(" ", "_")
    if method not in PAYMENT_METHODS:
        raise ValueError("Unsupported method. Choose: bKash, Nagad, Rocket, bank_transfer, PayPal, Payoneer, Wise, USDT.")
    return method


class Marketplace:
    def __init__(self, sessions: async_sessionmaker, currency: str):
        self.sessions, self.currency = sessions, currency

    async def ensure_owner(self, owner_id: int) -> None:
        async with self.sessions.begin() as s:
            role = await s.scalar(select(Role).where(Role.name == "super_admin"))
            user_role = await s.scalar(select(Role).where(Role.name == "user"))
            existing = await s.get(User, owner_id)
            if existing is None:
                s.add(User(telegram_id=owner_id, first_name="Bot owner", role_id=role.id))
            else:
                existing.role_id = role.id

    async def register(self, tg_user, referral_id: int | None = None) -> tuple[User, bool]:
        async with self.sessions.begin() as s:
            user = await s.get(User, tg_user.id)
            if user:
                user.username, user.first_name = tg_user.username, (tg_user.first_name or "")[:128]
                return user, False
            user_role = await s.scalar(select(Role).where(Role.name == "user"))
            referrer = None
            if referral_id and referral_id != tg_user.id:
                referrer = await s.get(User, referral_id)
            user = User(telegram_id=tg_user.id, username=tg_user.username,
                        first_name=(tg_user.first_name or "")[:128], role_id=user_role.id,
                        referred_by=referrer.telegram_id if referrer else None)
            s.add(user)
            await s.flush()
            if referrer:
                s.add(Referral(referrer_user_id=referrer.telegram_id, referred_user_id=user.telegram_id))
            return user, True

    async def set_language(self, user_id: int, language: str) -> None:
        if language not in {"en", "bn"}:
            raise ValueError("Language must be en or bn.")
        async with self.sessions.begin() as s:
            user = await s.get(User, user_id)
            if user:
                user.language = language

    async def get_user(self, user_id: int):
        async with self.sessions() as s:
            return await s.get(User, user_id)

    async def balance(self, user_id: int) -> Decimal:
        async with self.sessions() as s:
            value = await s.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(Transaction.user_id == user_id))
            return Decimal(value)

    async def tasks(self, active_only: bool = True):
        async with self.sessions() as s:
            q = select(Task).order_by(Task.id.desc())
            if active_only:
                q = q.where(Task.active.is_(True))
            return list((await s.scalars(q.limit(30))).all())

    async def task(self, task_id: int):
        async with self.sessions() as s:
            return await s.get(Task, task_id)

    async def submit(self, user_id: int, task_id: int, proof: str) -> int:
        proof = proof.strip()
        if not proof or len(proof) > 4000:
            raise ValueError("Proof must be 1–4000 characters.")
        async with self.sessions.begin() as s:
            user = await s.get(User, user_id)
            if not user or user.suspended:
                raise ValueError("Your account is unavailable or suspended.")
            task = await s.scalar(select(Task).where(Task.id == task_id).with_for_update())
            if not task or not task.active:
                raise ValueError("Task is not available.")
            prior = await s.scalar(select(Submission.id).where(Submission.user_id == user_id, Submission.task_id == task_id, Submission.status.in_(["pending", "approved"])).limit(1))
            if prior:
                raise ValueError("You already have a pending or approved submission for this task.")
            count = await s.scalar(select(func.count(Submission.id)).where(Submission.task_id == task_id, Submission.status == "approved"))
            if count >= task.max_submissions:
                task.active = False
                raise ValueError("This task has reached its approved submission limit.")
            submission = Submission(user_id=user_id, task_id=task_id, proof=proof)
            s.add(submission)
            await s.flush()
            return submission.id

    async def list_submissions(self, status="pending", limit=30):
        async with self.sessions() as s:
            q = select(Submission).where(Submission.status == status).order_by(Submission.id).limit(limit)
            rows = list((await s.scalars(q)).all())
            return [(r, await s.get(Task, r.task_id)) for r in rows]

    async def review_submission(self, admin_id: int, submission_id: int, approve: bool, note: str = "") -> int:
        async with self.sessions.begin() as s:
            row = await s.scalar(select(Submission).where(Submission.id == submission_id).with_for_update())
            if not row or row.status != "pending":
                raise ValueError("Submission does not exist or is no longer pending.")
            task = await s.get(Task, row.task_id)
            row.status, row.reviewed_by, row.review_note = ("approved" if approve else "rejected"), admin_id, note[:1000]
            from datetime import datetime, timezone
            row.reviewed_at = datetime.now(timezone.utc)
            if approve:
                s.add(Transaction(user_id=row.user_id, amount=task.reward, currency=self.currency,
                                  kind="task_reward", idempotency_key=f"submission:{row.id}", reference=f"Approved task submission #{row.id}"))
                approved_count = await s.scalar(select(func.count(Submission.id)).where(Submission.task_id == task.id, Submission.status == "approved"))
                if approved_count >= task.max_submissions:
                    task.active = False
            self._audit(s, admin_id, "submission_approve" if approve else "submission_reject", "submission", str(row.id), note)
            return row.user_id

    async def create_task(self, admin_id: int, title: str, description: str, reward: Decimal, limit: int) -> int:
        if not title.strip() or len(title) > 160 or not description.strip() or len(description) > 4000 or not 1 <= limit <= 100000:
            raise ValueError("Title/description or submission limit is invalid.")
        async with self.sessions.begin() as s:
            task = Task(title=title.strip(), description=description.strip(), reward=reward, max_submissions=limit, created_by=admin_id)
            s.add(task)
            await s.flush()
            self._audit(s, admin_id, "task_create", "task", str(task.id), title.strip())
            return task.id

    async def edit_task(self, admin_id: int, task_id: int, title: str, description: str, reward: Decimal, limit: int):
        if not title.strip() or len(title) > 160 or not description.strip() or len(description) > 4000 or not 1 <= limit <= 100000:
            raise ValueError("Title/description or submission limit is invalid.")
        async with self.sessions.begin() as s:
            task = await s.get(Task, task_id)
            if not task:
                raise ValueError("Task not found.")
            task.title, task.description, task.reward, task.max_submissions = title.strip(), description.strip(), reward, limit
            self._audit(s, admin_id, "task_edit", "task", str(task_id), title.strip())

    async def deactivate_task(self, admin_id: int, task_id: int):
        async with self.sessions.begin() as s:
            task = await s.get(Task, task_id)
            if not task:
                raise ValueError("Task not found.")
            task.active = False
            self._audit(s, admin_id, "task_deactivate", "task", str(task_id), "")

    async def create_deposit(self, user_id: int, method: str, amount: Decimal, reference: str) -> int:
        if not reference.strip() or len(reference) > 256:
            raise ValueError("Provide a payment reference or proof description (max 256 characters).")
        async with self.sessions.begin() as s:
            self._check_active(await s.get(User, user_id))
            row = Deposit(user_id=user_id, method=method, amount=amount, payment_reference=reference.strip())
            s.add(row); await s.flush(); return row.id

    async def create_withdrawal(self, user_id: int, method: str, amount: Decimal, account: str) -> int:
        if not account.strip() or len(account) > 1000:
            raise ValueError("Provide valid payout account details (max 1000 characters).")
        async with self.sessions.begin() as s:
            self._check_active(await s.get(User, user_id))
            balance = Decimal(await s.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(Transaction.user_id == user_id)))
            if balance < amount:
                raise ValueError("Insufficient available balance.")
            row = Withdrawal(user_id=user_id, method=method, amount=amount, account_details=account.strip())
            s.add(row); await s.flush()
            s.add(Transaction(user_id=user_id, amount=-amount, currency=self.currency, kind="withdrawal_hold",
                              idempotency_key=f"withdrawal:{row.id}:hold", reference=f"Withdrawal request #{row.id} reserved"))
            return row.id

    async def list_payments(self, model, status="pending", limit=30):
        async with self.sessions() as s:
            rows = list((await s.scalars(select(model).where(model.status == status).order_by(model.id).limit(limit))).all())
            return rows

    async def review_deposit(self, admin_id: int, deposit_id: int, approve: bool) -> int:
        async with self.sessions.begin() as s:
            row = await s.scalar(select(Deposit).where(Deposit.id == deposit_id).with_for_update())
            if not row or row.status != "pending": raise ValueError("Deposit not found or already reviewed.")
            row.status, row.reviewed_by = ("approved" if approve else "rejected"), admin_id
            from datetime import datetime, timezone
            row.reviewed_at = datetime.now(timezone.utc)
            if approve:
                s.add(Transaction(user_id=row.user_id, amount=row.amount, currency=self.currency, kind="deposit",
                                  idempotency_key=f"deposit:{row.id}", reference=f"Verified deposit #{row.id}"))
            self._audit(s, admin_id, "deposit_approve" if approve else "deposit_reject", "deposit", str(row.id), "")
            return row.user_id

    async def review_withdrawal(self, admin_id: int, withdrawal_id: int, approve: bool) -> int:
        async with self.sessions.begin() as s:
            row = await s.scalar(select(Withdrawal).where(Withdrawal.id == withdrawal_id).with_for_update())
            if not row or row.status != "pending": raise ValueError("Withdrawal not found or already reviewed.")
            row.status, row.reviewed_by = ("approved" if approve else "rejected"), admin_id
            from datetime import datetime, timezone
            row.reviewed_at = datetime.now(timezone.utc)
            if not approve:
                s.add(Transaction(user_id=row.user_id, amount=row.amount, currency=self.currency, kind="withdrawal_refund",
                                  idempotency_key=f"withdrawal:{row.id}:refund", reference=f"Rejected withdrawal #{row.id} refunded"))
            self._audit(s, admin_id, "withdrawal_approve" if approve else "withdrawal_reject", "withdrawal", str(row.id), "")
            return row.user_id

    async def history(self, user_id: int, limit=15):
        async with self.sessions() as s:
            return list((await s.scalars(select(Transaction).where(Transaction.user_id == user_id).order_by(Transaction.id.desc()).limit(limit))).all())

    async def referrals(self, user_id: int):
        async with self.sessions() as s:
            return await s.scalar(select(func.count(Referral.id)).where(Referral.referrer_user_id == user_id))

    async def dashboard(self):
        async with self.sessions() as s:
            total = await s.scalar(select(func.count(User.telegram_id)))
            suspended = await s.scalar(select(func.count(User.telegram_id)).where(User.suspended.is_(True)))
            active = total - suspended
            pending_submissions = await s.scalar(select(func.count(Submission.id)).where(Submission.status == "pending"))
            pending_deposits = await s.scalar(select(func.count(Deposit.id)).where(Deposit.status == "pending"))
            pending_withdrawals = await s.scalar(select(func.count(Withdrawal.id)).where(Withdrawal.status == "pending"))
            return total, active, suspended, pending_submissions, pending_deposits, pending_withdrawals

    async def users(self, limit=30):
        async with self.sessions() as s:
            return list((await s.scalars(select(User).order_by(User.created_at.desc()).limit(limit))).all())

    async def suspend(self, admin_id: int, target_id: int, suspended: bool):
        async with self.sessions.begin() as s:
            user = await s.get(User, target_id)
            if not user: raise ValueError("User not found.")
            role = await s.get(Role, user.role_id)
            if role.name == "super_admin": raise ValueError("The designated owner cannot be suspended.")
            user.suspended = suspended
            self._audit(s, admin_id, "user_suspend" if suspended else "user_unsuspend", "user", str(target_id), "")

    async def change_admin(self, owner_id: int, target_id: int, promote: bool):
        async with self.sessions.begin() as s:
            target = await s.get(User, target_id)
            if not target: raise ValueError("User must start the bot before being granted admin access.")
            owner = await s.get(User, owner_id)
            if not owner or (await s.get(Role, owner.role_id)).name != "super_admin": raise ValueError("Owner authorization required.")
            target.role_id = (await s.scalar(select(Role).where(Role.name == ("admin" if promote else "user")))).id
            self._audit(s, owner_id, "admin_add" if promote else "admin_remove", "user", str(target_id), "")

    async def audit_logs(self, limit=20):
        async with self.sessions() as s:
            return list((await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id.desc()).limit(limit))).all())

    @staticmethod
    def _check_active(user):
        if not user or user.suspended: raise ValueError("Your account is unavailable or suspended.")

    @staticmethod
    def _audit(session, admin_id, action, entity_type, entity_id, details):
        session.add(AdminAuditLog(admin_user_id=admin_id, action=action, entity_type=entity_type, entity_id=entity_id, details=(details or "")[:2000]))
