from django.contrib import admin
from django.urls import include, path

from website_BISPro.views import landing_page

urlpatterns = [
    path('admin/', admin.site.urls),
    path('location/', include('Location.urls')),
    path('', landing_page, name='landing_page'),
]