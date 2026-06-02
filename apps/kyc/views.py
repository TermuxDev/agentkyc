import logging

import cv2
import numpy as np
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.validateur_document_cni import ValidateurDocumentCNI

from .serializers import KYCRequestSerializer

logger = logging.getLogger('apps.kyc')


class ValiderDocumentView(APIView):
    """
    POST /api/v1/kyc/valider/

    Valide une CNI ivoirienne en deux étapes :
      1. Analyse d'intégrité visuelle (détection de falsification)
      2. Contrôle de cohérence textuelle (OCR + NNI ivoirien) — optionnel

    Body (multipart/form-data) :
      - image        : fichier image JPG/PNG (obligatoire)
      - donnees_ocr  : JSON des données OCR (optionnel)

    Réponse 200 :
      {
        "valide": bool,
        "statut_global": "ACCEPTÉ" | "ACCEPTÉ_AVEC_RÉSERVES" | "REJETÉ",
        "score_acceptation": float,
        "validateurs": { ... détails par validateur ... },
        "erreurs_globales": [...],
        "avertissements_globaux": [...]
      }
    """

    parser_classes = (MultiPartParser, FormParser)
    permission_classes = [IsAuthenticated]

    # Instance partagée — initialisée une seule fois au premier appel
    _validateur: ValidateurDocumentCNI = None

    @classmethod
    def _get_validateur(cls) -> ValidateurDocumentCNI:
        if cls._validateur is None:
            cls._validateur = ValidateurDocumentCNI()
        return cls._validateur

    def post(self, request):
        serializer = KYCRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        image_file = serializer.validated_data['image']
        donnees_ocr = serializer.validated_data.get('donnees_ocr')

        # Décoder l'image en mémoire (pas d'écriture sur disque)
        file_bytes = np.frombuffer(image_file.read(), dtype=np.uint8)
        image = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)

        if image is None:
            logger.warning("Image soumise non décodable par OpenCV.")
            return Response(
                {'erreur': "Format d'image non supporté. Utilisez JPG ou PNG."},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY
            )

        logger.info(
            "Validation CNI démarrée | user=%s | ocr=%s",
            request.user,
            bool(donnees_ocr)
        )

        resultats = self._get_validateur().valider_document_complet_from_frame(
            image, donnees_ocr
        )

        logger.info(
            "Validation CNI terminée | statut=%s | score=%.1f%%",
            resultats['statut_global'],
            resultats['score_acceptation']
        )

        return Response(resultats, status=status.HTTP_200_OK)
