import logging
import os
from pathlib import Path


def configurer_logs(nom: str, dossier_logs: str) -> logging.Logger:
    Path(dossier_logs).mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(nom)
    if not logger.handlers:
        logger.setLevel(logging.DEBUG)

        fh = logging.FileHandler(os.path.join(dossier_logs, f'{nom}.log'), encoding='utf-8')
        fh.setLevel(logging.DEBUG)

        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)

        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        fh.setFormatter(formatter)
        ch.setFormatter(formatter)

        logger.addHandler(fh)
        logger.addHandler(ch)

    return logger
