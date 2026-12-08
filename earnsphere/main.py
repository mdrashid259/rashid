from __future__ import annotations

import logging
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from telegram.ext import Application
from .bot import BotCommands, install_handlers
from .config import load_settings
from .models import Base
from .service import Marketplace

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main():
    settings = load_settings()
    logging.getLogger().setLevel(settings.log_level)
    engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    market = Marketplace(sessions, settings.ledger_currency)

    async def post_init(app: Application):
        await market.ensure_owner(settings.owner_telegram_id)
        app.bot_data["db_engine"] = engine
        logging.info("EarnSphere bot started; token and database credentials are not logged.")

    async def post_shutdown(app: Application):
        await engine.dispose()

    app = Application.builder().token(settings.token).post_init(post_init).post_shutdown(post_shutdown).build()
    install_handlers(app, BotCommands(market, sessions, settings.owner_telegram_id, settings.ledger_currency))
    app.run_polling(allowed_updates=["message"], drop_pending_updates=False)


if __name__ == "__main__":
    main()
