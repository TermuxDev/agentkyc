from typing import Dict
import unicodedata
import re

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurTypeCNI:
    """
    Vérifie si le document OCR est une CNI ivoirienne valide.
    """

    def __init__(self):
        self.logger = configurer_logs(
            'ValidateurTypeCNI',
            config.DOSSIER_LOGS
        )

        self.POIDS_MOTS_CLES = {
            "CARTE": 1,
            "IDENTITE": 2,
            "REPUBLIQUE": 1,
            "COTE": 1,
            "IVOIRE": 1,
            "NNI": 3,
            "NATIONALITE": 2,
            "SEXE": 2,
            "DATE DE NAISSANCE": 3,
            "LIEU DE NAISSANCE": 2
        }

        self.SEUIL_ACCEPTATION = 4

    # ----------------------------------------------------------
    # NORMALISATION OCR
    # ----------------------------------------------------------
    def normaliser(self, texte: str) -> str:
        if not texte:
            return ""

        texte = texte.upper()

        # suppression accents
        texte = unicodedata.normalize('NFD', texte)
        texte = ''.join(
            c for c in texte
            if unicodedata.category(c) != 'Mn'
        )

        # nettoyage espaces multiples
        texte = re.sub(r'\s+', ' ', texte).strip()

        return texte

    # ----------------------------------------------------------
    # VERIFICATION TYPE
    # ----------------------------------------------------------
    def verifier_type(self, texte_ocr: str) -> Dict:

        resultats = {
            "valide": False,
            "confiance": 0.0,
            "score": 0,
            "erreurs": [],
            "details": {}
        }

        if not texte_ocr or not isinstance(texte_ocr, str):
            resultats["erreurs"].append(
                "Aucun texte OCR valide détecté"
            )
            return resultats

        texte = self.normaliser(texte_ocr)

        score = 0
        mots_trouves = []

        # scoring pondéré
        for mot, poids in self.POIDS_MOTS_CLES.items():
            if mot in texte:
                score += poids
                mots_trouves.append(mot)

        score_max = sum(self.POIDS_MOTS_CLES.values())

        # éviter division par zéro (sécurité)
        confiance = round((score / score_max) * 100, 1) if score_max else 0.0

        # remplissage résultat
        resultats["score"] = score
        resultats["confiance"] = confiance
        resultats["details"] = {
            "score": score,
            "score_max": score_max,
            "mots_detectes": mots_trouves
        }

        # décision
        if score >= self.SEUIL_ACCEPTATION:
            resultats["valide"] = True
        else:
            resultats["valide"] = False
            resultats["erreurs"].append(
                "Document non reconnu comme une CNI ivoirienne"
            )

            self.logger.warning(
                "Type CNI rejeté | score=%s | confiance=%s | mots=%s",
                score,
                confiance,
                mots_trouves
            )

        return resultats