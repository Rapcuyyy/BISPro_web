from django.urls import path

from . import views

app_name = "location"

urlpatterns = [
    path("", views.peta, name="peta"),
    path("api/toko/", views.daftar_toko, name="api_toko"),
    path("api/pemasok/", views.daftar_pemasok, name="api_pemasok"),
    path("api/konsumen/", views.daftar_konsumen, name="api_konsumen"),
    path("api/pilot/", views.daftar_pilot, name="api_pilot"),
    path("api/qc/", views.daftar_qc, name="api_qc"),
    path("api/terdekat/", views.terdekat, name="api_terdekat"),
]
