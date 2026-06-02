import json
import logging

import cv2
import numpy as np
from django.views.generic import TemplateView
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.validateur_document_cni import ValidateurDocumentCNI
from core.validateur_coherence_inter_faces import ValidateurCoherenceInterFaces
from core.session_kyc import get_gestionnaire_session

logger = logging.getLogger('apps.kyc')


class DemoPageView(TemplateView):
    """Sert la page HTML de démonstration webcam."""
    template_name = 'interface/demo.html'


class AnalyserDocumentView(APIView):
    """
    POST /interface/analyser/

    Endpoint public (AllowAny) avec gestion des phases recto/verso/décision.
    
    Paramètres :
        - image: fichier multipart (obligatoire)
        - donnees_ocr: JSON optionnel avec données OCR extraites
        - phase: 'recto' | 'verso' | 'decision' (défaut: 'recto')
        - session_id: ID de session (optionnel, créé si absent)
    
    Flux :
        1. POST phase=recto → création session, validation recto
        2. POST phase=verso + session_id → validation verso
        3. POST phase=decision + session_id → validation cohérence + décision finale
    """
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser, FormParser]

    _validateur: ValidateurDocumentCNI = None
    _validateur_coherence: ValidateurCoherenceInterFaces = None
    _gestionnaire_session = None

    @classmethod
    def _get_validateur(cls) -> ValidateurDocumentCNI:
        if cls._validateur is None:
            cls._validateur = ValidateurDocumentCNI()
        return cls._validateur
    
    @classmethod
    def _get_validateur_coherence(cls) -> ValidateurCoherenceInterFaces:
        if cls._validateur_coherence is None:
            cls._validateur_coherence = ValidateurCoherenceInterFaces()
        return cls._validateur_coherence
    
    @classmethod
    def _get_gestionnaire_session(cls):
        if cls._gestionnaire_session is None:
            cls._gestionnaire_session = get_gestionnaire_session()
        return cls._gestionnaire_session

    def post(self, request):
        """Endpoint principal avec support des phases multiétapes."""
        
        phase = request.data.get('phase', 'recto').lower()
        session_id = request.data.get('session_id')
        
        # Validation de la phase
        if phase not in ['recto', 'verso', 'decision']:
            return Response(
                {'erreur': f"Phase invalide: {phase}. Attendu: recto|verso|decision"},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # ========== PHASE RECTO ==========
        if phase == 'recto':
            return self._traiter_recto(request)
        
        # ========== PHASE VERSO ==========
        elif phase == 'verso':
            if not session_id:
                return Response(
                    {'erreur': 'session_id requis pour phase verso'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            return self._traiter_verso(request, session_id)
        
        # ========== PHASE DÉCISION ==========
        elif phase == 'decision':
            if not session_id:
                return Response(
                    {'erreur': 'session_id requis pour phase decision'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            return self._traiter_decision(request, session_id)
    
    def _traiter_recto(self, request) -> Response:
        """Phase 1: Valide le recto et crée la session."""
        
        # Extraction image
        image_file = request.FILES.get('image')
        if not image_file:
            return Response(
                {'erreur': 'Aucune image reçue.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Validation taille
        if image_file.size > 10 * 1024 * 1024:
            return Response(
                {'erreur': 'Image trop volumineuse (max 10 MB).'},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            )
        
        # Décodage image
        file_bytes = np.frombuffer(image_file.read(), dtype=np.uint8)
        image = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
        
        if image is None:
            return Response(
                {'erreur': "Format non supporté. Utilisez JPG ou PNG."},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY
            )
        
        # Extraction OCR
        donnees_ocr = self._extraire_ocr(request)
        
        logger.info("Phase RECTO — validation initiée | ocr=%s", bool(donnees_ocr))
        
        # Validation
        resultats_recto = self._get_validateur().valider_document_complet_from_frame(
            image, donnees_ocr
        )
        
        logger.info("Phase RECTO — terminée: %s (%.1f%%)",
                    resultats_recto['statut_global'],
                    resultats_recto['score_acceptation'])
        
        # Création session
        try:
            session_id = self._get_gestionnaire_session().creer_session()
            session = self._get_gestionnaire_session().recuperer_session(session_id)
            session.set_recto(image, donnees_ocr, resultats_recto)
        except Exception as e:
            logger.error("Erreur création session: %s", e)
            return Response(
                {'erreur': 'Erreur création session'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        
        return Response({
            'phase': 'recto',
            'session_id': session_id,
            'resultats': resultats_recto,
            'message': 'Recto validé. Présentez maintenant le verso.',
            'etapes': {
                'recto': 'ok',
                'verso': 'en_attente',
                'decision': 'en_attente'
            }
        }, status=status.HTTP_200_OK)
    
    def _traiter_verso(self, request, session_id: str) -> Response:
        """Phase 2: Valide le verso et enrichit la session."""
        
        # Récupération session
        session = self._get_gestionnaire_session().recuperer_session(session_id)
        if not session:
            return Response(
                {'erreur': f'Session {session_id} non trouvée ou expirée'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Extraction image
        image_file = request.FILES.get('image')
        if not image_file:
            return Response(
                {'erreur': 'Aucune image reçue.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Validation taille
        if image_file.size > 10 * 1024 * 1024:
            return Response(
                {'erreur': 'Image trop volumineuse (max 10 MB).'},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            )
        
        # Décodage image
        file_bytes = np.frombuffer(image_file.read(), dtype=np.uint8)
        image = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
        
        if image is None:
            return Response(
                {'erreur': "Format non supporté. Utilisez JPG ou PNG."},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY
            )
        
        # Extraction OCR
        donnees_ocr = self._extraire_ocr(request)
        
        logger.info("Phase VERSO (session=%s) — validation initiée | ocr=%s",
                    session_id, bool(donnees_ocr))
        
        # Validation
        resultats_verso = self._get_validateur().valider_document_complet_from_frame(
            image, donnees_ocr
        )
        
        logger.info("Phase VERSO — terminée: %s (%.1f%%)",
                    resultats_verso['statut_global'],
                    resultats_verso['score_acceptation'])
        
        # Enregistrement verso
        session.set_verso(image, donnees_ocr, resultats_verso)
        
        return Response({
            'phase': 'verso',
            'session_id': session_id,
            'resultats': resultats_verso,
            'message': 'Verso validé. Validation de cohérence en cours...',
            'etapes': {
                'recto': 'ok',
                'verso': 'ok',
                'decision': 'en_attente'
            }
        }, status=status.HTTP_200_OK)
    
    def _traiter_decision(self, request, session_id: str) -> Response:
        """Phase 3: Valide cohérence recto/verso et émet décision finale."""
        
        # Récupération session
        session = self._get_gestionnaire_session().recuperer_session(session_id)
        if not session:
            return Response(
                {'erreur': f'Session {session_id} non trouvée ou expirée'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Vérification que recto ET verso sont validés
        if not session.recto_resultats:
            return Response(
                {'erreur': 'Recto non validé dans cette session'},
                status=status.HTTP_400_BAD_REQUEST
            )
        if not session.verso_resultats:
            return Response(
                {'erreur': 'Verso non validé dans cette session'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        logger.info("Phase DÉCISION (session=%s) — validation cohérence initiée",
                    session_id)
        
        # Validation cohérence inter-faces
        coherence_resultats = self._get_validateur_coherence().valider_coherence_recto_verso(
            session.recto_resultats,
            session.verso_resultats,
            session.recto_ocr,
            session.verso_ocr
        )
        
        # Décision finale
        decision_finale = self._construire_decision_finale(
            session.recto_resultats,
            session.verso_resultats,
            coherence_resultats
        )
        
        # Enregistrement résultats
        session.set_coherence(coherence_resultats, decision_finale)
        
        logger.info("Phase DÉCISION — terminée: %s | score_coherence=%.1f",
                    decision_finale['statut_global'],
                    coherence_resultats['confiance'])
        
        return Response({
            'phase': 'decision',
            'session_id': session_id,
            'recto': session.recto_resultats,
            'verso': session.verso_resultats,
            'coherence': coherence_resultats,
            'decision_finale': decision_finale,
            'resume_session': session.to_dict(),
            'etapes': {
                'recto': 'ok',
                'verso': 'ok',
                'decision': 'ok'
            }
        }, status=status.HTTP_200_OK)
    
    def _extraire_ocr(self, request) -> dict:
        """Extrait donnees_ocr du request."""
        donnees_ocr = None
        raw_ocr = request.data.get('donnees_ocr')
        
        if raw_ocr:
            if isinstance(raw_ocr, str):
                try:
                    donnees_ocr = json.loads(raw_ocr)
                except json.JSONDecodeError:
                    logger.warning("donnees_ocr JSON invalide")
            elif isinstance(raw_ocr, dict):
                donnees_ocr = raw_ocr
        
        return donnees_ocr
    
    def _construire_decision_finale(
        self,
        recto_resultats: dict,
        verso_resultats: dict,
        coherence_resultats: dict
    ) -> dict:
        """Construit la décision finale combinant tous les critères."""
        
        score_recto = recto_resultats.get('score_acceptation', 0)
        score_verso = verso_resultats.get('score_acceptation', 0)
        score_coherence = coherence_resultats.get('confiance', 0)
        
        # Score pondéré
        score_final = (score_recto * 0.35 + score_verso * 0.35 + score_coherence * 0.30)
        
        # Critères de rejet catégorique
        if coherence_resultats.get('valide') is False:
            statut = 'REJETÉ'
            raison = 'Incohérence entre recto et verso'
        elif (recto_resultats.get('statut_global') == 'REJETÉ' or
              verso_resultats.get('statut_global') == 'REJETÉ'):
            statut = 'REJETÉ'
            raison = 'Un côté (recto/verso) rejeté'
        elif score_final < 60:
            statut = 'REJETÉ'
            raison = f'Score global insuffisant ({score_final:.1f}%)'
        elif score_final < 75:
            statut = 'ACCEPTÉ_AVEC_RÉSERVES'
            raison = 'Document marginal — vérification recommandée'
        else:
            statut = 'ACCEPTÉ'
            raison = 'Document valide'
        
        return {
            'statut_global': statut,
            'score_final': round(score_final, 1),
            'raison': raison,
            'scores': {
                'recto': round(score_recto, 1),
                'verso': round(score_verso, 1),
                'coherence': round(score_coherence, 1)
            },
            'valide': statut in ['ACCEPTÉ', 'ACCEPTÉ_AVEC_RÉSERVES']
        }
