import json
from rest_framework import serializers
from django.conf import settings


class KYCRequestSerializer(serializers.Serializer):
    """
    Payload d'entrée pour la validation d'une CNI ivoirienne.

    Champs :
      - image       : fichier image (JPG / PNG), obligatoire
      - donnees_ocr : JSON des données OCR extraites, optionnel
    """

    image = serializers.ImageField(
        help_text="Photo de la CNI ivoirienne (JPG/PNG)."
    )
    donnees_ocr = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "JSON des données OCR : nom, prenoms, date_naissance (JJ/MM/AAAA), "
            "nni (CI + 11 chiffres), sexe (M/F), nationalite, lieu_naissance, "
            "date_expiration (JJ/MM/AAAA), confidences (dict de scores 0-1)."
        )
    )

    def validate_image(self, value):
        max_bytes = getattr(settings, 'KYC_MAX_IMAGE_SIZE_MB', 10) * 1024 * 1024
        if value.size > max_bytes:
            raise serializers.ValidationError(
                f"L'image dépasse la taille maximale autorisée "
                f"({settings.KYC_MAX_IMAGE_SIZE_MB} MB)."
            )
        return value

    def validate_donnees_ocr(self, value):
        if value and value.strip():
            try:
                parsed = json.loads(value)
                if not isinstance(parsed, dict):
                    raise serializers.ValidationError(
                        "donnees_ocr doit être un objet JSON (dictionnaire)."
                    )
                return parsed
            except json.JSONDecodeError:
                raise serializers.ValidationError(
                    "donnees_ocr n'est pas un JSON valide."
                )
        return None
