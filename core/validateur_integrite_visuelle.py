"""
Module de validation de l'intégrité visuelle du document CNI.
Calibré pour la réalité terrain : CNI plastifiées, photos de photos légitimes,
documents usés, reflets naturels, numérisations imprimées.
"""

import cv2
import numpy as np
from typing import Dict
from scipy import ndimage

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurIntegriteVisuelle:
    """Valide l'intégrité visuelle (AUTHENTICITÉ) avec tolérance terrain"""

    def __init__(self):
        self.logger = configurer_logs('ValidateurIntegriteVisuelle', config.DOSSIER_LOGS)

        # --- Moiré : basé sur les PICS périodiques structurés (spectre FFT) ---
        # Un téléphone produit un spectre diffus → score_periodicite faible
        # Un écran / trame offset produit un peigne de fréquences → score élevé
        # Seuil WARNING : score_periodicite > 0.35
        # Seuil ERREUR  : score_periodicite > 0.65 ET nb_pics_dominants >= 4
        self.SEUIL_MOIRE_WARNING  = 0.35
        self.SEUIL_MOIRE_ERREUR   = 0.65
        self.NB_PICS_MIN_ERREUR   = 4       # au moins 4 pics structurés pour bloquer

        # --- Retouche numérique ---
        # Canny + morpho : ratio de pixels actifs sur l'image
        # CNI usée / photo mobile → ratio naturellement jusqu'à ~0.45
        # Falsification (copier-coller, zones lissées) → ratio > 0.60
        self.SEUIL_RETOUCHE_WARNING = 0.45
        self.SEUIL_RETOUCHE_ERREUR  = 0.60

        # Homogénéité et bordures : avertissement uniquement
        self.SEUIL_HOMOGENEITE      = 20
        self.SEUIL_CONTINUITE_BORDS = 50

    # ------------------------------------------------------------------ #
    # Point d'entrée                                                       #
    # ------------------------------------------------------------------ #

    def valider_authenticite(self, image: np.ndarray) -> Dict:
        resultats = {
            'valide': True,
            'erreurs': [],
            'avertissements': [],
            'details': {}
        }

        # 1 — Moiré (re-photo d'écran ou d'imprimé tramé)
        r_moire = self._detecter_moire_periodique(image)
        resultats['details']['moire'] = r_moire
        if r_moire['niveau'] == 'ERREUR':
            resultats['erreurs'].append(r_moire['message'])
            resultats['valide'] = False
        elif r_moire['niveau'] == 'WARNING':
            resultats['avertissements'].append(r_moire['message'])

        # 2 — Homogénéité texture (avertissement seulement)
        r_texture = self._analyser_homogeneite_texture(image)
        resultats['details']['texture'] = r_texture
        if not r_texture['valide']:
            resultats['avertissements'].append(r_texture['message'])

        # 3 — Retouche numérique
        r_retouche = self._detecter_retouche(image)
        resultats['details']['retouche'] = r_retouche
        if r_retouche['niveau'] == 'ERREUR':
            resultats['erreurs'].append(r_retouche['message'])
            resultats['valide'] = False
        elif r_retouche['niveau'] == 'WARNING':
            resultats['avertissements'].append(r_retouche['message'])

        # 4 — Discontinuités de bordures (avertissement seulement)
        r_bordures = self._analyser_discontinuites_bordures(image)
        resultats['details']['bordures'] = r_bordures
        if not r_bordures['valide']:
            resultats['avertissements'].append(r_bordures['message'])

        return resultats

    # ------------------------------------------------------------------ #
    # Moiré par pics périodiques structurés (FFT)                          #
    # ------------------------------------------------------------------ #

    def _detecter_moire_periodique(self, image: np.ndarray) -> Dict:
        """
        Détecte le moiré en mesurant la PÉRIODICITÉ des pics haute fréquence.

        Principe :
        - Photo téléphone légitime → spectre FFT diffus, décroissance régulière
        - Re-photo d'écran / document imprimé tramé → peigne de pics discrets
          régulièrement espacés (fréquence d'écran ≈ 72-300 dpi)

        Méthode :
        1. FFT 2D → magnitude log-normalisée
        2. Sur chaque anneau radial de fréquences, calculer le ratio
           max_dans_anneau / médiane_dans_anneau → mesure la proéminence d'un pic
        3. Compter les anneaux avec ratio > seuil (= pics anormaux)
        4. score_periodicite = proportion d'anneaux à pics / total anneaux analysés
        """
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        # Travailler sur la zone centrale (ignore les bords noirs/blancs)
        h, w = gris.shape
        roi = gris[h // 6: 5 * h // 6, w // 6: 5 * w // 6]

        # FFT + amplitude log
        fft = np.fft.fft2(roi.astype(np.float32))
        fft_shift = np.fft.fftshift(fft)
        magnitude = np.log(1.0 + np.abs(fft_shift))

        cy, cx = magnitude.shape[0] // 2, magnitude.shape[1] // 2

        # Analyse par anneaux radiaux (fréquences croissantes)
        r_max = min(cy, cx)
        # Ignorer les 5% inférieurs (DC, très basses fréq.) et les 10% supérieurs (bruit pur)
        r_debut = max(5, int(r_max * 0.05))
        r_fin   = int(r_max * 0.90)

        nb_anneaux_analyses  = 0
        nb_anneaux_avec_pics = 0
        nb_pics_dominants    = 0   # anneaux avec ratio > 3× la médiane (seuil fort)
        ratios               = []

        pas = max(2, (r_fin - r_debut) // 40)  # ~40 anneaux analysés
        y_idx, x_idx = np.mgrid[0:magnitude.shape[0], 0:magnitude.shape[1]]
        dist = np.sqrt((y_idx - cy) ** 2 + (x_idx - cx) ** 2)

        for r in range(r_debut, r_fin, pas):
            masque = (dist >= r) & (dist < r + pas)
            valeurs = magnitude[masque]
            if len(valeurs) < 6:
                continue

            mediane = float(np.median(valeurs))
            if mediane < 1e-6:
                continue

            max_val = float(np.max(valeurs))
            ratio   = max_val / mediane
            ratios.append(ratio)
            nb_anneaux_analyses += 1

            # Pic modéré (>2×) → compte pour le score
            if ratio > 2.0:
                nb_anneaux_avec_pics += 1
            # Pic dominant (>3×) → signature forte d'un tramage régulier
            if ratio > 3.0:
                nb_pics_dominants += 1

        if nb_anneaux_analyses == 0:
            return {
                'valide': True, 'niveau': 'OK', 'score_periodicite': 0.0,
                'nb_pics_dominants': 0, 'message': 'Analyse FFT insuffisante'
            }

        score = nb_anneaux_avec_pics / nb_anneaux_analyses
        ratio_moyen = float(np.mean(ratios)) if ratios else 1.0

        # Décision à 3 niveaux
        if score > self.SEUIL_MOIRE_ERREUR and nb_pics_dominants >= self.NB_PICS_MIN_ERREUR:
            niveau = 'ERREUR'
            msg = (
                f"Moiré structuré détecté (périodicité={score:.2f}, "
                f"pics={nb_pics_dominants}) — possible re-photo d'écran ou document scanné tramé"
            )
        elif score > self.SEUIL_MOIRE_WARNING:
            niveau = 'WARNING'
            msg = (
                f"Légère périodicité fréquentielle ({score:.2f}) — "
                f"reflet plastique ou compression JPEG agressive"
            )
        else:
            niveau = 'OK'
            msg = f"Spectre naturel (périodicité={score:.2f}) — photo directe"

        return {
            'valide': niveau != 'ERREUR',
            'niveau': niveau,
            'score_periodicite': round(score, 3),
            'nb_pics_dominants': nb_pics_dominants,
            'ratio_moyen': round(ratio_moyen, 2),
            'seuil_warning': self.SEUIL_MOIRE_WARNING,
            'seuil_erreur': self.SEUIL_MOIRE_ERREUR,
            'message': msg
        }

    # ------------------------------------------------------------------ #
    # Homogénéité texture                                                   #
    # ------------------------------------------------------------------ #

    def _analyser_homogeneite_texture(self, image: np.ndarray) -> Dict:
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blocs = [
            gris[i:i + 50, j:j + 50]
            for i in range(0, gris.shape[0] - 50, 50)
            for j in range(0, gris.shape[1] - 50, 50)
        ]
        variances = [np.var(bloc) for bloc in blocs]

        if variances:
            v_moy = float(np.mean(variances))
            v_std = float(np.std(variances))
        else:
            v_moy, v_std = 0.0, 0.0

        ok = v_std < self.SEUIL_HOMOGENEITE
        return {
            'valide': ok,
            'variance_moyenne': v_moy,
            'ecart_variance': v_std,
            'seuil_homogeneite': self.SEUIL_HOMOGENEITE,
            'message': f"Homogénéité texture: σ={v_std:.2f}"
        }

    # ------------------------------------------------------------------ #
    # Détection retouche numérique                                          #
    # ------------------------------------------------------------------ #

    def _detecter_retouche(self, image: np.ndarray) -> Dict:
        """
        Mesure la densité de contours Canny après lissage léger.
        - Photo mobile normale → ratio 0.20–0.45
        - CNI très usée / fond texturé → ratio 0.35–0.55 (WARNING)
        - Montage / copier-coller / zones artificiellement lissées → ratio > 0.60 (ERREUR)

        Note : un ratio TRÈS BAS (~< 0.05) peut aussi indiquer document sur-lissé
        numériquement (falsification par effacement) → on le note en warning.
        """
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gris_smooth = cv2.GaussianBlur(gris, (3, 3), 0)
        canny = cv2.Canny(gris_smooth, 80, 160)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        dilate = cv2.dilate(canny, kernel, iterations=1)

        ratio = int(np.sum(dilate > 0)) / dilate.size

        if ratio > self.SEUIL_RETOUCHE_ERREUR:
            niveau = 'ERREUR'
            msg = (
                f"Densité de contours excessive ({ratio*100:.1f}%) — "
                "signes de retouche ou superposition d'éléments"
            )
        elif ratio > self.SEUIL_RETOUCHE_WARNING:
            niveau = 'WARNING'
            msg = (
                f"Densité de contours élevée ({ratio*100:.1f}%) — "
                "document usé ou photo contre-jour"
            )
        elif ratio < 0.04:
            niveau = 'WARNING'
            msg = (
                f"Densité de contours anormalement faible ({ratio*100:.1f}%) — "
                "possible lissage artificiel"
            )
        else:
            niveau = 'OK'
            msg = f"Densité de contours normale ({ratio*100:.1f}%)"

        return {
            'valide': niveau != 'ERREUR',
            'niveau': niveau,
            'ratio_artefacts': float(ratio),
            'seuil_warning': self.SEUIL_RETOUCHE_WARNING,
            'seuil_erreur': self.SEUIL_RETOUCHE_ERREUR,
            'message': msg
        }

    # ------------------------------------------------------------------ #
    # Discontinuités de bordures                                            #
    # ------------------------------------------------------------------ #

    def _analyser_discontinuites_bordures(self, image: np.ndarray) -> Dict:
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        bords = [
            gris[0:30, :],
            gris[-30:, :],
            gris[:, 0:30],
            gris[:, -30:]
        ]
        continuites = []
        for bord in bords:
            if bord.size > 0:
                gradient = np.gradient(bord.astype(float))
                continuites.append(np.std(gradient))

        cont_moy = float(np.mean(continuites)) if continuites else 0.0
        ok = cont_moy < self.SEUIL_CONTINUITE_BORDS

        return {
            'valide': ok,
            'continuite_moyenne': cont_moy,
            'seuil': self.SEUIL_CONTINUITE_BORDS,
            'message': f"Continuité des bordures: {cont_moy:.2f}"
        }
