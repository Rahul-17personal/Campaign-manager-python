import asyncio
import logging
from app.config import settings
from app.db import init_db
from app.cadence_worker import serve_worker

def main():
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    init_db()
    asyncio.run(serve_worker())

if __name__ == "__main__":
    main()
