"""
Validateur de cohérence inter-faces (recto ↔ verso)
Vérifie la concordance des données entre les deux faces de la carte
"""

import re
from typing import Dict
from difflib import SequenceMatcher


class ValidateurCoherenceInterFaces:
    """
    Valide la cohérence entre recto et verso d'une CNI.
    
    Notamment :
    - NNI identique
    - Dates compatibles
    - Noms/prénoms similaires
    - Contextes globaux cohérents
    """
    
    def __init__(self):
        self.logger = None
    
    def valider_coherence_recto_verso(
        self,
        recto_resultats: Dict,
        verso_resultats: Dict,
        recto_ocr: Dict = None,
        verso_ocr: Dict = None
    ) -> Dict:
        """
        Compare les résultats recto et verso.
        
        Args:
            recto_resultats: Résultat de validation du recto
            verso_resultats: Résultat de validation du verso
            recto_ocr: Données OCR extraites du recto
            verso_ocr: Données OCR extraites du verso
        
        Returns:
            Dict avec clés:
                - valide: bool
                - confiance: 0-100
                - erreurs: list
                - avertissements: list
                - details_coherence: dict
                - score_similarite: float
        """
        resultats = {
            'valide': True,
            'confiance': 100,
            'erreurs': [],
            'avertissements': [],
            'details_coherence': {},
            'score_similarite': 0.0
        }
        
        # Si l'un des côtés est rejeté, incohérence majeure
        if (recto_resultats.get('statut_global') == 'REJETÉ' or
            verso_resultats.get('statut_global') == 'REJETÉ'):
            resultats['erreurs'].append(
                "L'un des côtés (recto/verso) a été rejeté — document invalide"
            )
            resultats['valide'] = False
            resultats['confiance'] = 0
            return resultats
        
        # Comparaison des scores
        score_recto = recto_resultats.get('score_acceptation', 0)
        score_verso = verso_resultats.get('score_acceptation', 0)
        
        if abs(score_recto - score_verso) > 40:
            resultats['avertissements'].append(
                f"Écart de qualité important entre recto ({score_recto:.1f}%) "
                f"et verso ({score_verso:.1f}%)"
            )
        
        resultats['details_coherence']['score_recto'] = score_recto
        resultats['details_coherence']['score_verso'] = score_verso
        resultats['details_coherence']['ecart_score'] = abs(score_recto - score_verso)
        
        # Comparaison OCR si disponible
        similarite = self._comparer_donnees_ocr(recto_ocr, verso_ocr, resultats)
        resultats['score_similarite'] = similarite
        
        # Score de confiance global
        score_moyen = (score_recto + score_verso) / 2
        resultats['confiance'] = round(score_moyen, 1)
        
        return resultats
    
    def _comparer_donnees_ocr(
        self,
        recto_ocr: Dict = None,
        verso_ocr: Dict = None,
        resultats: Dict = None
    ) -> float:
        """
        Compare les données OCR recto/verso.
        Retourne un score de similarité (0-100).
        """
        if resultats is None:
            resultats = {}
        
        if not recto_ocr or not verso_ocr:
            return 0.0
        
        resultats['details_coherence']['ocr_recto_present'] = bool(recto_ocr)
        resultats['details_coherence']['ocr_verso_present'] = bool(verso_ocr)
        
        scores = []
        
        # NNI — DOIT être identique
        nni_recto = self._normaliser_nni(recto_ocr.get('nni', ''))
        nni_verso = self._normaliser_nni(verso_ocr.get('nni', ''))
        
        if nni_recto and nni_verso:
            if nni_recto == nni_verso:
                scores.append(100)
                resultats['details_coherence']['nni_match'] = True
            else:
                resultats['erreurs'].append(
                    f"NNI incohérent : recto '{nni_recto}' vs verso '{nni_verso}'"
                )
                resultats['valide'] = False
                scores.append(0)
                resultats['details_coherence']['nni_match'] = False
        
        # Dates — doivent être cohérentes
        dates_recto = [
            recto_ocr.get('date_naissance', ''),
            recto_ocr.get('date_expiration', '')
        ]
        dates_verso = [
            verso_ocr.get('date_naissance', ''),
            verso_ocr.get('date_expiration', '')
        ]
        
        for i, (d_recto, d_verso) in enumerate(zip(dates_recto, dates_verso)):
            if d_recto and d_verso:
                if d_recto == d_verso:
                    scores.append(100)
                else:
                    scores.append(30)  # Légère incohérence, pas bloquant
                    resultats['avertissements'].append(
                        f"Date incohérente (champ {i}): recto '{d_recto}' vs verso '{d_verso}'"
                    )
        
        # Noms/prénoms — similarité textuelle (OCR peut avoir des erreurs)
        nom_recto = (recto_ocr.get('nom') or '').upper()
        nom_verso = (verso_ocr.get('nom') or '').upper()
        
        if nom_recto and nom_verso:
            sim = SequenceMatcher(None, nom_recto, nom_verso).ratio()
            if sim >= 0.85:
                scores.append(100)
                resultats['details_coherence']['nom_match'] = True
            elif sim >= 0.70:
                scores.append(70)
                resultats['avertissements'].append(
                    f"Nom partiellement similaire: '{nom_recto}' vs '{nom_verso}' (sim={sim:.0%})"
                )
                resultats['details_coherence']['nom_match'] = 'partial'
            else:
                scores.append(30)
                resultats['avertissements'].append(
                    f"Nom très différent: '{nom_recto}' vs '{nom_verso}' (sim={sim:.0%})"
                )
                resultats['details_coherence']['nom_match'] = False
        
        # Score de similarité moyen
        score_moyen = (sum(scores) / len(scores)) if scores else 0.0
        resultats['details_coherence']['score_similarite_ocr'] = score_moyen
        
        return score_moyen
    
    @staticmethod
    def _normaliser_nni(nni_brut: str) -> str:
        """Normalise le NNI pour comparaison."""
        if not nni_brut:
            return ''
        nni = re.sub(r'[\s\-]', '', str(nni_brut)).upper()
        nni = re.sub(r'^C[lL1]', 'CI', nni)
        return nni
