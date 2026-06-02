"""
Validateur de STRUCTURE de la CNI ivoirienne.
Vérifie que l'image soumise est bien une carte d'identité physique,
pas une photo quelconque, un document A4, un visage, etc.

Critères structurels CNI ivoirienne (ISO/IEC 7810 ID-1) :
  1. Ratio d'aspect  : ≈ 1.585 (85.6 mm × 54 mm) — tolérance ±15%
  2. Fond dominant   : blanc ou crème (CNI CI = fond clair)
  3. Zones de texte  : plusieurs zones sombres réparties (pas de fond uniforme)
  4. Hétérogénéité   : la carte a du contenu (pas une page blanche ni une photo saturée)

Ce validateur est BLOQUANT : si l'image n'est pas une carte, on rejette immédiatement.
"""

import cv2
import numpy as np
from typing import Dict

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurStructureCNI:
    """
    Vérifie que l'image est morphologiquement compatible avec une CNI ivoirienne.
    Doit passer AVANT tous les autres validateurs.
    """

    def __init__(self):
        self.logger = configurer_logs('ValidateurStructure', config.DOSSIER_LOGS)

        # Ratio ISO ID-1 = 85.6 / 54.0 = 1.585
        # On tolère ±25% strict, ±35% en mode approché pour les photos mobiles.
        self.RATIO_ISO_ID1         = 1.585
        self.TOLERANCE_RATIO       = 0.25   # ratio attendu entre 1.20 et 1.98
        self.RELAXED_TOLERANCE_RATIO = 0.35  # ratio approché entre 1.03 et 2.13

        # Fond clair dominant : au moins 20% des pixels > 140 (blanc/crème CNI)
        # Tolérance pour ombres, reflets, CNI jaunie ou fond légèrement gris
        self.SEUIL_FOND_CLAIR  = 140
        self.PART_FOND_MIN     = 0.20   # au moins 20% de fond clair

        # Zones texte (pixels sombres < 100) : au moins 2% (la carte a du contenu texte)
        self.SEUIL_TEXTE_SOMBRE = 100
        self.PART_TEXTE_MIN     = 0.02

        # Hétérogénéité globale (écart-type de luminosité) : entre 15 et 120
        # < 15 → image quasi-uniforme (page blanche, fond uni)
        # > 120 → image trop hétérogène (photo de scène, pas une carte)
        self.HETEROGENEITE_MIN = 15
        self.HETEROGENEITE_MAX = 110

    # ------------------------------------------------------------------ #
    # Point d'entrée                                                       #
    # ------------------------------------------------------------------ #

    def verifier_structure(self, image: np.ndarray) -> Dict:
        """
        Retourne un dict avec :
          - valide       : bool (bloquant si False)
          - confiance    : float 0–100 (score de ressemblance à une CNI)
          - erreurs      : liste de raisons de rejet
          - avertissements
          - details      : métriques brutes
        """
        resultats = {
            'valide': True,
            'confiance': 100.0,
            'erreurs': [],
            'avertissements': [],
            'details': {}
        }

        # Extraire la zone carte (ROI) — isole la carte du fond de la photo
        roi, info_roi = self._extraire_roi_carte(image)
        resultats['details']['roi'] = info_roi

        if roi is None:
            resultats['erreurs'].append(
                "Aucun rectangle de carte détecté dans l'image — "
                "positionnez la carte entière dans le cadre"
            )
            resultats['valide'] = False
            resultats['confiance'] = 0.0
            return resultats

        # 1 — Ratio d'aspect
        r_ratio = self._verifier_ratio(roi)
        resultats['details']['ratio'] = r_ratio
        if not r_ratio['valide']:
            if r_ratio.get('approx'):  # ratio approximatif mais possible carte mobile
                resultats['avertissements'].append(r_ratio['message'])
                resultats['confiance'] -= 15
            else:
                resultats['erreurs'].append(r_ratio['message'])
                resultats['valide'] = False
                resultats['confiance'] -= 40

        # 2 — Fond clair dominant (CNI CI = fond blanc/crème)
        r_fond = self._verifier_fond_clair(roi)
        resultats['details']['fond'] = r_fond
        if not r_fond['valide']:
            resultats['erreurs'].append(r_fond['message'])
            resultats['valide'] = False
            resultats['confiance'] -= 30

        # 3 — Présence de zones texte sombres (la carte a du contenu)
        r_texte = self._verifier_zones_texte(roi)
        resultats['details']['zones_texte'] = r_texte
        if not r_texte['valide']:
            resultats['erreurs'].append(r_texte['message'])
            resultats['valide'] = False
            resultats['confiance'] -= 20

        # 4 — Hétérogénéité : ni trop uniforme ni trop chaotique
        r_hete = self._verifier_heterogeneite(roi)
        resultats['details']['heterogeneite'] = r_hete
        if not r_hete['valide']:
            if r_hete['trop_uniforme']:
                resultats['erreurs'].append(r_hete['message'])
                resultats['valide'] = False
                resultats['confiance'] -= 25
            else:
                # Trop hétérogène → avertissement (peut être CNI très usée ou fond chargé)
                resultats['avertissements'].append(r_hete['message'])
                resultats['confiance'] -= 10

        resultats['confiance'] = max(0.0, round(resultats['confiance'], 1))
        if not resultats['valide']:
            self.logger.warning(
                "Structure CNI non reconnue — confiance=%.0f%% | %s",
                resultats['confiance'],
                ' | '.join(resultats['erreurs'])
            )
        return resultats

    # ------------------------------------------------------------------ #
    # Extraction ROI carte                                                  #
    # ------------------------------------------------------------------ #

    def _extraire_roi_carte(self, image: np.ndarray):
        """
        Tente d'isoler le rectangle de la carte dans la photo.

        Stratégie :
        1. Si le ratio de l'image entière est compatible avec ID-1, on l'utilise directement
           (cas fréquent : photo déjà cadrée sur la carte)
        2. Sinon, on cherche le grand quadrilatère dans l'image et on l'extrait
        3. Dernier recours : image entière
        """
        h_img, w_img = image.shape[:2]
        ratio_img = max(w_img, h_img) / min(w_img, h_img) if min(w_img, h_img) > 0 else 0

        # Cas 1 : l'image est déjà au format carte (ratio proche ID-1, marge ±30%)
        if abs(ratio_img - self.RATIO_ISO_ID1) <= self.TOLERANCE_RATIO + 0.05:
            return image, {
                'methode': 'image_entiere_format_carte',
                'couverture_pct': 100.0,
                'ratio_image': round(ratio_img, 3)
            }

        # Cas 2 : chercher le quadrilatère dans une image plus grande
        gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        flou = cv2.GaussianBlur(gris, (7, 7), 0)
        bord = cv2.Canny(flou, 30, 100)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        bord = cv2.dilate(bord, kernel, iterations=2)

        contours, _ = cv2.findContours(bord, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        aire_img = h_img * w_img

        meilleur_quad = None
        meilleure_aire = 0

        for c in contours:
            aire = cv2.contourArea(c)
            if aire < aire_img * 0.08:
                continue
            eps = 0.04 * cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, eps, True)
            nb = len(approx)
            if 4 <= nb <= 6 and aire > meilleure_aire:
                meilleure_aire = aire
                meilleur_quad = approx

        if meilleur_quad is not None:
            approx = meilleur_quad.reshape(-1, 2).astype(np.float32)
            if approx.shape[0] == 4:
                ordered = self._ordonner_points(approx)
                (tl, tr, br, bl) = ordered
                largeur_max = max(
                    np.linalg.norm(br - bl),
                    np.linalg.norm(tr - tl)
                )
                hauteur_max = max(
                    np.linalg.norm(tr - br),
                    np.linalg.norm(tl - bl)
                )
                largeur = int(max(10, round(largeur_max)))
                hauteur = int(max(10, round(hauteur_max)))
                dest = np.array([
                    [0, 0],
                    [largeur - 1, 0],
                    [largeur - 1, hauteur - 1],
                    [0, hauteur - 1]
                ], dtype=np.float32)
                M = cv2.getPerspectiveTransform(ordered, dest)
                roi = cv2.warpPerspective(image, M, (largeur, hauteur))
                roi_ratio = max(largeur, hauteur) / min(largeur, hauteur) if min(largeur, hauteur) > 0 else 0
                if abs(roi_ratio - self.RATIO_ISO_ID1) <= self.RELAXED_TOLERANCE_RATIO + 0.05:
                    return roi, {
                        'methode': 'quadrilatere_perspective',
                        'couverture_pct': round(meilleure_aire / aire_img * 100, 1),
                        'nb_coins': len(meilleur_quad)
                    }
            x, y, w, h = cv2.boundingRect(meilleur_quad)
            x, y = max(0, x), max(0, y)
            w = min(w, w_img - x)
            h = min(h, h_img - y)
            roi = image[y:y + h, x:x + w]
            roi_ratio = max(w, h) / min(w, h) if min(w, h) > 0 else 0
            if abs(roi_ratio - self.RATIO_ISO_ID1) <= self.RELAXED_TOLERANCE_RATIO + 0.10:
                return roi, {
                    'methode': 'quadrilatere',
                    'couverture_pct': round(meilleure_aire / aire_img * 100, 1),
                    'nb_coins': len(meilleur_quad)
                }

        # Cas 3 : image entière (dernier recours)
        return image, {'methode': 'image_complete', 'couverture_pct': 100.0}

    def _ordonner_points(self, pts: np.ndarray) -> np.ndarray:
        """Ordre TL/TR/BR/BL pour perspective transform."""
        s = pts.sum(axis=1)
        diff = np.diff(pts, axis=1).reshape(-1)
        tl = pts[np.argmin(s)]
        br = pts[np.argmax(s)]
        tr = pts[np.argmin(diff)]
        bl = pts[np.argmax(diff)]
        return np.array([tl, tr, br, bl], dtype=np.float32)

    # ------------------------------------------------------------------ #
    # Ratio d'aspect ISO ID-1                                              #
    # ------------------------------------------------------------------ #

    def _verifier_ratio(self, roi: np.ndarray) -> Dict:
        h, w = roi.shape[:2]
        if h == 0:
            return {'valide': False, 'ratio': 0, 'message': "ROI invalide (hauteur nulle)"}

        ratio = max(w, h) / min(w, h)   # toujours >= 1
        ecart = abs(ratio - self.RATIO_ISO_ID1)
        if ecart <= self.TOLERANCE_RATIO:
            return {
                'valide': True,
                'approx': False,
                'ratio': round(ratio, 3),
                'ratio_attendu': self.RATIO_ISO_ID1,
                'ecart': round(ecart, 3),
                'message': f"Ratio carte OK ({ratio:.2f})"
            }

        approx = ecart <= self.RELAXED_TOLERANCE_RATIO
        return {
            'valide': False,
            'approx': approx,
            'ratio': round(ratio, 3),
            'ratio_attendu': self.RATIO_ISO_ID1,
            'ecart': round(ecart, 3),
            'message': (
                f"Ratio approximatif {ratio:.2f} compatible avec une carte mobile "
                f"(attendu {self.RATIO_ISO_ID1:.2f} ±{self.RELAXED_TOLERANCE_RATIO})"
                if approx else
                f"Ratio {ratio:.2f} incompatible avec une carte ID-1 "
                f"(attendu {self.RATIO_ISO_ID1:.2f} ±{self.TOLERANCE_RATIO})"
            )
        }

    # ------------------------------------------------------------------ #
    # Fond clair dominant                                                   #
    # ------------------------------------------------------------------ #

    def _verifier_fond_clair(self, roi: np.ndarray) -> Dict:
        """
        La CNI ivoirienne a un fond blanc/crème dominant.
        On vérifie que ≥ 25% des pixels sont clairs (> 170 en niveaux de gris).
        """
        gris = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        nb_clairs = int(np.sum(gris > self.SEUIL_FOND_CLAIR))
        total = gris.size
        part = nb_clairs / total if total else 0

        ok = part >= self.PART_FOND_MIN
        return {
            'valide': ok,
            'part_fond_clair': round(part * 100, 1),
            'seuil_min': self.PART_FOND_MIN * 100,
            'message': (
                f"Fond sombre dominant ({part*100:.1f}% de pixels clairs < {self.PART_FOND_MIN*100:.0f}%) "
                "— ce n'est pas une CNI ou l'éclairage est très déficient"
                if not ok else f"Fond clair détecté ({part*100:.1f}%)"
            )
        }

    # ------------------------------------------------------------------ #
    # Zones texte                                                           #
    # ------------------------------------------------------------------ #

    def _verifier_zones_texte(self, roi: np.ndarray) -> Dict:
        """
        Une CNI a obligatoirement du texte (nom, prénom, NNI, dates).
        On vérifie qu'il y a au moins 2% de pixels sombres (< 100) distribués
        sur plusieurs zones de l'image (pas juste un coin).
        """
        gris = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        masque_texte = (gris < self.SEUIL_TEXTE_SOMBRE).astype(np.uint8)
        part_texte = masque_texte.sum() / masque_texte.size if masque_texte.size else 0

        # Vérifie la distribution spatiale : divise en 4 quadrants
        h, w = gris.shape
        quadrants = [
            masque_texte[:h//2, :w//2],
            masque_texte[:h//2, w//2:],
            masque_texte[h//2:, :w//2],
            masque_texte[h//2:, w//2:],
        ]
        quadrants_avec_texte = sum(1 for q in quadrants if q.mean() > 0.005)

        # Valide si assez de texte ET réparti dans au moins 2 quadrants
        ok = part_texte >= self.PART_TEXTE_MIN and quadrants_avec_texte >= 2

        return {
            'valide': ok,
            'part_texte': round(part_texte * 100, 2),
            'quadrants_avec_texte': quadrants_avec_texte,
            'message': (
                f"Contenu texte insuffisant ({part_texte*100:.1f}%, "
                f"réparti dans {quadrants_avec_texte}/4 zones) — "
                "document vide ou photo non conforme"
                if not ok else
                f"Zones texte OK ({part_texte*100:.1f}%, {quadrants_avec_texte}/4 zones)"
            )
        }

    # ------------------------------------------------------------------ #
    # Hétérogénéité                                                         #
    # ------------------------------------------------------------------ #

    def _verifier_heterogeneite(self, roi: np.ndarray) -> Dict:
        """
        Vérifie que l'image n'est ni totalement uniforme (page blanche)
        ni totalement chaotique (scène naturelle, photo de rue).
        """
        gris = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        std = float(np.std(gris))

        trop_uniforme  = std < self.HETEROGENEITE_MIN
        trop_chaotique = std > self.HETEROGENEITE_MAX
        ok = not trop_uniforme and not trop_chaotique

        if trop_uniforme:
            msg = f"Image trop uniforme (σ={std:.1f}) — fond vide ou sur-exposé"
        elif trop_chaotique:
            msg = f"Image trop hétérogène (σ={std:.1f}) — probablement pas une carte"
        else:
            msg = f"Hétérogénéité normale (σ={std:.1f})"

        return {
            'valide': ok,
            'std_luminosite': round(std, 2),
            'trop_uniforme': trop_uniforme,
            'trop_chaotique': trop_chaotique,
            'seuil_min': self.HETEROGENEITE_MIN,
            'seuil_max': self.HETEROGENEITE_MAX,
            'message': msg
        }
