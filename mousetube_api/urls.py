"""
Created by Nicolas Torquet at 15/11/2023
torquetn@igbmc.fr
Copyright: CNRS - INSERM - UNISTRA - ICS - IGBMC
CNRS - Mouse Clinical Institute
PHENOMIN, CNRS UMR7104, INSERM U964, Université de Strasbourg
Code under GPL v3.0 licence

URL configuration for mousetube_api project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

import os

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.urls import include, path
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerSplitView
from rest_framework.routers import DefaultRouter

from .account_views import CustomUserViewSet
from .news_views import (
    HomeNewsView,
    NewsAdminViewSet,
    NewsDetailView,
    NewsListView,
)
from .profile_views import MyDataView, MyStatsView, UnlinkOrcidView
from .review import ReviewDecisionView, ReviewListView, ReviewSummaryView
from .two_factor_views import (
    TwoFactorConfirmView,
    TwoFactorDisableView,
    TwoFactorEnableConfirmView,
    TwoFactorEnableView,
    TwoFactorSetupView,
    TwoFactorStatusView,
)
from .views import (
    AnimalProfileViewSet,
    ContactViewSet,
    CountryAPIView,
    DatasetDownloadView,
    DatasetViewSet,
    FavoriteViewSet,
    FileAPIView,
    FileDetailAPIView,
    FileDownloadView,
    FileFilterOptionsView,
    FileRecordDownloadView,
    FileUploadAsyncView,
    FileZenodoFilesView,
    HardwareAPIView,
    HardwareDetailAPIView,
    LaboratoryAPIView,
    LinkOrcidView,
    LogoutEverywhereView,
    OntologySearchView,
    ProtocolViewSet,
    PublicIndexView,
    PublishSessionView,
    RecordingSessionViewSet,
    ReferenceAPIView,
    ReferenceDetailAPIView,
    RepositoryAPIView,
    SchemaDetailView,
    SoftwareVersionViewSet,
    SoftwareViewSet,
    SpeciesViewSet,
    StrainViewSet,
    StudyViewSet,
    SubjectViewSet,
    TrackPageView,
    UserProfileDetailAPIView,
    UserProfileListAPIView,
    app_version,
    auto_publish_view,
    file_images,
    file_task_status,
    file_usv_detections,
    get_task_status,
    link_check_view,
    personal_email_domains,
    repository_metadata_payload,
    repository_metadata_schema,
    upload_limit,
    usv_detection_detail,
    usv_detection_preview,
    usv_tools,
)

router = DefaultRouter()
auth_router = DefaultRouter()  # same routes as djoser.urls, with our activation step
auth_router.register("users", CustomUserViewSet, basename="user")
router.register(r"protocol", ProtocolViewSet, basename="protocol")
router.register(
    r"recording-session", RecordingSessionViewSet, basename="recording-session"
)
router.register(r"species", SpeciesViewSet, basename="species")
router.register(r"strain", StrainViewSet, basename="strain")
router.register(r"animalprofile", AnimalProfileViewSet, basename="animalprofile")
router.register(r"subject", SubjectViewSet, basename="subject")
router.register(r"laboratory", LaboratoryAPIView, basename="laboratory")
router.register(
    r"software-version", SoftwareVersionViewSet, basename="software-version"
)
router.register(r"study", StudyViewSet, basename="study")
router.register(r"software", SoftwareViewSet, basename="software")
router.register(r"favorite", FavoriteViewSet, basename="favorite")
router.register(r"dataset", DatasetViewSet, basename="dataset")
router.register(r"contact", ContactViewSet, basename="contact")
router.register(r"news-admin", NewsAdminViewSet, basename="news-admin")

urlpatterns = [
    path(
        "admin/stats/",
        staff_member_required(serve),
        {
            "document_root": os.path.join(settings.BASE_DIR, "logs"),
            "path": "latest.html",
        },
        name="admin-stats",
    ),
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("api/repository/", RepositoryAPIView.as_view(), name="repository"),
    path(
        "api/repository/<int:repo_id>/schema/",
        repository_metadata_schema,
        name="repository-metadata-schema",
    ),
    path(
        "api/repository/<int:repository_id>/sessions/<int:recording_session_id>/payload/",
        repository_metadata_payload,
        name="repository-metadata-payload",
    ),
    path("api/reference/", ReferenceAPIView.as_view(), name="reference"),
    path(
        "api/reference/<int:pk>/",
        ReferenceDetailAPIView.as_view(),
        name="reference-detail",
    ),
    path("api/user_profile/", UserProfileListAPIView.as_view(), name="user_profile"),
    path(
        "api/user_profile/<int:pk>/",
        UserProfileDetailAPIView.as_view(),
        name="user_profile-detail",
    ),
    path("api/news/", NewsListView.as_view(), name="news"),
    path("api/news/home/", HomeNewsView.as_view(), name="news-home"),
    path("api/news/<int:pk>/", NewsDetailView.as_view(), name="news-detail"),
    path("api/public-index/", PublicIndexView.as_view(), name="public-index"),
    path("api/file/", FileAPIView.as_view(), name="file"),
    path("api/file/<int:file_id>/status/", file_task_status, name="file-status"),
    path("api/file/upload_async/", FileUploadAsyncView.as_view(), name="file-upload"),
    path("api/file/upload-limit/", upload_limit, name="file-upload-limit"),
    path("api/version/", app_version, name="app-version"),
    path("api/admin/link-check/", link_check_view, name="link-check"),
    path(
        "api/recording-session/<int:pk>/auto-publish/",
        auto_publish_view,
        name="auto-publish",
    ),
    path("api/usv-detection/tools/", usv_tools, name="usv-tools"),
    path("api/usv-detection/preview/", usv_detection_preview, name="usv-preview"),
    path("api/usv-detection/<int:pk>/", usv_detection_detail, name="usv-detection"),
    path("api/file/<int:file_id>/images/", file_images, name="file-images"),
    path(
        "api/file/<int:file_id>/usv-detections/",
        file_usv_detections,
        name="file-usv-detections",
    ),
    path(
        "api/file/publish_session/",
        PublishSessionView.as_view(),
        name="publish-session",
    ),
    path("api/recording-session/get_task_status", get_task_status, name="file-status"),
    path("api/hardware/", HardwareAPIView.as_view(), name="hardware"),
    path(
        "api/hardware/<int:pk>/",
        HardwareDetailAPIView.as_view(),
        name="hardware-detail",
    ),
    path("api/country/", CountryAPIView.as_view(), name="country"),
    path("api/ontology/search/", OntologySearchView.as_view(), name="ontology-search"),
    path(
        "api/personal-email-domains/",
        personal_email_domains,
        name="personal-email-domains",
    ),
    path("api/review/", ReviewSummaryView.as_view(), name="review-summary"),
    path("api/review/<str:kind>/", ReviewListView.as_view(), name="review-list"),
    path(
        "api/review/<str:kind>/decision/",
        ReviewDecisionView.as_view(),
        name="review-decision",
    ),
    path("api/file/filters/", FileFilterOptionsView.as_view(), name="file-filters"),
    path(
        "api/file/<int:pk>/download/", FileDownloadView.as_view(), name="file-download"
    ),
    path(
        "api/file/<int:pk>/zenodo-files/",
        FileZenodoFilesView.as_view(),
        name="file-zenodo-files",
    ),
    path(
        "api/file/<int:pk>/record-download/",
        FileRecordDownloadView.as_view(),
        name="file-record-download",
    ),
    path(
        "api/dataset/<int:pk>/download/",
        DatasetDownloadView.as_view(),
        name="dataset-download",
    ),
    path("api/file/<int:pk>/", FileDetailAPIView.as_view(), name="file-detail"),
    path("api/track-page/", TrackPageView.as_view(), name="track-page"),
    path(
        "api/schema/<str:filename>/", SchemaDetailView.as_view(), name="schema-detail"
    ),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "swagger/",
        SpectacularSwaggerSplitView.as_view(
            url_name="schema", template_name="swagger_ui.html"
        ),  # no inline script: CSP
        name="swagger-ui",
    ),
    path("auth/", include(auth_router.urls)),
    path("auth/logout_all/", LogoutEverywhereView.as_view(), name="logout-everywhere"),
    path("auth/2fa/setup/", TwoFactorSetupView.as_view(), name="two-factor-setup"),
    path(
        "auth/2fa/confirm/", TwoFactorConfirmView.as_view(), name="two-factor-confirm"
    ),
    path("auth/2fa/status/", TwoFactorStatusView.as_view(), name="two-factor-status"),
    path("auth/2fa/enable/", TwoFactorEnableView.as_view(), name="two-factor-enable"),
    path(
        "auth/2fa/enable/confirm/",
        TwoFactorEnableConfirmView.as_view(),
        name="two-factor-enable-confirm",
    ),
    path(
        "auth/2fa/disable/", TwoFactorDisableView.as_view(), name="two-factor-disable"
    ),
    path("auth/", include("djoser.urls.jwt")),
    path("accounts/", include("allauth.socialaccount.urls")),
    path("accounts/", include("allauth.urls")),
    path("api/link-orcid/", LinkOrcidView.as_view(), name="link-orcid"),
    path("api/unlink-orcid/", UnlinkOrcidView.as_view(), name="unlink-orcid"),
    path("api/my-stats/", MyStatsView.as_view(), name="my-stats"),
    path("api/my-data/", MyDataView.as_view(), name="my-data"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
