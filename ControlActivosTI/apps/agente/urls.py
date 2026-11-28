from django.urls import path

from .views import (
    EquipoAgenteDesvincularView,
    EquipoAgenteDetailView,
    EquipoAgenteIgnorarView,
    EquipoAgenteListView,
    EquipoAgenteSincronizarActivoView,
    EquipoAgenteVincularView,
)

app_name = "agente"

urlpatterns = [
    path("", EquipoAgenteListView.as_view(), name="lista"),
    path("<int:pk>/", EquipoAgenteDetailView.as_view(), name="detalle"),
    path("<int:pk>/vincular/", EquipoAgenteVincularView.as_view(), name="vincular"),
    path("<int:pk>/desvincular/", EquipoAgenteDesvincularView.as_view(), name="desvincular"),
    path("<int:pk>/ignorar/", EquipoAgenteIgnorarView.as_view(), name="ignorar"),
    path("<int:pk>/sincronizar/", EquipoAgenteSincronizarActivoView.as_view(), name="sincronizar"),
]
