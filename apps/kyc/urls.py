from django.urls import path

from .views import ValiderDocumentView

app_name = 'kyc'

urlpatterns = [
    path('valider/', ValiderDocumentView.as_view(), name='valider-document'),
]
