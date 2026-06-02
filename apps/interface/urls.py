from django.urls import path

from .views import AnalyserDocumentView, DemoPageView

app_name = 'interface'

urlpatterns = [
    path('', DemoPageView.as_view(), name='demo'),
    path('analyser/', AnalyserDocumentView.as_view(), name='analyser'),
]
