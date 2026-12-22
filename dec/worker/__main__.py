"""Independent worker process. Uses leased jobs and persistent shared storage."""

import logging
import time

from dec.core.config import Settings
from dec.repositories.store import Store
from dec.services.service import Service


def main():
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    db = Store(settings.database)
    db.initialize()
    service = Service(db, settings)
    while True:
        try:
            if not service.work_once():
                time.sleep(0.8)
        except Exception:
            logging.getLogger(__name__).exception("worker_iteration_failed")
            time.sleep(2)


if __name__ == "__main__":
    main()
