"""
Module de validation de cohérence textuelle du document CNI ivoirienne.
Calibré terrain : OCR mobile, CNI usées, formats partiels.
"""

import re
from typing import Dict, Optional
from datetime import datetime

from core.utilitaires import configurer_logs
from core.configuration import config


class ValidateurCoherenceTextuelle:
    """Valide la cohérence logique et textuelle (OCR + règles métier CNI CI)"""

    def __init__(self):
        self.logger = configurer_logs('ValidateurTexte', config.DOSSIER_LOGS)

        # OCR mobile terrain : 0.55 minimum (85% était irréaliste)
        # En dessous de 0.40 → champ illisible → erreur
        # Entre 0.40 et 0.55 → lecture dégradée → avertissement
        self.SEUIL_CONFIANCE_ERREUR        = 0.40
        self.SEUIL_CONFIANCE_AVERTISSEMENT = 0.55

        self.FORMAT_DATE = r'^\d{2}/\d{2}/\d{4}$'
        # NNI standard : CI + 11 chiffres
        # Tolérance terrain : CI peut être lu "Cl", "C1", espaces parasites → on nettoie avant validation
        self.FORMAT_NNI  = r'^CI\d{11}$'
        self.FORMAT_SEXE = r'^[MF]$'

    # ------------------------------------------------------------------ #
    # Point d'entrée                                                       #
    # ------------------------------------------------------------------ #

    def valider_coherence_donnees(self, donnees_ocr: Dict) -> Dict:
        if isinstance(donnees_ocr.get('raw_text'), str):
            donnees_ocr = self._enrichir_donnees_ocr_avec_texte_brut(donnees_ocr)

        resultats = {
            'valide': True,
            'erreurs': [],
            'avertissements': [],
            'details': {}
        }

        # 1 — Lisibilité des champs critiques (avec tolérance graduée)
        v_lisib = self._verifier_lisibilite_champs(donnees_ocr)
        resultats['details']['lisibilite'] = v_lisib
        resultats['erreurs'].extend(v_lisib['erreurs'])
        resultats['avertissements'].extend(v_lisib['avertissements'])
        if v_lisib['erreurs']:
            resultats['valide'] = False

        # 2 — Formats (NNI, dates, sexe) — seulement si la valeur est présente
        v_fmt = self._valider_formats(donnees_ocr)
        resultats['details']['formats'] = v_fmt
        resultats['erreurs'].extend(v_fmt['erreurs'])
        resultats['avertissements'].extend(v_fmt['avertissements'])
        if v_fmt['erreurs']:
            resultats['valide'] = False

        # 3 — Validation structurelle NNI
        nni_brut = donnees_ocr.get('nni', '')
        nni = self._normaliser_nni(nni_brut)
        if nni:
            v_nni = self._valider_nni_ivoirien(nni)
            resultats['details']['nni'] = v_nni
            if v_nni['erreurs']:
                # Erreur NNI → avertissement si le reste est cohérent (OCR peut déformer le NNI)
                resultats['avertissements'].extend(v_nni['erreurs'])
            else:
                resultats['details']['nni']['message'] = f"NNI valide: {nni}"

        # 4 — Cohérence cross-champs (date/NNI, expiration)
        v_cross = self._verifier_coherence_cross_champs(donnees_ocr)
        resultats['details']['coherence'] = v_cross
        # Incohérences → avertissements uniquement (pas d'erreurs bloquantes)
        resultats['avertissements'].extend(v_cross['avertissements'])

        return resultats

    # ------------------------------------------------------------------ #
    # Lisibilité graduée                                                    #
    # ------------------------------------------------------------------ #

    def _verifier_lisibilite_champs(self, donnees_ocr: Dict) -> Dict:
        """
        Champs critiques : nom, prenoms, date_naissance, nni
        - Valeur absente totalement → erreur (document illisible)
        - Confiance < SEUIL_CONFIANCE_ERREUR → erreur
        - Confiance < SEUIL_CONFIANCE_AVERTISSEMENT → avertissement
        - Confiance absente (pas fournie) → aucune pénalité (on fait confiance à la valeur)
        """
        champs_critiques = ['nom', 'prenoms', 'date_naissance', 'nni']
        confidences = donnees_ocr.get('confidences', {})
        erreurs, avertissements = [], []

        raw_text = donnees_ocr.get('raw_text', '')
        for champ in champs_critiques:
            valeur = donnees_ocr.get(champ)
            valeur_str = str(valeur).strip() if valeur is not None else ''
            confiance = confidences.get(champ)  # None si non fournie

            if not valeur_str:
                if raw_text:
                    avertissements.append(
                        f"Champ '{champ}' non isolé dans l'OCR brut"
                    )
                else:
                    erreurs.append(f"Champ '{champ}' absent ou vide")
                continue

            if confiance is not None:
                if confiance < self.SEUIL_CONFIANCE_ERREUR:
                    erreurs.append(
                        f"'{champ}' illisible (confiance: {confiance*100:.0f}% < {self.SEUIL_CONFIANCE_ERREUR*100:.0f}%)"
                    )
                elif confiance < self.SEUIL_CONFIANCE_AVERTISSEMENT:
                    avertissements.append(
                        f"'{champ}' lecture dégradée (confiance: {confiance*100:.0f}%)"
                    )

        valide = len(erreurs) == 0
        if valide:
            avertissements_count = len(avertissements)
            message = "Tous les champs critiques lisibles" if not avertissements_count else \
                      f"{avertissements_count} champ(s) en lecture dégradée"
        else:
            message = f"{len(erreurs)} champ(s) illisible(s)"

        return {
            'valide': valide,
            'erreurs': erreurs,
            'avertissements': avertissements,
            'message': message
        }

    def _enrichir_donnees_ocr_avec_texte_brut(self, donnees_ocr: Dict) -> Dict:
        raw_text = donnees_ocr.get('raw_text', '')
        if not raw_text or not isinstance(raw_text, str):
            return donnees_ocr

        texte = self.normaliser(raw_text)
        donnees_ocr = dict(donnees_ocr)

        if not donnees_ocr.get('nni'):
            nni = self._extraire_nni(texte)
            if nni:
                donnees_ocr['nni'] = nni

        if not donnees_ocr.get('date_naissance') or not donnees_ocr.get('date_expiration'):
            dates = self._extraire_dates(texte)
            if dates:
                if not donnees_ocr.get('date_naissance'):
                    donnees_ocr['date_naissance'] = dates[0]
                if len(dates) > 1 and not donnees_ocr.get('date_expiration'):
                    donnees_ocr['date_expiration'] = dates[1]

        if not donnees_ocr.get('sexe'):
            sexe = self._extraire_sexe(texte)
            if sexe:
                donnees_ocr['sexe'] = sexe

        if not donnees_ocr.get('nom'):
            nom = self._extraire_label(texte, 'NOM')
            if nom:
                donnees_ocr['nom'] = nom

        if not donnees_ocr.get('prenoms'):
            prenoms = self._extraire_label(texte, 'PRENOMS')
            if prenoms:
                donnees_ocr['prenoms'] = prenoms

        return donnees_ocr

    def _extraire_nni(self, texte: str) -> str:
        match = re.search(r'\bC[I1L][\s\-]?\d{11}\b', texte)
        return self._normaliser_nni(match.group(0)) if match else ''

    def _extraire_dates(self, texte: str) -> list:
        dates = re.findall(r'\b\d{2}[\/\-.]\d{2}[\/\-.]\d{4}\b', texte)
        return [re.sub(r'[-.]', '/', d) for d in dates]

    def _extraire_sexe(self, texte: str) -> str:
        match = re.search(r'\b([MF])\b', texte)
        return match.group(1) if match else ''

    def _extraire_label(self, texte: str, label: str) -> str:
        match = re.search(rf'{label}\s*[:\-]?\s*([A-ZÉÈÀÙÂÊÎÔÛÇÑ ]{{3,}})', texte)
        if match:
            return match.group(1).strip()
        return ''

    # ------------------------------------------------------------------ #
    # Formats                                                               #
    # ------------------------------------------------------------------ #

    def _valider_formats(self, donnees_ocr: Dict) -> Dict:
        erreurs, avertissements, formats_verifies = [], [], {}

        # NNI — avec normalisation préalable
        nni_brut = donnees_ocr.get('nni', '')
        nni = self._normaliser_nni(nni_brut)
        if nni:
            ok = bool(re.match(self.FORMAT_NNI, nni))
            formats_verifies['nni'] = ok
            if not ok:
                # Pas une erreur bloquante — l'OCR peut avoir abîmé le NNI
                avertissements.append(f"NNI format suspect après normalisation: '{nni}' (attendu CI+11 chiffres)")
        else:
            formats_verifies['nni'] = False

        # Dates
        for champ_date in ['date_naissance', 'date_expiration']:
            date_str = donnees_ocr.get(champ_date, '').strip()
            if date_str:
                ok = bool(re.match(self.FORMAT_DATE, date_str))
                formats_verifies[champ_date] = ok
                if not ok:
                    # Tenter normalisation DD-MM-YYYY → DD/MM/YYYY
                    date_norm = re.sub(r'[-.]', '/', date_str)
                    if re.match(self.FORMAT_DATE, date_norm):
                        avertissements.append(f"{champ_date}: séparateur inhabituel '{date_str}' (normalisé OK)")
                        formats_verifies[champ_date] = True
                    else:
                        erreurs.append(f"{champ_date} format invalide: '{date_str}' (attendu JJ/MM/AAAA)")
            else:
                formats_verifies[champ_date] = False

        # Sexe
        sexe = donnees_ocr.get('sexe', '').strip().upper()
        if sexe:
            ok = bool(re.match(self.FORMAT_SEXE, sexe))
            formats_verifies['sexe'] = ok
            if not ok:
                avertissements.append(f"Sexe non standard: '{sexe}' (attendu M ou F)")
        else:
            formats_verifies['sexe'] = False

        return {
            'valide': len(erreurs) == 0,
            'erreurs': erreurs,
            'avertissements': avertissements,
            'formats_verifies': formats_verifies
        }

    def _enrichir_donnees_ocr_avec_texte_brut(self, donnees_ocr: Dict) -> Dict:
        raw_text = donnees_ocr.get('raw_text', '')
        if not raw_text or not isinstance(raw_text, str):
            return donnees_ocr

        texte = self.normaliser(raw_text)
        donnees_ocr = dict(donnees_ocr)

        if not donnees_ocr.get('nni'):
            nni = self._extraire_nni(texte)
            if nni:
                donnees_ocr['nni'] = nni

        if not donnees_ocr.get('date_naissance') or not donnees_ocr.get('date_expiration'):
            dates = self._extraire_dates(texte)
            if dates:
                if not donnees_ocr.get('date_naissance'):
                    donnees_ocr['date_naissance'] = dates[0]
                if len(dates) > 1 and not donnees_ocr.get('date_expiration'):
                    donnees_ocr['date_expiration'] = dates[1]

        if not donnees_ocr.get('sexe'):
            sexe = self._extraire_sexe(texte)
            if sexe:
                donnees_ocr['sexe'] = sexe

        if not donnees_ocr.get('nom'):
            nom = self._extraire_label(texte, 'NOM')
            if nom:
                donnees_ocr['nom'] = nom

        if not donnees_ocr.get('prenoms'):
            prenoms = self._extraire_label(texte, 'PRENOMS')
            if prenoms:
                donnees_ocr['prenoms'] = prenoms

        return donnees_ocr

    # ------------------------------------------------------------------ #
    # NNI ivoirien                                                          #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _normaliser_nni(nni_brut: str) -> str:
        """
        Normalise le NNI brut issu de l'OCR :
        - Supprime espaces et tirets parasites
        - "Cl" / "C1" → "CI" (confusion OCR fréquente)
        - Passe en majuscules
        """
        if not nni_brut:
            return ''
        nni = re.sub(r'[\s\-]', '', str(nni_brut)).upper()
        # Corriger confusion l/1/I en I pour les 2 premiers caractères
        nni = re.sub(r'^C[lL1]', 'CI', nni)
        return nni

    def _valider_nni_ivoirien(self, nni: str) -> Dict:
        """
        Validation structurelle NNI ivoirien normalisé.
        Format : CI + AA + JJ + MM + genre(1) + région(2) + séquence(3)
        """
        resultats = {'valide': True, 'erreurs': [], 'details': {}}

        if not re.match(self.FORMAT_NNI, nni):
            resultats['erreurs'].append(f"Format NNI invalide: '{nni}'")
            resultats['valide'] = False
            return resultats

        code = nni[2:]  # 11 chiffres
        aa, jj, mm = code[0:2], code[2:4], code[4:6]
        resultats['details'].update({'aa': aa, 'jj': jj, 'mm': mm})

        try:
            jj_int, mm_int = int(jj), int(mm)
            if not (1 <= jj_int <= 31):
                resultats['erreurs'].append(f"Jour invalide dans NNI: {jj}")
                resultats['valide'] = False
            if not (1 <= mm_int <= 12):
                resultats['erreurs'].append(f"Mois invalide dans NNI: {mm}")
                resultats['valide'] = False
        except ValueError:
            resultats['erreurs'].append("NNI contient des caractères non numériques")
            resultats['valide'] = False

        return resultats

    # ------------------------------------------------------------------ #
    # Cohérence cross-champs                                                #
    # ------------------------------------------------------------------ #

    def _verifier_coherence_cross_champs(self, donnees_ocr: Dict) -> Dict:
        """
        Vérifie la cohérence entre champs — résultats = avertissements uniquement.
        Une incohérence ne bloque PAS le document (l'OCR peut déformer un champ).
        """
        resultats = {'valide': True, 'avertissements': [], 'incoherences': []}

        date_naissance = donnees_ocr.get('date_naissance', '').strip()
        nni = self._normaliser_nni(donnees_ocr.get('nni', ''))

        # Vérification année NNI ↔ date naissance
        if date_naissance and nni and re.match(self.FORMAT_DATE, date_naissance) and re.match(self.FORMAT_NNI, nni):
            try:
                _, _, aa_date = date_naissance.split('/')
                aa_date_2d = aa_date[-2:]
                aa_nni = nni[2:4]
                if aa_date_2d != aa_nni:
                    msg = f"Année incohérente: date naissance={aa_date} / NNI={aa_nni} — vérifier OCR"
                    resultats['incoherences'].append(msg)
                    resultats['avertissements'].append(msg)
            except Exception:
                pass

        # Carte expirée → avertissement documenté, JAMAIS une erreur bloquante
        # (le demandeur peut soumettre une carte expirée — l'agent KYC tranche)
        date_expiration = donnees_ocr.get('date_expiration', '').strip()
        if date_expiration and re.match(self.FORMAT_DATE, date_expiration):
            try:
                jour, mois, annee = map(int, date_expiration.split('/'))
                if datetime(annee, mois, jour) < datetime.now():
                    msg = f"Carte expirée depuis le {date_expiration} — à signaler à l'opérateur"
                    resultats['incoherences'].append(msg)
                    resultats['avertissements'].append(msg)
            except Exception:
                pass

        return resultats
