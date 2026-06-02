import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    DOSSIER_LOGS = os.environ.get('KYC_DOSSIER_LOGS', str(BASE_DIR / 'logs'))
    DOSSIER_UPLOADS = os.environ.get('KYC_DOSSIER_UPLOADS', str(BASE_DIR / 'uploads'))


config = Config()
