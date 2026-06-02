"""
Module de validation de la qualité et acquisition de documents
Valide la forme et la qualité de capture du document
Seuils calibrés pour conditions réelles terrain (mobile, éclairage variable, CNI usées)
"""

import cv2
import numpy as np
from typing import Dict
from pathlib import Path

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurQualiteAcquisition:
    """Valide les critères de qualité et d'acquisition (LA FORME)"""

    def __init__(self):
        self.logger = configurer_logs('ValidateurQualite', config.DOSSIER_LOGS)

        # Seuils terrain — compromis entre exigence et réalité campo
        self.SEUIL_NETETE_MINIMUM   = 35.0   # Laplacien variance : 35 suffisant (100 était trop strict)
        self.RESOLUTION_MINIMALE    = (640, 480)  # 640×480 minimum réel (1280×720 bloquait trop)
        self.SEUIL_LUMINOSITE_MIN   = 35      # tolérance images légèrement sombres
        self.SEUIL_LUMINOSITE_MAX   = 230     # tolérance CNI fond clair / forte lumière naturelle
        self.SEUIL_CONTRASTE_MINIMUM = 20     # contraste minimal — CNI usées ont moins de contraste

    def valider_image_complete(self, image: np.ndarray) -> Dict:
        resultats = {
            'valide': True,
            'erreurs': [],
            'avertissements': [],
            'details': {}
        }

        verif_resolution = self._verifier_resolution(image)
        resultats['details']['resolution'] = verif_resolution
        if not verif_resolution['valide']:
            # Résolution dégradée → avertissement, pas blocage (le serveur analyse quand même)
            resultats['avertissements'].append(verif_resolution['message'])

        verif_netete = self._verifier_netete_laplacien(image)
        resultats['details']['netete'] = verif_netete
        if not verif_netete['valide']:
            if verif_netete['variance_laplacien'] < 10.0:
                # Vraiment trop flou : on bloque
                resultats['erreurs'].append(verif_netete['message'])
                resultats['valide'] = False
            else:
                # Flou modéré : avertissement — le serveur décide
                resultats['avertissements'].append(verif_netete['message'])

        verif_lumiere = self._verifier_luminosite_contraste(image)
        resultats['details']['luminosite'] = verif_lumiere
        if not verif_lumiere['valide']:
            resultats['erreurs'].append(verif_lumiere['message'])
            resultats['valide'] = False

        verif_cadrage = self._verifier_cadrage_document(image)
        resultats['details']['cadrage'] = verif_cadrage
        if not verif_cadrage['valide']:
            resultats['avertissements'].append(verif_cadrage['message'])

        return resultats

    def _verifier_resolution(self, image: np.ndarray) -> Dict:
        hauteur, largeur = image.shape[:2]
        resolution_ok = (largeur >= self.RESOLUTION_MINIMALE[0] and
                         hauteur >= self.RESOLUTION_MINIMALE[1])
        return {
            'valide': resolution_ok,
            'resolution_actuelle': (largeur, hauteur),
            'resolution_minimale': self.RESOLUTION_MINIMALE,
            'message': (
                f"Résolution dégradée: {largeur}x{hauteur} "
                f"< {self.RESOLUTION_MINIMALE[0]}x{self.RESOLUTION_MINIMALE[1]} — analyse poursuivie"
                if not resolution_ok else f"Résolution OK: {largeur}x{hauteur}"
            )
        }

    def _verifier_netete_laplacien(self, image: np.ndarray) -> Dict:
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # Sur la zone centrale (évite les bords qui peuvent être noirs)
        h, w = gris.shape
        roi = gris[h//6:5*h//6, w//6:5*w//6]
        laplacien = cv2.Laplacian(roi, cv2.CV_64F)
        variance_laplacien = laplacien.var()
        netete_ok = variance_laplacien > self.SEUIL_NETETE_MINIMUM
        return {
            'valide': netete_ok,
            'variance_laplacien': float(variance_laplacien),
            'seuil': self.SEUIL_NETETE_MINIMUM,
            'message': (
                f"Image floue (variance: {variance_laplacien:.1f} < {self.SEUIL_NETETE_MINIMUM})"
                if not netete_ok else f"Netteté OK (variance: {variance_laplacien:.1f})"
            )
        }

    def _verifier_luminosite_contraste(self, image: np.ndarray) -> Dict:
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # Analyse sur la zone centrale (ignore les bords noirs fréquents)
        h, w = gris.shape
        roi = gris[h//8:7*h//8, w//8:7*w//8]

        moyenne_luminosite = float(np.mean(roi))
        # Percentiles pour éviter qu'un pixel blanc/noir isole tout
        p5  = float(np.percentile(roi, 5))
        p95 = float(np.percentile(roi, 95))
        contraste = p95 - p5

        luminosite_ok = self.SEUIL_LUMINOSITE_MIN < moyenne_luminosite < self.SEUIL_LUMINOSITE_MAX
        contraste_ok  = contraste >= self.SEUIL_CONTRASTE_MINIMUM
        valide = luminosite_ok and contraste_ok

        erreurs = []
        if not luminosite_ok:
            if moyenne_luminosite <= self.SEUIL_LUMINOSITE_MIN:
                erreurs.append(f"Sous-exposition: luminosité {moyenne_luminosite:.1f} trop faible")
            else:
                erreurs.append(f"Surexposition: luminosité {moyenne_luminosite:.1f} trop élevée")
        if not contraste_ok:
            erreurs.append(f"Contraste insuffisant: {contraste:.1f} < {self.SEUIL_CONTRASTE_MINIMUM}")

        message = " | ".join(erreurs) if erreurs else f"Luminosité OK ({moyenne_luminosite:.1f}), contraste {contraste:.1f}"
        return {
            'valide': valide,
            'moyenne_luminosite': moyenne_luminosite,
            'contraste_p5_p95': contraste,
            'message': message
        }

    def _verifier_cadrage_document(self, image: np.ndarray) -> Dict:
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        flou = cv2.GaussianBlur(gris, (5, 5), 0)
        # Seuil adaptatif pour mieux gérer les variations d'éclairage
        _, binaire = cv2.threshold(flou, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        contours, _ = cv2.findContours(binaire, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        if not contours:
            return {
                'valide': False,
                'nb_contours': 0,
                'message': 'Aucun contour détecté — carte non visible'
            }

        contour_principal = max(contours, key=cv2.contourArea)
        aire = cv2.contourArea(contour_principal)
        aire_image = image.shape[0] * image.shape[1]

        # La carte doit occuper au moins 15% de l'image (pas 4 coins exacts requis)
        couverture_ok = (aire / aire_image) >= 0.15

        approx = cv2.approxPolyDP(
            contour_principal,
            0.04 * cv2.arcLength(contour_principal, True),  # tolérance plus souple
            True
        )
        nb_coins = len(approx)

        return {
            'valide': couverture_ok,
            'couverture_pct': float(aire / aire_image * 100),
            'nb_coins_detectes': nb_coins,
            'message': (
                f"Carte trop petite dans le cadre ({aire/aire_image*100:.1f}%)"
                if not couverture_ok
                else f"Cadrage OK ({aire/aire_image*100:.1f}% de l'image)"
            )
        }
