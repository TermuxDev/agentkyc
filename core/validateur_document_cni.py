"""
Validateur consolidé de documents CNI ivoirienne
Orchestre les quatre validateurs et fournit un rapport global
"""

import cv2
from typing import Dict

from core.validateur_structure_cni import ValidateurStructureCNI
from core.validateur_qualite_acquisition import ValidateurQualiteAcquisition
from core.validateur_integrite_visuelle import ValidateurIntegriteVisuelle
from core.validateur_coherence_textuelle import ValidateurCoherenceTextuelle
from core.validateur_type_cni import ValidateurTypeCNI

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurDocumentCNI:
    """
    Validateur complet de document CNI ivoirienne.
    """

    POIDS = {
        'structure_document':  0.25,
        'qualite_acquisition': 0.25,
        'integrite_visuelle':  0.20,
        'coherence_textuelle': 0.15,
        'type_document': 0.15,
    }

    def __init__(self):
        self.logger = configurer_logs('ValidateurCNI', config.DOSSIER_LOGS)

        self.validateur_structure    = ValidateurStructureCNI()
        self.validateur_type         = ValidateurTypeCNI()
        self.validateur_qualite      = ValidateurQualiteAcquisition()
        self.validateur_authenticite = ValidateurIntegriteVisuelle()
        self.validateur_texte        = ValidateurCoherenceTextuelle()

        self.logger.info("ValidateurDocumentCNI initialisé")

    # ----------------------------------------------------------

    def valider_document_complet(self, chemin_image: str, donnees_ocr: Dict = None) -> Dict:
        resultats = self._init_resultats()

        try:
            image = cv2.imread(chemin_image)
            if image is None:
                resultats['erreurs_globales'].append(
                    f"Impossible de charger l'image: {chemin_image}"
                )
                return resultats
        except Exception as e:
            resultats['erreurs_globales'].append(f"Erreur chargement: {e}")
            return resultats

        return self._valider_avec_image(image, donnees_ocr)

    def valider_document_complet_from_frame(self, image, donnees_ocr: Dict = None) -> Dict:
        return self._valider_avec_image(image, donnees_ocr)

    # ----------------------------------------------------------

    def _init_resultats(self) -> Dict:
        return {
            'valide': False,
            'statut_global': 'REJETÉ',
            'score_acceptation': 0.0,
            'validateurs': {},
            'erreurs_globales': [],
            'avertissements_globaux': [],
            'nb_avertissements': 0
        }

    # ----------------------------------------------------------

    def _valider_avec_image(self, image, donnees_ocr: Dict = None) -> Dict:

        resultats = self._init_resultats()

        # =========================
        # 0. STRUCTURE
        # =========================
        self.logger.info("Étape 0 — structure")
        r_struct = self.validateur_structure.verifier_structure(image)

        resultats['validateurs']['structure_document'] = r_struct
        resultats['erreurs_globales'].extend(r_struct.get('erreurs', []))
        resultats['avertissements_globaux'].extend(r_struct.get('avertissements', []))

        if not r_struct['valide']:
            resultats['score_acceptation'] = round(r_struct.get('confiance', 0), 1)
            resultats['statut_global'] = 'REJETÉ'
            return resultats

        # =========================
        # 0.5 TYPE DOCUMENT (SAFE)
        # =========================
        r_type = {"valide": True, "confiance": 100, "erreurs": []}

        if donnees_ocr:
            texte_complet = " ".join(
                v.strip()
                for v in [
                    donnees_ocr.get("nom", ""),
                    donnees_ocr.get("prenoms", ""),
                    donnees_ocr.get("nni", ""),
                    donnees_ocr.get("lieu_naissance", "")
                ]
                if v and v.strip()
            )

            if not texte_complet and isinstance(donnees_ocr.get("raw_text"), str):
                texte_complet = donnees_ocr.get("raw_text", "")

            texte_complet = self.validateur_type.normaliser(texte_complet)
            r_type = self.validateur_type.verifier_type(texte_complet)

        resultats['validateurs']['type_document'] = r_type

        if not r_type['valide']:
            resultats['erreurs_globales'].extend(r_type.get('erreurs', []))
            resultats['score_acceptation'] = r_type.get('confiance', 0)
            resultats['statut_global'] = 'REJETÉ'
            return resultats

        # =========================
        # 1. QUALITÉ
        # =========================
        self.logger.info("Étape 1 — qualité")
        r_qualite = self.validateur_qualite.valider_image_complete(image)

        resultats['validateurs']['qualite_acquisition'] = r_qualite
        resultats['erreurs_globales'].extend(r_qualite.get('erreurs', []))
        resultats['avertissements_globaux'].extend(r_qualite.get('avertissements', []))

        # =========================
        # 2. INTÉGRITÉ VISUELLE
        # =========================
        self.logger.info("Étape 2 — intégrité")
        r_auth = self.validateur_authenticite.valider_authenticite(image)

        resultats['validateurs']['integrite_visuelle'] = r_auth
        resultats['erreurs_globales'].extend(r_auth.get('erreurs', []))
        resultats['avertissements_globaux'].extend(r_auth.get('avertissements', []))

        # =========================
        # 3. COHÉRENCE OCR
        # =========================
        if donnees_ocr:
            self.logger.info("Étape 3 — cohérence OCR")
            r_texte = self.validateur_texte.valider_coherence_donnees(donnees_ocr)

            resultats['validateurs']['coherence_textuelle'] = r_texte
            resultats['erreurs_globales'].extend(r_texte.get('erreurs', []))
            resultats['avertissements_globaux'].extend(r_texte.get('avertissements', []))
        else:
            resultats['avertissements_globaux'].append(
                "OCR absent — cohérence non vérifiée"
            )

        # =========================
        # SCORE
        # =========================
        score_total, poids_total = 0.0, 0.0

        for cle, v in resultats['validateurs'].items():
            p = self.POIDS.get(cle, 0.15)
            score_total += p * (v.get("confiance", 0) / 100)
            poids_total += p

        resultats['score_acceptation'] = round(
            (score_total / poids_total) * 100, 1
        ) if poids_total else 0.0

        # =========================
        # DÉCISION
        # =========================
        if not resultats['erreurs_globales']:
            resultats['valide'] = True
            resultats['statut_global'] = 'ACCEPTÉ'

        elif resultats['score_acceptation'] >= 60:
            resultats['valide'] = True
            resultats['statut_global'] = 'ACCEPTÉ_AVEC_RÉSERVES'

        else:
            resultats['valide'] = False
            resultats['statut_global'] = 'REJETÉ'

        self.logger.info(
            "Résultat: %s | score=%.1f",
            resultats['statut_global'],
            resultats['score_acceptation']
        )

        return resultats


# =========================
# HELPERS
# =========================

def _erreurs_non_bloquantes(erreurs: list) -> bool:
    bloquantes = ['moiré', 'retouche', 'superposition', 'falsif', 'tramé']
    return not any(any(b in e.lower() for b in bloquantes) for e in erreurs)