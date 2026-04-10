from aiogram import Router

from handlers.callbacks import router as callbacks_router
from handlers.channel_updates import router as channel_updates_router
from handlers.commands import router as commands_router


def setup_routers() -> Router:
    root = Router()
    root.include_router(commands_router)
    root.include_router(channel_updates_router)
    root.include_router(callbacks_router)
    return root
