from django.urls import path

from .views import (
    ImportacionConfirmarView,
    ImportacionInicioView,
    ImportacionPanelView,
    ImportacionPlantillaView,
)

app_name = "importacion"

urlpatterns = [
    path("", ImportacionInicioView.as_view(), name="inicio"),
    path("<slug:tipo>/", ImportacionPanelView.as_view(), name="panel"),
    path("<slug:tipo>/plantilla/", ImportacionPlantillaView.as_view(), name="plantilla"),
    path("<slug:tipo>/confirmar/", ImportacionConfirmarView.as_view(), name="confirmar"),
]
