from __future__ import annotations

import logging
from decimal import Decimal
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from sqlalchemy import select
from .models import Base, Deposit, Role, User, Withdrawal
from .service import Marketplace, normalize_method, parse_amount

log = logging.getLogger(__name__)


async def guarded(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await context.application.bot_data["market"].handle(update, context)
    except ValueError as exc:
        await update.effective_message.reply_text(str(exc))
    except Exception:
        log.exception("Unhandled bot handler error")
        if update.effective_message:
            await update.effective_message.reply_text("An internal error occurred. Your request was not confirmed; contact support if needed.")


class BotCommands:
    def __init__(self, market: Marketplace, sessions, owner_id: int, currency: str):
        self.market, self.sessions, self.owner_id, self.currency = market, sessions, owner_id, currency

    async def _admin(self, user_id: int) -> tuple[bool, bool]:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            if not user or user.suspended: return False, False
            role = await s.get(Role, user.role_id)
            return role.name in {"admin", "super_admin"}, role.name == "super_admin"

    async def handle(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg, tg = update.effective_message, update.effective_user
        if not msg or not tg: return
        command = msg.text.split()[0].split("@")[0].lower() if msg.text else ""
        args = context.args
        if command == "/start":
            ref = int(args[0]) if args and args[0].isdigit() else None
            user, created = await self.market.register(tg, ref)
            greeting = "স্বাগতম!" if user.language == "bn" else "Welcome!"
            await msg.reply_text(f"{greeting} EarnSphere Global\nRegistration: {'complete' if created else 'already active'}\n\n/start /dashboard /tasks /help /language")
        else:
            user = await self.market.get_user(tg.id)
            if not user:
                await msg.reply_text("Please use /start first."); return
            if user.suspended and command not in {"/help"}:
                await msg.reply_text("Your account is suspended. Contact support."); return
            await self.dispatch(command, args, msg, tg.id, context)

    async def dispatch(self, cmd, a, msg, uid, context):
        if cmd in {"/help", "/start"}:
            await msg.reply_text("User: /dashboard, /profile, /tasks, /task ID, /submit ID proof-text, /status, /balance, /history, /withdraw METHOD AMOUNT ACCOUNT, /deposit METHOD AMOUNT PAYMENT-REFERENCE, /referrals, /language bn|en\nPayment methods: bkash nagad rocket bank_transfer paypal payoneer wise usdt. Deposits are credited only after manual verification; withdrawals are reviewed and paid manually. Support: contact the bot owner.")
        elif cmd in {"/dashboard", "/profile"}:
            u = await self.market.get_user(uid); bal = await self.market.balance(uid)
            await msg.reply_text(f"EarnSphere Global — {u.first_name}\nTelegram ID: {uid}\nLanguage: {u.language}\nAvailable balance: {bal} {self.currency}\nUse /tasks to browse tasks.")
        elif cmd == "/language":
            if len(a) != 1 or a[0] not in {"bn", "en"}: raise ValueError("Usage: /language bn or /language en")
            await self.market.set_language(uid, a[0]); await msg.reply_text("Language updated.")
        elif cmd == "/tasks":
            rows = await self.market.tasks()
            if not rows: await msg.reply_text("No active tasks right now."); return
            await msg.reply_text("Available tasks:\n" + "\n".join(f"#{x.id} {x.title} — {x.reward} {self.currency} (/task {x.id})" for x in rows))
        elif cmd == "/task":
            if len(a) != 1 or not a[0].isdigit(): raise ValueError("Usage: /task ID")
            t = await self.market.task(int(a[0]))
            if not t or not t.active: raise ValueError("Task unavailable.")
            await msg.reply_text(f"Task #{t.id}: {t.title}\nReward: {t.reward} {self.currency}\n\n{t.description}\n\nSubmit proof: /submit {t.id} your-proof")
        elif cmd == "/submit":
            if len(a) < 2 or not a[0].isdigit(): raise ValueError("Usage: /submit TASK_ID proof text")
            sid = await self.market.submit(uid, int(a[0]), " ".join(a[1:]))
            await msg.reply_text(f"Submission #{sid} received. Reward is pending until admin review.")
        elif cmd == "/status":
            rows = await self.market.history(uid)
            await msg.reply_text(f"Your recent credited/debited ledger entries: {len(rows)}. Use /history for details. Task submissions are reviewed by admins.")
        elif cmd == "/balance":
            await msg.reply_text(f"Available balance: {await self.market.balance(uid)} {self.currency}")
        elif cmd == "/history":
            rows = await self.market.history(uid)
            await msg.reply_text("Ledger (newest first):\n" + ("\n".join(f"#{r.id} {r.created_at:%Y-%m-%d} {r.kind}: {r.amount:+} {r.currency} — {r.reference}" for r in rows) if rows else "No transactions yet."))
        elif cmd == "/withdraw":
            if len(a) < 3: raise ValueError("Usage: /withdraw METHOD AMOUNT ACCOUNT_DETAILS")
            method, amount = normalize_method(a[0]), parse_amount(a[1])
            wid = await self.market.create_withdrawal(uid, method, amount, " ".join(a[2:]))
            await msg.reply_text(f"Withdrawal request #{wid} submitted. The amount is reserved from your available balance pending manual review/payment.")
        elif cmd == "/deposit":
            if len(a) < 3: raise ValueError("Usage: /deposit METHOD AMOUNT PAYMENT_REFERENCE")
            method, amount = normalize_method(a[0]), parse_amount(a[1])
            did = await self.market.create_deposit(uid, method, amount, " ".join(a[2:]))
            await msg.reply_text(f"Deposit request #{did} submitted. It is NOT credited until an admin manually verifies payment.")
        elif cmd == "/referrals":
            me = await context.bot.get_me()
            await msg.reply_text(f"Registered referrals: {await self.market.referrals(uid)}\nYour invite link: https://t.me/{me.username}?start={uid}\nReferral tracking only; no referral bonus is configured.")
        elif cmd == "/admin":
            is_admin, is_owner = await self._admin(uid)
            if not is_admin: raise ValueError("Admin permission required.")
            stats = await self.market.dashboard()
            await msg.reply_text(f"Admin dashboard\nUsers: {stats[0]} (active {stats[1]}, suspended {stats[2]})\nPending submissions: {stats[3]}\nPending deposits: {stats[4]}\nPending withdrawals: {stats[5]}\n\n/task_create title|description|reward|limit\n/task_edit id|title|description|reward|limit\n/task_deactivate ID\n/submissions /deposits /withdrawals\n/approve ID | /reject ID reason\n/deposit_approve ID | /deposit_reject ID\n/withdraw_approve ID | /withdraw_reject ID\n/users /suspend USER_ID /unsuspend USER_ID /ledger /audit" + ("\n/admin_add USER_ID /admin_remove USER_ID" if is_owner else ""))
        elif cmd in {"/task_create", "/task_edit"}:
            await self.require_admin(uid)
            text = msg.text.partition(" ")[2]
            parts = [p.strip() for p in text.split("|")]
            editing = cmd == "/task_edit"
            expected = 5 if editing else 4
            if len(parts) != expected: raise ValueError("Usage: /task_create title|description|reward|limit OR /task_edit ID|title|description|reward|limit")
            if editing:
                if not parts[0].isdigit(): raise ValueError("Task ID must be numeric.")
                task_id = int(parts[0]); title, desc, reward, limit = parts[1:]
            else: title, desc, reward, limit = parts
            if not limit.isdigit(): raise ValueError("Limit must be a whole number.")
            if editing: await self.market.edit_task(uid, task_id, title, desc, parse_amount(reward), int(limit)); await msg.reply_text(f"Task #{task_id} updated.")
            else: tid = await self.market.create_task(uid, title, desc, parse_amount(reward), int(limit)); await msg.reply_text(f"Task #{tid} created.")
        elif cmd == "/task_deactivate":
            await self.require_admin(uid); self._id(a); await self.market.deactivate_task(uid, int(a[0])); await msg.reply_text("Task deactivated.")
        elif cmd in {"/submissions", "/deposits", "/withdrawals"}:
            await self.require_admin(uid)
            if cmd == "/submissions":
                rows = await self.market.list_submissions()
                text = "Pending submissions:\n" + ("\n".join(f"#{r.id} user {r.user_id}, task {task.id if task else '?'} ({task.title if task else 'missing'}): {r.proof[:500]}" for r, task in rows) if rows else "None")
            else:
                model = Deposit if cmd == "/deposits" else Withdrawal
                rows = await self.market.list_payments(model)
                text = "Pending " + cmd[1:] + ":\n" + ("\n".join(f"#{r.id} user {r.user_id} {r.method} {r.amount} {self.currency} — {(r.payment_reference if isinstance(r, Deposit) else r.account_details)[:300]}" for r in rows) if rows else "None")
            await msg.reply_text(text)
        elif cmd in {"/approve", "/reject"}:
            await self.require_admin(uid); self._id(a)
            note = " ".join(a[1:]) if len(a) > 1 else ""
            user_id = await self.market.review_submission(uid, int(a[0]), cmd == "/approve", note)
            await msg.reply_text("Submission reviewed.")
            await self.notify(context, user_id, f"Your submission #{a[0]} was {'approved; reward credited to your ledger' if cmd == '/approve' else 'rejected'}. {note}")
        elif cmd in {"/deposit_approve", "/deposit_reject"}:
            await self.require_admin(uid); self._id(a)
            user_id = await self.market.review_deposit(uid, int(a[0]), cmd == "/deposit_approve")
            await msg.reply_text("Deposit reviewed. Credit was recorded only if approved after verification.")
            await self.notify(context, user_id, f"Your deposit request #{a[0]} was {'approved after verification and credited' if cmd == '/deposit_approve' else 'rejected'}.")
        elif cmd in {"/withdraw_approve", "/withdraw_reject"}:
            await self.require_admin(uid); self._id(a)
            user_id = await self.market.review_withdrawal(uid, int(a[0]), cmd == "/withdraw_approve")
            await msg.reply_text("Withdrawal reviewed. Confirm actual external payout separately; approval does not send money.")
            await self.notify(context, user_id, f"Your withdrawal request #{a[0]} was {'approved for manual payout' if cmd == '/withdraw_approve' else 'rejected and the reserved amount refunded to your ledger'}.")
        elif cmd == "/users":
            await self.require_admin(uid); rows = await self.market.users()
            await msg.reply_text("Recent users:\n" + ("\n".join(f"{u.telegram_id} @{u.username or '-'} {'SUSPENDED' if u.suspended else 'active'}" for u in rows) or "None"))
        elif cmd in {"/suspend", "/unsuspend"}:
            await self.require_admin(uid); self._id(a)
            await self.market.suspend(uid, int(a[0]), cmd == "/suspend"); await msg.reply_text("User status updated.")
        elif cmd in {"/admin_add", "/admin_remove"}:
            await self.require_owner(uid); self._id(a)
            await self.market.change_admin(uid, int(a[0]), cmd == "/admin_add"); await msg.reply_text("Admin permissions updated.")
        elif cmd == "/ledger":
            await self.require_admin(uid); rows = await self.market.history_all() if hasattr(self.market, "history_all") else []
            await msg.reply_text("Use database reporting for full ledger. This view is not yet available.")
        elif cmd == "/audit":
            await self.require_admin(uid); rows = await self.market.audit_logs()
            await msg.reply_text("Recent admin audit log:\n" + ("\n".join(f"#{r.id} admin {r.admin_user_id} {r.action} {r.entity_type}={r.entity_id} {r.details[:120]}" for r in rows) if rows else "No audit events."))
        elif cmd == "/health":
            await self.require_admin(uid)
            async with self.sessions() as s: await s.execute(select(1))
            await msg.reply_text("OK: PostgreSQL connection is responding.")
        else:
            await msg.reply_text("Unknown command. Use /help.")

    async def require_admin(self, uid):
        if not (await self._admin(uid))[0]: raise ValueError("Admin permission required.")

    async def require_owner(self, uid):
        if uid != self.owner_id or not (await self._admin(uid))[1]: raise ValueError("Designated owner permission required.")

    @staticmethod
    def _id(args):
        if not args or not args[0].isdigit(): raise ValueError("Provide a numeric ID.")

    @staticmethod
    async def notify(context, user_id, text):
        try: await context.bot.send_message(chat_id=user_id, text=text[:4000])
        except Exception: log.info("Could not send user notification; user_id=%s", user_id)


def install_handlers(app: Application, commands: BotCommands):
    app.bot_data["market"] = commands
    names = ["start", "help", "dashboard", "profile", "language", "tasks", "task", "submit", "status", "balance", "history", "withdraw", "deposit", "referrals", "admin", "task_create", "task_edit", "task_deactivate", "submissions", "deposits", "withdrawals", "approve", "reject", "deposit_approve", "deposit_reject", "withdraw_approve", "withdraw_reject", "users", "suspend", "unsuspend", "admin_add", "admin_remove", "ledger", "audit", "health"]
    for name in names:
        app.add_handler(CommandHandler(name, guarded))
