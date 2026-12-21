import logging
import time

from .config import Settings
from .service import Service


def main():
    config = Settings()
    config.validate()
    service = Service(config)
    service.store.initialize()
    logger = logging.getLogger("dellivery.worker")
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            service.recover_dispatches()
            service.execute_writes()
            service.process_due()
            service.poll()
        except Exception as error:
            logger.error("Worker iteration failed (%s)", type(error).__name__)
        time.sleep(1)


if __name__ == "__main__":
    main()
