"""
Created by Nicolas Torquet at 27/10/2023
torquetn@igbmc.fr
Copyright: CNRS - INSERM - UNISTRA - ICS - IGBMC
CNRS - Mouse Clinical Institute
PHENOMIN, CNRS UMR7104, INSERM U964, Université de Strasbourg
Code under GPL v3.0 licence
"""

import asyncio
import hashlib
import json
import ntpath
import os
import shutil
import uuid

import django_filters
from celery.result import AsyncResult
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.contenttypes.models import ContentType
from django.core import signing
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db.models import (
    BooleanField,
    Case,
    Count,
    Exists,
    F,
    IntegerField,
    Max,
    OuterRef,
    Prefetch,
    Q,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Cast
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.text import get_valid_filename
from django.utils.timezone import now
from django_countries import countries
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
)
from kombu.exceptions import OperationalError
from rest_framework import filters, permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import GenericAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import (
    AllowAny,
    IsAdminUser,
    IsAuthenticated,
)
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle, ScopedRateThrottle
from rest_framework.views import APIView

from mousetube_api.tasks import (
    check_dead_links,
    delete_file_from_repository,
    export_page_views,
    process_file,
    publish_session_deposition,
)
from mousetube_api.utils import link_check, ontologies, usv
from mousetube_api.utils.dataset_metadata import (
    build_dataset_metadata,
    visible_sessions,
)
from mousetube_api.utils.email_domains import PERSONAL_EMAIL_DOMAINS
from mousetube_api.utils.file_handler import (
    UploadError,
    get_progress,
    purge_temp_files,
    release_upload,
    remove_temp,
    reserve_upload,
    upload_room,
)
from mousetube_api.utils.moderation import (
    SESSION_PUBLIC,
    pending_summary,
)
from mousetube_api.utils.orcid_proof import read_orcid_proof
from mousetube_api.utils.publication import (
    MAX_APPROVED_PAYLOAD,
    approve_auto_publish,
    reset_auto_publish,
)
from mousetube_api.utils.repository import (
    build_repository_metadata_payload,
    default_repository,
    get_repository_metadata_schema,
)
from mousetube_api.utils.session_rights import session_rights
from mousetube_api.utils.sessions import revoke_sessions
from mousetube_api.utils.zenodo_files import (
    ZenodoBusy,
    ZenodoUnavailable,
    file_url,
    iter_zip,
    match_name,
    name_in,
    record_files,
    record_of,
)

from .celery import app
from .models import (
    AnimalProfile,
    Contact,
    Dataset,
    Favorite,
    File,
    Hardware,
    Laboratory,
    PageView,
    Protocol,
    RecordingSession,
    Reference,
    Repository,
    Software,
    SoftwareVersion,
    Species,
    Strain,
    Study,
    Subject,
    UserProfile,
    UsvDetection,
)
from .serializers import (
    AnimalProfileSerializer,
    ContactSerializer,
    DatasetSerializer,
    FavoriteSerializer,
    FileImagesSerializer,
    FileNestedSerializer,
    FileSerializer,
    HardwareSerializer,
    LaboratorySerializer,
    PageViewSerializer,
    ProtocolSerializer,
    RecordingSessionSerializer,
    ReferenceSerializer,
    RepositorySerializer,
    SoftwareSerializer,
    SoftwareVersionSerializer,
    SpeciesSerializer,
    StrainSerializer,
    StudySerializer,
    SubjectSerializer,
    TrackPageSerializer,
    UserProfileSerializer,
    UsvDetectionCallsSerializer,
    UsvDetectionSerializer,
)


# ----------------------------
# Link ORCID
# ----------------------------
@extend_schema(
    request=None,
    responses={200: dict, 400: dict, 409: dict},
)
class LinkOrcidView(APIView):
    permission_classes = [IsAuthenticated]

    """
        Link an ORCID iD to the currently authenticated user.

        This endpoint is used after an ORCID OAuth2 authentication with the
        `process=connect` flag to associate the ORCID iD with an existing account.

        Behavior:
        - Validates that an ORCID iD is provided.
        - Returns an error if the ORCID is already linked to another user.
        - Returns an error if the current user already has a different ORCID set.
        - If valid:
            - Links the ORCID to the user's profile.
            - Sets the user's first and last name if those fields are still empty.

        Returns:
            - 200 OK with {"status": "linked"} if the association is successful.
            - 400 Bad Request or 409 Conflict on validation errors.

        Example error responses:
            - {"error": "Missing ORCID"}
            - {"error": "This ORCID is already linked to another user."}
            - {"error": "ORCID already linked to this account."}
    """

    def post(self, request):
        try:
            # Only an iD proven by the ORCID login is accepted, never a free-text one.
            orcid = read_orcid_proof(request.data.get("orcid_proof", ""))
        except signing.BadSignature:
            orcid = ""
        first_name = request.data.get("firstName", "").strip()
        last_name = request.data.get("lastName", "").strip()
        user = request.user

        if not orcid:
            return Response(
                {"error": "Missing or expired ORCID proof"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ORCID already bind to another user
        if UserProfile.objects.filter(orcid=orcid).exclude(user=user).exists():
            return Response(
                {"error": "This ORCID is already linked to another user."},
                status=status.HTTP_409_CONFLICT,
            )

        profile, _ = UserProfile.objects.get_or_create(user=user)

        # Forbid ORCID modifification if already exist
        if profile.orcid and profile.orcid != orcid:
            return Response(
                {"error": "ORCID already linked to this account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if first_name and not user.first_name:
            user.first_name = first_name
        if last_name and not user.last_name:
            user.last_name = last_name
        user.save()
        profile.orcid = orcid
        profile.save()

        return Response({"status": "linked"}, status=status.HTTP_200_OK)


# ----------------------------
# Pagination
# ----------------------------
class FilePagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


# ----------------------------
# Permissions
# ----------------------------
def visible_to(queryset, user):
    """Published objects and the user's own (administrators see everything)."""
    if user.is_staff:
        return queryset
    condition = Q(status="validated")
    if user.is_authenticated:
        condition |= Q(created_by=user)
    return queryset.filter(condition)


def can_change(user, obj):
    """The creator of an object, or an administrator."""
    return user.is_staff or obj.created_by_id == user.id


class IsCreatorOrReadOnly(permissions.BasePermission):
    """
    Custom permission to only allow the creator of an object to edit or delete it.
    """

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.user.is_staff:
            return True  # administrators moderate: they may change or remove anything
        if obj.created_by != request.user:
            return False
        if isinstance(obj, RecordingSession):  # see utils/session_rights.py
            return (
                request.method != "DELETE"
                or session_rights(obj, request.user)["can_delete"]
            )
        status = getattr(obj, "status", None)
        if status == "validated":
            return False  # validated by an administrator: it can no longer be changed
        # an entry that waits for a review is not deleted by its owner
        return not (request.method == "DELETE" and status == "waiting validation")


# ----------------------------
# Ontology terms (autocomplete of the fields that have a vocabulary)
# ----------------------------
class OntologySearchView(APIView):
    """GET /api/ontology/search/?field=sex&q=male -> terms of that field's vocabulary.

    Signed-in users only and rate limited: the server asks the vocabulary service for them.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ontology"

    def get(self, request):
        field = request.query_params.get("field", "")
        if field not in ontologies.FIELDS:
            return Response(
                {"field": f"One of: {', '.join(sorted(ontologies.FIELDS))}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            terms = ontologies.search(
                field,
                request.query_params.get("q", ""),
                ontology=request.query_params.get("ontology"),
            )
        except ontologies.OntologyError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(
            {
                "vocabulary": ontologies.FIELDS[field]["name"],
                "results": terms,
            }
        )


# ----------------------------
# Country
# ----------------------------
@extend_schema(
    request=None,
    responses={200: dict},
)
class CountryAPIView(APIView):
    def get(self, request, *args, **kwargs):
        return Response(countries)


# ----------------------------
# Laboratory
# ----------------------------
class LaboratoryAPIView(viewsets.ModelViewSet):
    serializer_class = LaboratorySerializer

    def get_queryset(self):
        request = self.request
        user = request.user
        search_query = request.GET.get("search", "")
        status_query = request.GET.get("status", "")

        queryset = Laboratory.objects.all().order_by("name")

        queryset = visible_to(queryset, user)
        if status_query and user.is_authenticated:
            queryset = queryset.filter(status=status_query)

        if search_query:
            search_fields = ["name", "unit", "institution", "address", "status"]
            search_q = Q()
            for field in search_fields:
                search_q |= Q(**{f"{field}__icontains": search_query})
            queryset = queryset.filter(search_q)

        if user.is_authenticated:
            favorite_ids = Favorite.objects.filter(
                user=user,
                content_type=ContentType.objects.get_for_model(Laboratory),
            ).values_list("object_id", flat=True)

            queryset = queryset.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            ).order_by(
                F("is_favorite").desc(),
                F("status").desc(),
                F("name").asc(nulls_last=True),
            )
        else:
            queryset = queryset.order_by("name")

        return queryset

    def get_permissions(self):
        if self.action == "create":
            return [permissions.IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [permissions.IsAuthenticated(), IsCreatorOrReadOnly()]
        # list / retrieve
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


# ----------------------------
# Personal e-mail domains (for the registration form)
# ----------------------------
@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes([AllowAny])
def personal_email_domains(request):
    """Same list the API enforces, so the website can warn before submitting."""
    return Response(
        {
            "enforced": settings.REQUIRE_INSTITUTIONAL_EMAIL,
            "domains": sorted(PERSONAL_EMAIL_DOMAINS),
        }
    )


# ----------------------------
# Repository
# ----------------------------
class RepositoryAPIView(APIView):
    serializer_class = RepositorySerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="search", description="text search", required=False, type=str
            ),
        ]
    )
    def get(self, request, *args, **kwargs):
        search_query = request.GET.get("search", "")
        repositories = Repository.objects.all()

        # Search
        if search_query:
            search_fields = [
                "name",
                "description",
                "area",
                "url",
            ]
            search_q = Q()
            for field in search_fields:
                search_q |= Q(**{f"{field}__icontains": search_query})
            repositories = repositories.filter(search_q)

        repositories = repositories.order_by(F("name").asc(nulls_last=True))
        paginator = FilePagination()
        paginated_repositories = paginator.paginate_queryset(repositories, request)
        serializer = self.serializer_class(paginated_repositories, many=True)
        return paginator.get_paginated_response(serializer.data)


@api_view(["GET"])
def repository_metadata_schema(request, repo_id):
    """
    Return the metadata schema for a given repository.
    """
    repository = get_object_or_404(Repository, id=repo_id)
    try:
        schema = get_repository_metadata_schema(repository)
    except NotImplementedError as e:
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    return Response(schema)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def repository_metadata_payload(request, repository_id: int, recording_session_id: int):
    """
    Return the metadata payload for a given repository and recording session.
    """
    try:
        repository = Repository.objects.get(pk=repository_id)
    except Repository.DoesNotExist:
        return Response(
            {"error": "Repository not found."}, status=status.HTTP_404_NOT_FOUND
        )

    try:
        recording_session = RecordingSession.objects.get(pk=recording_session_id)
    except RecordingSession.DoesNotExist:
        return Response(
            {"error": "Recording session not found."}, status=status.HTTP_404_NOT_FOUND
        )

    if recording_session.created_by != request.user and not request.user.is_staff:
        return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)

    files = File.objects.filter(recording_session=recording_session).exclude(
        status__in=["pending", "processing", "error"]
    )

    if not files.exists():
        return Response(
            {"error": "No valid files for this session."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        payload = build_repository_metadata_payload(
            repository, recording_session, files
        )
    except NotImplementedError as e:
        return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    return Response(payload, status=status.HTTP_200_OK)


# ----------------------------
# Reference
# ----------------------------
@extend_schema(
    request=ReferenceSerializer,
    responses={200: ReferenceSerializer(many=True), 201: ReferenceSerializer},
)
class ReferenceAPIView(GenericAPIView):
    serializer_class = ReferenceSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [permissions.IsAuthenticated()]
        elif self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [permissions.IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def get_queryset(self):
        search_query = self.request.GET.get("search", "")
        status_query = self.request.GET.get("status", "")

        queryset = Reference.objects.all().order_by("name")

        queryset = visible_to(queryset, self.request.user)
        if status_query and self.request.user.is_authenticated:
            queryset = queryset.filter(status=status_query)

        if search_query:
            search_fields = ["name", "description", "doi", "status"]
            search_q = Q()
            for field in search_fields:
                search_q |= Q(**{f"{field}__icontains": search_query})
            queryset = queryset.filter(search_q)

        if self.request.user.is_authenticated:
            favorite_ids = Favorite.objects.filter(
                user=self.request.user,
                content_type=ContentType.objects.get_for_model(Reference),
            ).values_list("object_id", flat=True)

            queryset = queryset.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            ).order_by(
                F("is_favorite").desc(),
                F("status").desc(),
                F("name").asc(nulls_last=True),
            )
        else:
            queryset = queryset.order_by("name")

        return queryset

    def get(self, request, *args, **kwargs):
        paginator = FilePagination()
        queryset = self.get_queryset()
        paginated_queryset = paginator.paginate_queryset(queryset, request)
        serializer = self.serializer_class(paginated_queryset, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)  # with the request context
        if serializer.is_valid():
            serializer.save(created_by=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ----------------------------
# Reference (detail : get / put / delete)
# ----------------------------
@extend_schema(
    request=ReferenceSerializer,
    responses={200: ReferenceSerializer, 204: None},
)
class ReferenceDetailAPIView(GenericAPIView):
    serializer_class = ReferenceSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsCreatorOrReadOnly]

    def get_object(self, pk):
        reference = get_object_or_404(
            visible_to(Reference.objects.all(), self.request.user), pk=pk
        )
        # a hand-made lookup does not check the object permission by itself
        self.check_object_permissions(self.request, reference)
        return reference

    def get(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        serializer = self.serializer_class(instance, context={"request": request})
        return Response(serializer.data)

    def put(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        serializer = self.serializer_class(
            instance, data=request.data, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        serializer = self.serializer_class(
            instance, data=request.data, partial=True, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, *args, **kwargs):
        instance = self.get_object(pk)
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ----------------------------
# UserProfile
# ----------------------------
class UserProfileListAPIView(GenericAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="api_user_profile_list_get")
    def get(self, request, *args, **kwargs):
        # an account created before the profile existed has none: make it on first use
        UserProfile.objects.get_or_create(user=request.user)
        queryset = UserProfile.objects.all()
        if not request.user.is_staff:  # profiles expose e-mails: own profile only
            queryset = queryset.filter(user=request.user)
        user_id = request.query_params.get("user_id")
        if user_id:
            queryset = queryset.filter(user__id=user_id)
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class UserProfileDetailAPIView(GenericAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="api_user_profile_detail_patch")
    def patch(self, request, *args, **kwargs):
        profile_id = kwargs.get("pk")
        if not profile_id:
            return Response(
                {"detail": "UserProfile id required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_profile = get_object_or_404(UserProfile, id=profile_id)
        if user_profile.user != request.user:
            return Response(
                {"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN
            )

        serializer = self.serializer_class(
            user_profile, data=request.data, partial=True
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        else:
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


def filter_catalog(qs, request, used_in):
    """The filters the catalog lists (software, hardware) share, from the query string:
    `type` (comma separated), `used` (in a shared or published session), `documented`
    (has references) and, when signed in, `favorites` and `mine`."""
    get = request.GET
    types = [v.strip() for v in get.get("type", "").split(",") if v.strip()]
    if types:
        qs = qs.filter(type__in=types)
    if get.get("used") == "1":
        used = Q()
        for path in used_in:
            used |= Q(**{f"{path}__status__in": SESSION_PUBLIC})
        qs = qs.filter(used)
    if get.get("documented") == "1":
        qs = qs.filter(references__isnull=False)
    if request.user.is_authenticated:
        if get.get("favorites") == "1":
            qs = qs.filter(
                id__in=Favorite.objects.filter(
                    user=request.user,
                    content_type=ContentType.objects.get_for_model(qs.model),
                ).values_list("object_id", flat=True)
            )
        if get.get("mine") == "1":
            qs = qs.filter(created_by=request.user)
    return qs.distinct()


# ----------------------------
# Hardware
# ----------------------------
class HardwareAPIView(GenericAPIView):
    serializer_class = HardwareSerializer
    queryset = Hardware.objects.all().order_by("name")

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    @extend_schema(
        operation_id="api_hardware_list",
        parameters=[
            OpenApiParameter(
                name="search", description="text search", required=False, type=str
            ),
            OpenApiParameter(
                name="filter", description="filter by type", required=False, type=str
            ),
            OpenApiParameter(
                name="status", description="filter by status", required=False, type=str
            ),
        ],
    )
    def get(self, request, *args, **kwargs):
        search_query = request.GET.get("search", "")
        filter_query = request.GET.get("filter", "")
        status_query = request.GET.get("status", "")
        hardware = Hardware.objects.all().order_by("name")

        hardware = visible_to(hardware, request.user)
        if status_query and request.user.is_authenticated:
            hardware = hardware.filter(status=status_query)

        # Search
        if search_query:
            search_fields = [
                "name",
                "type",
                "made_by",
                "references__name",
                "description",
                "status",
            ]
            search_q = Q()
            for field in search_fields:
                search_q |= Q(**{f"{field}__icontains": search_query})
            hardware = hardware.filter(search_q)

        # Filter by type

        ALLOWED_FILTERS = ["microphone", "speaker", "soundcard", "amplifier"]

        if filter_query and filter_query in ALLOWED_FILTERS:
            hardware = hardware.filter(type=filter_query)
        hardware = filter_catalog(
            hardware,
            request,
            [
                "recording_sessions_as_soundcard",
                "recording_sessions_as_speaker",
                "recording_sessions_as_amplifier",
                "recording_sessions_as_microphone",
            ],
        )

        if request.user.is_authenticated:
            favorite_ids = Favorite.objects.filter(
                user=request.user,
                content_type=ContentType.objects.get_for_model(Hardware),
            ).values_list("object_id", flat=True)

            # Annoter les favoris et trier dessus
            hardware = hardware.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            ).order_by(F("is_favorite").desc(), F("name").asc(nulls_last=True))
        else:
            hardware = hardware.order_by(F("name").asc(nulls_last=True))

        hardware = hardware.order_by(F("name").asc(nulls_last=True))
        paginator = FilePagination()
        paginated_hardware = paginator.paginate_queryset(hardware, request)
        serializer = self.serializer_class(paginated_hardware, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)  # with the request context
        if serializer.is_valid():
            hardware = serializer.save(created_by=request.user)
            return Response(
                self.get_serializer(hardware).data, status=status.HTTP_201_CREATED
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ----------------------------
# HardwareDetail
# ----------------------------
class HardwareDetailAPIView(GenericAPIView):
    serializer_class = HardwareSerializer

    def get_permissions(self):
        if self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [AllowAny()]

    def get_hardware(self, request, pk):
        # drafts are private; the object permission is NOT automatic with a hand-made
        # lookup: without this call anybody could change or delete any hardware
        hardware = get_object_or_404(
            visible_to(Hardware.objects.all(), request.user), pk=pk
        )
        self.check_object_permissions(request, hardware)
        return hardware

    def get(self, request, pk, *args, **kwargs):
        hardware = self.get_hardware(request, pk)
        serializer = self.serializer_class(hardware, context={"request": request})
        return Response(serializer.data)

    def put(self, request, pk, *args, **kwargs):
        hardware = self.get_hardware(request, pk)
        serializer = self.serializer_class(
            hardware, data=request.data, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, *args, **kwargs):
        hardware = self.get_hardware(request, pk)
        serializer = self.serializer_class(
            hardware, data=request.data, partial=True, context={"request": request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, *args, **kwargs):
        hardware = self.get_hardware(request, pk)
        hardware.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ----------------------------
# Subject
# ----------------------------
class SubjectViewSet(viewsets.ModelViewSet):
    queryset = Subject.objects.all()
    serializer_class = SubjectSerializer

    def get_queryset(self):
        # the animals of a file of a draft are private to its author, like the file
        user = self.request.user
        if user.is_staff:
            return Subject.objects.all().order_by("name")
        visible = Q(files_m2m_temp__recording_session__status__in=SESSION_PUBLIC)
        if user.is_authenticated:
            visible |= Q(created_by=user) | Q(
                files_m2m_temp__recording_session__created_by=user
            )
        return Subject.objects.filter(visible).distinct().order_by("name")

    def get_permissions(self):
        if self.action == "create":
            return [IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


# ----------------------------
# Protocol
# ----------------------------
class ProtocolPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


def get_protocol_ct():
    Protocol = apps.get_model("mousetube_api", "Protocol")
    return ContentType.objects.get_for_model(Protocol)


class ProtocolViewSet(viewsets.ModelViewSet):
    queryset = Protocol.objects.all()
    serializer_class = ProtocolSerializer
    filter_backends = [filters.SearchFilter, DjangoFilterBackend]
    search_fields = ["name"]
    filterset_fields = [
        "animals_sex",
        "animals_age",
        "animals_housing",
        "context_number_of_animals",
        "context_duration",
        "context_cage",
        "context_bedding",
        "context_light_cycle",
        "status",
    ]
    pagination_class = ProtocolPagination

    def get_permissions(self):
        if self.action == "create":
            return [permissions.IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [permissions.IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def get_queryset(self):
        user = self.request.user
        ordering = self.request.query_params.get("ordering")

        qs = visible_to(Protocol.objects.all(), user)  # validated ones and one's own

        if user.is_authenticated:
            favorite_subquery = Favorite.objects.filter(
                user=user, content_type=get_protocol_ct(), object_id=OuterRef("pk")
            )
            qs = qs.annotate(
                is_favorite_int=Cast(Exists(favorite_subquery), IntegerField())
            )
            if ordering:
                ordering_fields = []
                for field in ordering.split(","):
                    field = field.strip()
                    if field.lstrip("-") in ["name", "created_at", "is_favorite_int"]:
                        ordering_fields.append(field)
                if ordering_fields:
                    qs = qs.order_by(*ordering_fields)
                else:
                    qs = qs.order_by("-is_favorite_int", "name")
            else:
                qs = qs.order_by("-is_favorite_int", "name")
        else:
            if ordering:
                ordering_fields = []
                for field in ordering.split(","):
                    field = field.strip()
                    if field.lstrip("-") in ["name", "created_at"]:
                        ordering_fields.append(field)
                if ordering_fields:
                    qs = qs.order_by(*ordering_fields)
                else:
                    qs = qs.order_by("name")
            else:
                qs = qs.order_by("name")

        return qs

    def perform_create(self, serializer):
        SEX_MAP = {"male(s)": "M", "female(s)": "F", "male(s) & female(s)": "M+F"}
        AGE_MAP = {"pup": "P", "juvenile": "J", "adult": "A", "unspecified": "U"}
        HOUSING_MAP = {"grouped": "G", "isolated": "I", "grouped & isolated": "G+I"}
        DURATION_MAP = {
            "short term (<1h)": "S",
            "mid term (<1day)": "M",
            "long term (>=1day)": "L",
        }
        CAGE_MAP = {
            "unfamiliar test cage": "UC",
            "familiar test cage": "FC",
            "home cage": "HC",
        }
        BEDDING_MAP = {
            "bedding": "B",
            "no bedding": "NB",
        }
        LIGHT_MAP = {
            "day": "D",
            "night": "N",
            "both": "B",
        }
        validated_data = serializer.validated_data
        name = (
            f"{validated_data['context_number_of_animals']}{SEX_MAP[validated_data['animals_sex']]}"
            f"{AGE_MAP[validated_data['animals_age']]}{HOUSING_MAP[validated_data['animals_housing']]}_"
            f"{DURATION_MAP[validated_data['context_duration']]}_"
            f"{CAGE_MAP[validated_data['context_cage']]}{BEDDING_MAP[validated_data['context_bedding']]}{LIGHT_MAP[validated_data['context_light_cycle']]}"
        )

        # Check if a protocol with the same name already exists
        protocol, _created = Protocol.objects.get_or_create(
            name=name,
            defaults={
                **validated_data,
                "status": "validated",
                "created_by": self.request.user,
            },
        )

        # If the protocol already existed, do not create but return the existing object
        # (a protocol has no free text: it is validated whoever made it)
        if protocol.status != "validated":
            Protocol.objects.filter(pk=protocol.pk).update(status="validated")
            protocol.refresh_from_db()
        serializer.instance = protocol


# ----------------------------
# Species
# ----------------------------
class SpeciesViewSet(viewsets.ModelViewSet):
    queryset = Species.objects.all().order_by("name")
    serializer_class = SpeciesSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ["name"]

    def get_permissions(self):
        if self.action in ["create", "update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsAdminUser()]
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


# ----------------------------
# Strain
# ----------------------------
class StrainViewSet(viewsets.ModelViewSet):
    queryset = Strain.objects.all()
    serializer_class = StrainSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ["name"]

    def get_queryset(self):
        qs = visible_to(super().get_queryset(), self.request.user)
        user = self.request.user
        if user.is_authenticated:
            content_type = ContentType.objects.get_for_model(Strain)
            favorite_ids = Favorite.objects.filter(
                user=user, content_type=content_type
            ).values_list("object_id", flat=True)
            qs = qs.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(1)),
                    default=Value(0),
                    output_field=IntegerField(),
                )
            ).order_by("-is_favorite", "name")
        else:
            qs = qs.order_by("name")
        return qs

    def get_permissions(self):
        if self.action == "create":
            return [IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


# ----------------------------
# Animal Profile
# ----------------------------
class AnimalProfileFilter(django_filters.FilterSet):
    species = django_filters.CharFilter(
        field_name="strain__species__id", lookup_expr="iexact"
    )
    strain = django_filters.CharFilter(field_name="strain__id", lookup_expr="iexact")

    class Meta:
        model = AnimalProfile
        fields = [
            "sex",
            "age",
            "genotype",
            "status",
            "strain",
            "treatment",
            "diet",
            "species",
        ]


class AnimalProfileViewSet(viewsets.ModelViewSet):
    queryset = AnimalProfile.objects.all()
    serializer_class = AnimalProfileSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = AnimalProfileFilter
    search_fields = ["name"]
    # the columns of the table of choice that can sort it
    ORDER_COLUMNS = {
        "strain": "strain__name",
        "sex": "sex",
        "age": "age",
        "genotype": "genotype",
        "treatment": "treatment",
        "diet": "diet",
        "description": "description",
        "status": "status",
    }

    def get_queryset(self):
        qs = visible_to(super().get_queryset(), self.request.user)
        user = self.request.user
        if user.is_authenticated:
            content_type = ContentType.objects.get_for_model(AnimalProfile)
            favorite_ids = Favorite.objects.filter(
                user=user, content_type=content_type
            ).values_list("object_id", flat=True)

            qs = qs.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(1)),
                    default=Value(0),
                    output_field=IntegerField(),
                )
            )
            default_order = ("-is_favorite", "name")
        else:
            default_order = ("name",)
        # ?ordering=sex or ?ordering=-sex: the column the table is sorted on (then by name)
        column = self.request.GET.get("ordering", "")
        field = self.ORDER_COLUMNS.get(column.lstrip("-"))
        if field:
            return qs.order_by(f"-{field}" if column.startswith("-") else field, "name")
        return qs.order_by(*default_order)

    def get_permissions(self):
        if self.action == "create":
            return [IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
        self._reused = getattr(serializer, "reused", False)

    def create(self, request, *args, **kwargs):
        # 201 when a profile was made, 200 when a validated one already said the same
        answer = super().create(request, *args, **kwargs)
        if getattr(self, "_reused", False):
            answer.status_code = 200
        return answer


# ----------------------------
# Study
# ----------------------------
class StudyViewSet(viewsets.ModelViewSet):
    """The studies of a person are theirs: each one lists, picks and changes only its own (the
    administrators see all). They are not reviewed. Their names still show on the sessions that
    are shared, like the rest of what a session says about itself."""

    queryset = Study.objects.all().order_by("name")
    serializer_class = StudySerializer

    def get_queryset(self):
        user = self.request.user
        studies = Study.objects.all().order_by("name")
        return studies if user.is_staff else studies.filter(created_by=user)

    def get_permissions(self):
        if self.action in ["update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


# ----------------------------
# Recording Session
# ----------------------------
class RecordingSessionViewSet(viewsets.ModelViewSet):
    queryset = RecordingSession.objects.all().order_by("name")
    serializer_class = RecordingSessionSerializer
    permission_classes = [IsAuthenticated, IsCreatorOrReadOnly]

    filter_backends = [
        filters.SearchFilter,
        DjangoFilterBackend,
        filters.OrderingFilter,
    ]
    search_fields = ["name", "description"]
    filterset_fields = ["is_multiple", "laboratory", "status", "protocol"]
    ordering_fields = [
        "name",
        "date",
        "status",
        "protocol__name",
        "laboratory__name",
        "modified_at",
    ]
    ordering = ["name"]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def get_queryset(self):
        return (
            RecordingSession.objects.filter(created_by=self.request.user)
            .prefetch_related("publication_versions")
            .annotate(
                files_count=Count("file", distinct=True),
                first_doi=Max("file__doi"),
                files_to_deposit=Count(
                    "file",
                    filter=Q(file__doi__isnull=True) | Q(file__doi=""),
                    distinct=True,
                ),
            )
        )


# The facets of the list of files that describe the animals: filter name -> lookup on the
# animal profile (the animals of a file are those of its subjects or of its session)
ANIMAL_FACETS = {
    "species": "strain__species__name",
    "sex": "sex",
    "age": "age",
}


def visible_files(user):
    """The files `user` may see: those of a shared or published session, and their own."""
    files = File.objects.all()
    if user.is_staff:
        return files
    visible = Q(recording_session__status__in=SESSION_PUBLIC)
    if user.is_authenticated:
        visible |= Q(created_by=user) | Q(recording_session__created_by=user)
    return files.filter(visible)


def _is_true(value):
    """A checkbox sent in a form: "true", "on" or 1 (unchecked, or not sent, is false)."""
    return str(value).strip().lower() in ("1", "true", "on")


def _detection_payload(tool, calls, filename):
    return {
        "tool": tool,
        "label": usv.TOOLS[tool]["label"],
        "citation": usv.TOOLS[tool]["citation"],
        "reference": usv.TOOLS[tool]["reference"],
        "summary": usv.summarize(calls),
        "source": filename,
        "calls": calls,
    }


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes([AllowAny])
def usv_tools(request):
    """The detectors whose results can be added, with what they write and where they come from."""
    return Response(
        [
            {
                "tool": key,
                "label": value["label"],
                "color": value["color"],
                "formats": value["formats"],
                "help": value["help"],
                "citation": value["citation"],
                "reference": value["reference"],
            }
            for key, value in usv.TOOLS.items()
        ]
    )


@extend_schema(exclude=True)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def usv_detection_preview(request):
    """Read a result file and say what it holds, without keeping anything: the form shows it
    before the file is sent."""
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"error": "No file provided."}, status=400)
    try:
        calls = usv.read_result(
            request.data.get("tool", ""), upload.name, upload.read()
        )
    except usv.ResultError as exc:
        return Response({"error": str(exc)}, status=400)
    return Response(_detection_payload(request.data["tool"], calls, upload.name))


@extend_schema(exclude=True)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def file_usv_detections(request, file_id):
    """Add (or replace) the results of a detector for a file; only its creator does it."""
    file = get_object_or_404(File, pk=file_id)
    if not can_change(request.user, file):
        return Response(
            {"detail": "Only the creator of a file can add results to it."}, status=403
        )
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"error": "No file provided."}, status=400)
    tool = request.data.get("tool", "")
    data = upload.read()
    try:
        calls = usv.read_result(tool, upload.name, data)
    except usv.ResultError as exc:
        return Response({"error": str(exc)}, status=400)
    deposit = _is_true(request.data.get("deposit"))
    for old in UsvDetection.objects.filter(file=file, tool=tool).exclude(original=""):
        old.original.delete(save=False)  # replaced: the old table is not kept
    detection, _ = UsvDetection.objects.update_or_create(
        file=file,
        tool=tool,
        defaults={
            "tool_version": str(request.data.get("tool_version", ""))[:64],
            "parameters": str(request.data.get("parameters", ""))[:2000],
            "reference": usv.TOOLS[tool]["reference"],
            "calls": calls,
            "summary": usv.summarize(calls),
            "source": ntpath.basename(upload.name)[:500],
            "created_by": request.user,
            "deposit": deposit,
            "original": "",
        },
    )
    if deposit:  # the table is kept only to be sent to the repository with the record
        extension = ntpath.splitext(upload.name)[1].lower()
        detection.original.save(
            f"{ntpath.splitext(file.name)[0]}_{tool}{extension}", ContentFile(data)
        )
    return Response(UsvDetectionSerializer(detection).data, status=201)


@extend_schema(exclude=True)
@api_view(["POST", "DELETE"])
@permission_classes([IsAdminUser])
def file_images(request, file_id):
    """Set (POST: `spectrogram` and/or `plot`) or remove (DELETE ?field=plot) the images shown with
    a file in the datasets. Administrators only, whoever created the file."""
    file = get_object_or_404(File, pk=file_id)
    if request.method == "DELETE":
        field = request.query_params.get("field")
        if field not in ("spectrogram", "plot"):
            return Response({"error": "field must be spectrogram or plot."}, status=400)
        getattr(file, field).delete(save=False)  # the picture on the disk goes too
        setattr(file, field, None)
        file.save(update_fields=[field])
        return Response(status=204)
    serializer = FileImagesSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    changes = dict(serializer.validated_data)
    if (
        "deposit_images" in request.data
    ):  # the checkbox: send them to the repository too
        changes["deposit_images"] = _is_true(request.data["deposit_images"])
    if not changes:
        return Response({"error": "Send a spectrogram or a plot."}, status=400)
    for name, value in changes.items():
        if name != "deposit_images":
            getattr(file, name).delete(save=False)  # replaced: no orphan on the disk
        setattr(file, name, value)
    file.save(update_fields=list(changes))
    data = FileNestedSerializer(file, context={"request": request}).data
    return Response(
        {
            "spectrogram_url": data["spectrogram_url"],
            "plot_url": data["plot_url"],
            "deposit_images": file.deposit_images,
        }
    )


@extend_schema(exclude=True)
@api_view(["GET", "DELETE"])
@permission_classes([AllowAny])
def usv_detection_detail(request, pk):
    """The calls a detector found in a file, read when someone opens them (or removing them)."""
    if request.method == "DELETE":
        if not request.user.is_authenticated:
            return Response(status=401)
        detection = get_object_or_404(UsvDetection, pk=pk)
        if not can_change(request.user, detection.file):
            return Response(status=403)
        detection.delete()
        return Response(status=204)
    detection = get_object_or_404(
        UsvDetection.objects.filter(file__in=visible_files(request.user)), pk=pk
    )
    return Response(UsvDetectionCallsSerializer(detection).data)


# ----------------------------
# File
# ----------------------------
class FileAPIView(GenericAPIView):
    serializer_class = FileSerializer

    # -----------------------------
    # Permissions
    # -----------------------------
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    # -----------------------------
    # Dynamic queryset
    # -----------------------------
    def get_queryset(self):
        request = self.request
        # --- Visibility: files of a draft session are private to their owner ---
        files = visible_files(request.user)

        # --- Filter by RecordingSession ---
        recording_session_id = request.GET.get("recording_session")
        if recording_session_id:
            try:
                recording_session_id_int = int(recording_session_id)
                files = files.filter(recording_session_id=recording_session_id_int)
            except ValueError:
                pass

        # --- Global text search ---
        search_query = request.GET.get("search", "").strip()
        if search_query:
            file_fields = ["name", "number", "link", "notes", "doi"]

            session_fields = ["name", "description", "date", "duration"]
            subject_fields = ["name", "identifier", "origin", "cohort"]

            # the author is the owner of the recording session
            author_fields = ["first_name", "last_name"]

            strain_fields = [
                "animal_profile__strain__name",
                "animal_profile__strain__background",
                "animal_profile__strain__bibliography",
                "animal_profile__strain__species__name",
            ]

            protocol_fields = [
                "name",
                "animals_sex",
                "animals_age",
                "animals_housing",
                "context_cage",
                "context_duration",
                "context_light_cycle",
                "status",
            ]

            animal_profile_fields = [
                "name",
                "description",
                "sex",
                "genotype",
                "treatment",
                "diet",
            ]

            laboratory_fields = [
                "name",
                "institution",
                "unit",
                "address",
                "country",
            ]

            study_fields = ["name", "description"]

            user = request.user
            if user.is_staff:
                mine = Q(pk__isnull=False)
            elif user.is_authenticated:
                mine = Q(recording_session__created_by=user)
            else:
                mine = Q(pk__isnull=True)

            def validated(path):
                """What nobody validated is not searched: it is not shown either."""
                return mine | Q(**{f"{path}status": "validated"})

            def build_query(prefix, fields, term, *needs):
                q = Q()
                for f in fields:
                    lookup = f"{prefix}{f}__icontains" if prefix else f"{f}__icontains"
                    q |= Q(**{lookup: term})
                for path in needs:
                    q &= validated(path)
                return q

            session = "recording_session__"
            profile = "subjects__animal_profile__"
            equipment = [
                f"{session}equipment_acquisition_software__software__",
                f"{session}equipment_acquisition_hardware_soundcards__",
                f"{session}equipment_acquisition_hardware_speakers__",
                f"{session}equipment_acquisition_hardware_amplifiers__",
                f"{session}equipment_acquisition_hardware_microphones__",
            ]

            # every word must be found somewhere (name, session, author, protocol...)
            for term in search_query.split():
                found = (
                    build_query("", file_fields, term)
                    | build_query(session, session_fields, term)
                    | build_query("subjects__", subject_fields, term)
                    | build_query(f"{session}created_by__", author_fields, term)
                    | build_query(
                        "subjects__", strain_fields, term, profile, f"{profile}strain__"
                    )
                    | build_query(
                        f"{session}protocol__",
                        protocol_fields,
                        term,
                        f"{session}protocol__",
                    )
                    | build_query(profile, animal_profile_fields, term, profile)
                    | build_query(
                        f"{session}laboratory__",
                        laboratory_fields,
                        term,
                        f"{session}laboratory__",
                    )
                    | build_query(f"{session}studies__", study_fields, term)
                )
                for path in equipment:
                    found |= build_query(path, ["name"], term, path)
                files = files.filter(found)
            files = files.distinct()

        # --- Filtres ---
        ALLOWED_FILTERS = ["is_valid_link"]
        filter_query = request.GET.get("filter", "")
        if filter_query:
            for filter_name in filter_query.split(","):
                if filter_name in ALLOWED_FILTERS and filter_name == "is_valid_link":
                    files = files.filter(is_valid_link=True)

        # --- Facets: a comma separated list per name, one of the values must match ---
        def values(name):
            return [
                v.strip() for v in request.GET.get(name, "").split(",") if v.strip()
            ]

        for name, lookup in ANIMAL_FACETS.items():
            chosen = values(name)
            if chosen:
                files = files.filter(
                    Q(**{f"subjects__animal_profile__{lookup}__in": chosen})
                    | Q(**{f"recording_session__animal_profiles__{lookup}__in": chosen})
                )
        # not "format": DRF reads ?format= as the wanted rendering (json, api...)
        if values("file_format"):
            files = files.filter(format__in=[v.upper() for v in values("file_format")])
        if values("repository"):
            files = files.filter(repository__name__in=values("repository"))
        files = files.distinct()

        # a page of files is serialized with its session, animals and equipment: load
        # them in a few queries instead of a few per row
        files = files.select_related(
            "repository",
            "recording_session__protocol",
            "recording_session__laboratory",
            "recording_session__created_by__user_profile",
            "created_by__user_profile",
        ).prefetch_related(
            # the calls are heavy: a list only needs the summary of each detection
            Prefetch("usv_detections", queryset=UsvDetection.objects.defer("calls")),
            "subjects__animal_profile__strain__species",
            "subjects__animal_profile__strain__ontology_term",
            "subjects__animal_profile__sex_term",
            "subjects__animal_profile__age_term",
            "subjects__animal_profile__treatment_term",
            "subjects__animal_profile__diet_term",
            "recording_session__behavior_terms",
            "recording_session__studies",
            "recording_session__references",
            "recording_session__animal_profiles__strain__species",
            "recording_session__animal_profiles__strain__ontology_term",
            "recording_session__animal_profiles__sex_term",
            "recording_session__animal_profiles__age_term",
            "recording_session__animal_profiles__treatment_term",
            "recording_session__animal_profiles__diet_term",
            "recording_session__equipment_acquisition_software__software__references",
            "recording_session__equipment_acquisition_hardware_soundcards__references",
            "recording_session__equipment_acquisition_hardware_speakers__references",
            "recording_session__equipment_acquisition_hardware_amplifiers__references",
            "recording_session__equipment_acquisition_hardware_microphones__references",
        )
        if search_query:
            # the files whose own name matches come first (then the ones that match elsewhere:
            # a session, a protocol...), each group by name
            files = files.annotate(
                name_match=Case(
                    When(name__istartswith=search_query, then=Value(0)),
                    When(name__icontains=search_query, then=Value(1)),
                    default=Value(2),
                    output_field=IntegerField(),
                )
            ).order_by("name_match", F("name").asc(nulls_last=True))
        else:
            files = files.order_by(F("name").asc(nulls_last=True))
        return files

    # -----------------------------
    # GET with pagination
    # -----------------------------
    @extend_schema(
        operation_id="api_file_list",
        parameters=[
            OpenApiParameter(
                name="search",
                description="Recherche textuelle globale",
                required=False,
                type=str,
            ),
            OpenApiParameter(
                name="filter",
                description="Filtre (ex: is_valid_link)",
                required=False,
                type=str,
            ),
            OpenApiParameter(
                name="recording_session",
                description="Filtrer par ID de session d’enregistrement",
                required=False,
                type=int,
            ),
        ],
    )
    def get(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        paginator = FilePagination()
        paginated_files = paginator.paginate_queryset(queryset, request)
        serializer = self.serializer_class(
            paginated_files, many=True, context={"viewer": request.user}
        )
        return paginator.get_paginated_response(serializer.data)

    # -----------------------------
    # POST Celery
    # -----------------------------
    def post(self, request, *args, **kwargs):
        if not request.user.is_staff and (
            "plot" in request.data
            or "spectrogram" in request.data
            or "deposit_images" in request.data
        ):
            return Response(
                {"detail": "Only administrators can set plot or spectrogram."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = self.serializer_class(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        session = serializer.validated_data.get("recording_session")
        if session is not None and not can_change(request.user, session):
            return Response(
                {"detail": "This recording session belongs to someone else."},
                status=status.HTTP_403_FORBIDDEN,
            )

        file = serializer.save(created_by=request.user)

        if not file.repository:
            # Zenodo is the default repository; any repository is better than none
            default_repo = default_repository()
            if default_repo is None:
                file.delete()
                return Response(
                    {"error": "No repository is configured."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            file.repository = default_repo
            file.save(update_fields=["repository"])

        # Start background task to process the file if no DOI
        if not file.doi:
            file.status = "pending"
            file.save(update_fields=["status"])
            try:
                task = process_file.delay(file.id, file.repository.id)
                file.celery_task_id = task.id
                file.save(update_fields=["celery_task_id"])
            except Exception as e:  # noqa: BLE001 - any broker error must flag the file
                file.status = "error"
                file.save(update_fields=["status"])
                return Response(
                    {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

        elif file.doi and file.link:
            file.status = "done"
            file.save(update_fields=["status"])

        return Response(
            self.serializer_class(file, context={"viewer": request.user}).data,
            status=status.HTTP_201_CREATED,
        )


# ----------------------------
# File status endpoint
# ----------------------------
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def file_task_status(request, file_id):
    file = get_object_or_404(File, id=file_id)
    if not can_change(request.user, file):
        return Response(
            {"detail": "Only the creator of a file can follow its processing."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if not file.celery_task_id:
        return Response({"error": "No task associated"}, status=404)

    result = AsyncResult(file.celery_task_id, app=app)

    response = {
        "id": file.id,
        "task_state": result.state,  # PENDING, STARTED, SUCCESS, FAILURE
        "status": file.status,
        "progress": get_progress(file.id) if file.status == "processing" else 0,
        "error_message": file.error_message,
    }

    # error text can contain the Zenodo URL with its access_token: staff only,
    # unless it was written for the user (UploadError)
    if result.failed() and isinstance(result.result, UploadError):
        response["task_error"] = str(result.result)
    elif result.failed() and request.user.is_staff:
        response["task_error"] = str(result.result)
        response["task_traceback"] = result.traceback

    return Response(response)


# ----------------------------
# File Upload endpoint
# ----------------------------
class FileUploadAsyncView(APIView):
    """
    Handles asynchronous file uploads.

    Requires authentication.
    """

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    @staticmethod
    def _too_large(room):
        if room < settings.MAX_UPLOAD_SIZE:
            message = (
                "The server does not have the room for a file this large right now: "
                f"{room // 1024**2} MB at most. Try again later, or ask an administrator."
            )
        else:
            message = f"File too large: the limit is {settings.MAX_UPLOAD_SIZE // 1024**2} MB."
        return Response(
            {"error": message, "limit": room},
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    def post(self, request):
        # the declared size is known before the body is read: refuse now what the disk cannot
        # hold, so nothing is received for nothing
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
        reserved = reserve_upload(declared)
        try:
            return self._store(request, declared, upload_room(reserved))
        finally:
            release_upload(declared)

    def _store(self, request, declared, room):
        if declared > room:
            return self._too_large(room)
        uploaded_file = request.FILES.get("file")
        if not uploaded_file:
            return Response({"error": "No file provided"}, status=400)
        if uploaded_file.size > room:
            return self._too_large(room)
        extension = os.path.splitext(uploaded_file.name)[1].lstrip(".").upper()
        if extension not in {choice[0].upper() for choice in File.FORMAT_CHOICES}:
            return Response(
                {"error": f"Unsupported file type: .{extension.lower()}"}, status=400
            )

        temp_dir = os.path.join(settings.MEDIA_ROOT, "temp")
        os.makedirs(temp_dir, exist_ok=True)
        purge_temp_files()  # uploads nobody took over within a day

        # unique prefix: two users uploading "a.wav" must not overwrite each other
        safe_name = f"{uuid.uuid4().hex}_{get_valid_filename(uploaded_file.name)}"
        temp_path = os.path.join(temp_dir, safe_name)
        try:
            with open(temp_path, "wb+") as dest:
                dest.writelines(uploaded_file.chunks())
        except OSError:
            remove_temp(temp_path)  # no half-written file left behind (disk full...)
            return Response(
                {"error": "The file could not be stored."},
                status=status.HTTP_507_INSUFFICIENT_STORAGE,
            )

        return Response({"temp_path": f"/media/temp/{safe_name}"})


def _link_check_report():
    """The state of the check, and the files whose link does not answer (the validity is kept in
    each file, so this is also what the last checks found)."""
    with_link = File.objects.exclude(link__isnull=True).exclude(link="")
    broken = with_link.filter(is_valid_link=False).select_related("recording_session")
    return {
        "check": link_check.read_state(),
        "files_with_link": with_link.count(),
        "valid": with_link.filter(is_valid_link=True).count(),
        "broken_count": broken.count(),
        "broken": [
            {
                "id": f.id,
                "name": f.name,
                "link": f.link,
                "session_id": f.recording_session_id,
                "session": f.recording_session.name if f.recording_session else None,
            }
            for f in broken.order_by("name")[:200]
        ],
    }


@extend_schema(exclude=True)
@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
def auto_publish_view(request, pk):
    """The author of a session that waits for validation approves the preview of its publication
    (POST: the repository and the metadata as they looked at them), so that it is published by
    itself once an administrator shares it. DELETE takes the approval back."""
    session = get_object_or_404(RecordingSession, pk=pk)
    if session.created_by != request.user:
        return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
    if request.method == "DELETE":
        reset_auto_publish(session)
        return Response(status=status.HTTP_204_NO_CONTENT)
    if session.status != "waiting validation":
        return Response(
            {
                "detail": "Only a session that waits for validation can be approved for "
                "automatic publication: a shared one is published with its own button."
            },
            status=status.HTTP_409_CONFLICT,
        )
    repository = get_object_or_404(Repository, pk=request.data.get("repository_id"))
    payload = request.data.get("payload")
    if not isinstance(payload, dict) or not payload:
        return Response({"error": "payload required"}, status=400)
    if len(json.dumps(payload)) > MAX_APPROVED_PAYLOAD:
        return Response({"error": "The metadata is too large."}, status=400)
    try:
        approve_auto_publish(session, repository, payload)
    except (NotImplementedError, IndexError, ValueError):
        return Response(
            {"error": "This session has nothing to publish yet in this repository."},
            status=400,
        )
    return Response(
        RecordingSessionSerializer(session, context={"request": request}).data
    )


@extend_schema(exclude=True)
@api_view(["GET", "POST"])
@permission_classes([IsAdminUser])
def link_check_view(request):
    """GET: where the check of the download links is, and the links that do not answer. POST:
    start it in the background (one at a time)."""
    if request.method == "GET":
        return Response(_link_check_report())
    if not cache.add(link_check.LOCK_KEY, "1", link_check.LOCK_SECONDS):
        return Response(
            {"detail": "A check is already running.", **_link_check_report()},
            status=status.HTTP_409_CONFLICT,
        )
    try:
        task = check_dead_links.delay()
    except OperationalError:  # the broker is down: nothing runs, the lock must not stay
        cache.delete(link_check.LOCK_KEY)
        return Response(
            {"detail": "The task could not be started. Try again later."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    link_check.start_state(task.id)
    return Response(_link_check_report(), status=status.HTTP_202_ACCEPTED)


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes([AllowAny])
def app_version(request):
    """The version of the API, shown in the footer of the site."""
    return Response({"version": settings.APP_VERSION})


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def upload_limit(request):
    """What a file may weigh right now: the form checks it before sending anything."""
    media = settings.MEDIA_ROOT
    os.makedirs(media, exist_ok=True)
    return Response(
        {
            "limit": upload_room(),
            "max": settings.MAX_UPLOAD_SIZE,
            "free": shutil.disk_usage(media).free,
            "reserve": settings.UPLOAD_FREE_SPACE_RESERVE,
        }
    )


# ----------------------------
# File Publish session endpoint
# ----------------------------
class PublishSessionView(APIView):
    """
    Triggers a background task to publish a recording session to a repository.

    Requires authentication.
    """

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]
        return [AllowAny()]

    def post(self, request):
        recording_session_id = request.data.get("recording_session_id")
        if not recording_session_id:
            return Response({"error": "recording_session_id required"}, status=400)

        repository_id = request.data.get("repository_id")
        if not repository_id:
            return Response({"error": "repository_id required"}, status=400)

        payload = request.data.get("payload")

        session = get_object_or_404(RecordingSession, pk=recording_session_id)
        if session.created_by != request.user and not request.user.is_staff:
            return Response(
                {"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN
            )
        blocked = pending_summary(session, request.user)
        if blocked:
            detail, entries = blocked
            return Response(
                {"detail": detail, "entries": entries},
                status=status.HTTP_409_CONFLICT,
            )
        if session.status == "published":
            # a published session has a new version to publish when files were added since
            waiting = File.objects.filter(
                recording_session=session, external_id__isnull=False, status="done"
            ).filter(Q(doi__isnull=True) | Q(doi=""))
            if not waiting.exists():
                return Response(
                    {
                        "detail": "Nothing new to publish: add a file to make a new "
                        "version of the record."
                    },
                    status=status.HTTP_409_CONFLICT,
                )
        elif session.status != "shared" and not request.user.is_staff:
            return Response(
                {
                    "detail": "Share the session first: an administrator has to validate "
                    "its new entries before it can be deposited in a repository."
                },
                status=status.HTTP_409_CONFLICT,
            )

        task = publish_session_deposition.delay(
            recording_session_id, repository_id, payload
        )

        return Response(
            {
                "message": "Publishing started. You’ll be notified when complete.",
                "task_id": task.id,
            },
            status=202,
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_task_status(request):
    task_id = request.query_params.get("task_id")
    if not task_id:
        return Response({"error": "Missing task_id"}, status=400)

    result = AsyncResult(task_id)

    response_data = {
        "task_id": task_id,
        "state": result.state,  # PENDING, STARTED, SUCCESS, FAILURE
        "success": result.successful(),
        "error": str(result.result)
        if result.failed()
        and (request.user.is_staff or isinstance(result.result, UploadError))
        else None,
        "progress": 0,
    }

    if result.info and isinstance(result.info, dict):
        response_data["progress"] = result.info.get("progress", 0)

    return Response(response_data)


class FileDetailAPIView(GenericAPIView):
    serializer_class = FileSerializer

    def get_permissions(self):
        if self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [IsAuthenticated()]
        return [AllowAny()]

    def get_object(self, pk):
        # the file of a draft or of a session under review exists only for its author
        return visible_files(self.request.user).filter(pk=pk).first()

    def get(self, request, *args, **kwargs):
        file = self.get_object(kwargs["pk"])
        if not file:
            return Response(
                {"detail": "File not found"}, status=status.HTTP_404_NOT_FOUND
            )
        serializer = self.serializer_class(file, context={"viewer": request.user})
        return Response(serializer.data)

    def put(self, request, *args, **kwargs):
        file = self.get_object(kwargs["pk"])
        if not file:
            return Response(
                {"detail": "File not found"}, status=status.HTTP_404_NOT_FOUND
            )
        if not can_change(request.user, file):
            return Response(
                {"detail": "Only the creator of a file can change it."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not request.user.is_staff and (
            "plot" in request.data
            or "spectrogram" in request.data
            or "deposit_images" in request.data
        ):
            return Response(
                {"detail": "Only administrators can set plot or spectrogram."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = self.serializer_class(
            file, data=request.data, context={"viewer": request.user}
        )
        if serializer.is_valid():
            file = serializer.save()
            return Response(
                self.serializer_class(file, context={"viewer": request.user}).data
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, *args, **kwargs):
        file = self.get_object(kwargs["pk"])
        if not file:
            return Response(
                {"detail": "File not found"}, status=status.HTTP_404_NOT_FOUND
            )

        if not can_change(request.user, file):
            return Response(
                {"detail": "Only the creator of a file can delete it."},
                status=status.HTTP_403_FORBIDDEN,
            )
        session = file.recording_session
        if (
            file.doi
            and file.external_id
            and session is not None
            and session.publication_versions.exists()
        ):
            return Response(
                {
                    "detail": "This file is part of a published version of the record: "
                    "it cannot be removed."
                },
                status=status.HTTP_409_CONFLICT,
            )

        # 🔹 Start async deletion
        if not file.repository:
            file.delete()
            return Response(
                {"detail": "File deleted locally (no repository linked)."},
                status=status.HTTP_204_NO_CONTENT,
            )

        if not file.external_id:
            file.delete()
            return Response(
                {"detail": "File deleted locally (no external ID)."},
                status=status.HTTP_204_NO_CONTENT,
            )

        task = delete_file_from_repository.delay(file.id, file.repository.id)
        file.celery_task_id = task.id
        file.save(update_fields=["celery_task_id", "status"])

        return Response(
            {"detail": "File deletion scheduled.", "celery_task_id": task.id},
            status=status.HTTP_202_ACCEPTED,
        )


class FileDownloadView(APIView):
    """Counts a download. Open to everybody (visitors download too), once per visitor
    and file per hour so that reloading or clicking twice does not inflate the number."""

    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not turn a visitor into a 401

    @extend_schema(exclude=True)
    def post(self, request, pk):
        file = get_object_or_404(visible_files(request.user), pk=pk)
        visitor = hashlib.sha256(BaseThrottle().get_ident(request).encode()).hexdigest()
        counted = cache.add(f"download:{file.pk}:{visitor}", 1, 3600)
        if counted:
            File.objects.filter(pk=file.pk).update(downloads=F("downloads") + 1)
            file.refresh_from_db(fields=["downloads"])
        return Response({"downloads": file.downloads, "counted": counted})


class FileZenodoFilesView(APIView):
    """The files of the Zenodo record a file belongs to, with their size and download address,
    for the visitors: they pick what they want instead of the whole archive (which Zenodo no longer
    gives to programs). Public, like the page; the list is kept an hour."""

    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not turn a visitor into a 401

    @extend_schema(exclude=True)
    def get(self, request, pk):
        file = get_object_or_404(visible_files(request.user), pk=pk)
        record = record_of(file.link)
        if not record:
            raise Http404
        try:
            files = record_files(*record)
        except ZenodoBusy:
            return Response(
                {"detail": "Too many requests, try again in a minute."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "60"},
            )
        except ZenodoUnavailable:
            return Response(
                {"detail": "Zenodo does not answer."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        host, record_id = record
        return Response(
            {"record": f"https://{host}/records/{record_id}", "files": files}
        )


DATASET_ZIP_SALT = "dataset-zip"
RECORD_ZIP_SALT = "record-zip"
DATASET_ZIP_TOKEN_SECONDS = 120  # the address of the download is used right away, once
DATASET_ZIP_LOCK_SECONDS = (
    6 * 3600
)  # a worker that died frees its place after this long


def _dataset_zip_entries(dataset, user, scope="all"):
    """What the zip of `dataset` holds for `user`, as ((name in the zip, address, size)), and how many
    files of the dataset it does not hold (not on Zenodo, or not in their record).

    `scope` is "sound": the file of each row, the recordings; or "all": every file of the Zenodo
    record of each row (the tables of the detection tools and the images too), one folder per record."""
    files = File.objects.filter(recording_session__in=visible_sessions(dataset, user))
    if scope == "sound":
        return _sound_entries(files)
    records, left_out = {}, 0
    for file in files.order_by("name", "id"):
        record = record_of(file.link)
        if not record:
            left_out += 1
        else:  # the first file of a record names its folder; two files can share a record
            records.setdefault(record, file)
    entries, folders = [], set()
    for record, file in records.items():
        folder = os.path.splitext(file.name or "")[0] or f"record_{record[1]}"
        if folder in folders:  # two records can have a file of the same name
            folder = f"{folder}_{record[1]}"
        folders.add(folder)
        for item in record_files(*record):
            entries.append((f"{folder}/{item['name']}", item["url"], item["size"]))
    return entries, left_out


def _sound_entries(files):
    """The file of each row that Zenodo holds. A link to the file gives its name; a link to the whole
    record does not, so the name is read in the record (capitals as it spells them)."""
    entries, left_out, names = [], 0, set()
    for file in files.order_by("name", "id"):
        record = record_of(file.link)
        if not record:
            left_out += 1
            continue
        size = file.size
        if "/files/" in (file.link or ""):
            name = name_in(file.link, file.name)
        else:
            listed = {item["name"]: item["size"] for item in record_files(*record)}
            name = match_name(list(listed), file.name)
            if name is None:
                left_out += 1
                continue
            size = listed[name]
        arcname = file.name
        if arcname in names:  # two sessions can have a file of the same name
            arcname = f"{file.pk}_{arcname}"
        names.add(arcname)
        entries.append((arcname, file_url(*record, name), size))
    return entries, left_out


def _take_dataset_zip_place(user):
    """A place for one download: one per user and `DATASET_ZIP_PARALLEL` for the server. Returns
    the function that gives it back, or `None` and the reason. The places expire by themselves.
    A place holds the token of its download and only that download gives it back, once: a late
    call cannot free the place of another download."""
    mine = f"dataset-zip:user:{user.pk}"
    owner = uuid.uuid4().hex
    if not cache.add(mine, owner, DATASET_ZIP_LOCK_SECONDS):
        return None, "You already have a download running."

    def release(keys):
        done = []

        def give_back():
            if done:
                return
            done.append(1)
            for key in keys:
                if cache.get(key) == owner:
                    cache.delete(key)

        return give_back

    for number in range(settings.DATASET_ZIP_PARALLEL):
        slot = f"dataset-zip:slot:{number}"
        if cache.add(slot, owner, DATASET_ZIP_LOCK_SECONDS):
            return release([mine, slot]), ""
    release([mine])()
    return None, "The server is busy with other downloads, try again in a few minutes."


async def _stream(chunks, give_back):
    """The chunks of the zip for the response. The zip is made in a thread (the files come from
    Zenodo, one request after the other); whatever ends the download, the place is given back."""
    iterator, end = iter(chunks), object()
    try:
        while True:
            chunk = await asyncio.to_thread(next, iterator, end)
            if chunk is end:
                break
            if chunk:
                yield chunk
    finally:
        give_back()
        try:
            getattr(iterator, "close", lambda: None)()
        except ValueError:  # a chunk is still being read in its thread: it ends with it
            pass


def _sync_stream(chunks, give_back):
    """The same for a server that is not asynchronous (the development server, which would build the
    whole zip in memory from an asynchronous stream): the chunks as they come, the place given back
    when it ends or the visitor leaves."""
    try:
        yield from chunks
    finally:
        give_back()


class _ZipResponse(StreamingHttpResponse):
    """A zip that is sent while it is made. Django closes a response when it is done with it, read
    or not (a visitor who leaves before the first byte): the place is given back then too."""

    def __init__(self, stream, give_back, **kwargs):
        super().__init__(stream, **kwargs)
        self._give_back = give_back

    def close(self):
        try:
            super().close()
        finally:
            self._give_back()


class _SignedZipView(APIView):
    """A zip of Zenodo files for the signed-in users only (robots would take everything). POST
    (signed in): checks what is asked and gives a token. GET with that token, valid two minutes
    and once: the zip, made while it is sent, nothing written on the server. A browser cannot send
    the JWT of a link, hence the token. A subclass says what the zip holds (`plan`)."""

    permission_classes = [AllowAny]
    salt = ""  # one per kind of zip: the token of a dataset does not open the zip of a record
    what = ""  # said in the messages
    scopes = ("all",)  # the kinds that can be asked for; the last one is the default

    def get_permissions(self):
        return [IsAuthenticated()] if self.request.method == "POST" else [AllowAny()]

    def plan(self, pk, user, scope):
        """((name in the zip, address, size)), how many files were left out, name of the zip."""
        raise NotImplementedError

    def _plan_or_error(self, pk, user, scope):
        try:
            return self.plan(pk, user, scope), None
        except ZenodoBusy:
            return None, Response(
                {"detail": "Too many requests to Zenodo, try again in a minute."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "60"},
            )
        except ZenodoUnavailable:
            return None, Response(
                {"detail": "Zenodo does not answer."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

    @extend_schema(exclude=True)
    def post(self, request, pk):
        scope = request.data.get("scope", self.scopes[-1])
        if scope not in self.scopes:
            return Response(
                {"detail": f"scope must be one of: {', '.join(self.scopes)}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        planned, error = self._plan_or_error(pk, request.user, scope)
        if error:
            return error
        entries, left_out, _ = planned
        if not entries:
            return Response(
                {"detail": f"No file of this {self.what} is held by Zenodo."},
                status=status.HTTP_404_NOT_FOUND,
            )
        known = sum(size or 0 for _, _, size in entries)
        if len(entries) > settings.DATASET_ZIP_MAX_FILES or (
            known > settings.DATASET_ZIP_MAX_BYTES
        ):
            return Response(
                {
                    "detail": f"This {self.what} is too big to download in one go ({len(entries)} files, "
                    f"{known // 1024**2} MB). Download its files one by one."
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
        token = signing.dumps(
            {"u": request.user.pk, "k": pk, "s": scope}, salt=self.salt
        )
        return Response(
            {
                "token": token,
                "files": len(entries),
                "bytes": known,
                "left_out": left_out,
            }
        )

    @extend_schema(exclude=True)
    def get(self, request, pk):
        token = request.query_params.get("token", "")
        try:
            data = signing.loads(
                token, salt=self.salt, max_age=DATASET_ZIP_TOKEN_SECONDS
            )
        except signing.BadSignature:
            data = {}
        # a token is used once: it cannot be passed around
        once = f"{self.salt}:token:" + hashlib.sha256(token.encode()).hexdigest()
        if data.get("k") != pk or not cache.add(once, 1, DATASET_ZIP_TOKEN_SECONDS * 2):
            return Response(
                {"detail": "This download link is not valid any more."},
                status=status.HTTP_403_FORBIDDEN,
            )
        user = get_object_or_404(get_user_model(), pk=data["u"], is_active=True)
        scope = data.get("s", self.scopes[-1])
        if scope not in self.scopes:
            raise Http404
        planned, error = self._plan_or_error(pk, user, scope)
        if error:
            return error
        entries, _, name = planned
        if not entries:
            raise Http404
        give_back, reason = _take_dataset_zip_place(user)
        if give_back is None:
            return Response(
                {"detail": reason},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "120"},
            )
        chunks = iter_zip(entries, settings.DATASET_ZIP_MAX_BYTES)
        # a request of an asynchronous server has a scope; the development server does not
        stream = (_stream if hasattr(request, "scope") else _sync_stream)(
            chunks, give_back
        )
        response = _ZipResponse(stream, give_back, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{name}.zip"'
        response["Cache-Control"] = "no-store"
        # nginx would keep the answer in a file on the disk of the server to go faster than the visitor
        response["X-Accel-Buffering"] = "no"
        return response


class DatasetDownloadView(_SignedZipView):
    """The files of a dataset that Zenodo holds, in one zip: "sound", the recordings only, or "all",
    every file of their records (images and analyses too)."""

    salt = DATASET_ZIP_SALT
    what = "dataset"
    scopes = ("sound", "all")

    def plan(self, pk, user, scope):
        dataset = get_object_or_404(Dataset, pk=pk)
        entries, left_out = _dataset_zip_entries(dataset, user, scope)
        base = (
            get_valid_filename(f"mouseTube_{dataset.name}") or f"dataset_{dataset.pk}"
        )
        return entries, left_out, f"{base}_{scope}"


class FileRecordDownloadView(_SignedZipView):
    """Every file of the Zenodo record a file belongs to, in one zip: what the old link to the
    whole record (`files-archive`) gave, which Zenodo no longer gives to programs."""

    salt = RECORD_ZIP_SALT
    what = "record"

    def plan(self, pk, user, scope):
        file = get_object_or_404(visible_files(user), pk=pk)
        record = record_of(file.link)
        if not record:
            raise Http404
        entries = [(f["name"], f["url"], f["size"]) for f in record_files(*record)]
        stem = os.path.splitext(file.name or "")[0]
        name = get_valid_filename(f"mouseTube_{stem}_record") or f"record_{record[1]}"
        return entries, 0, name


class LogoutEverywhereView(APIView):
    """Log out of all devices: every sign-in of the user made up to now ends, this one included
    (the page signs in again if it wants to stay). Other users are not touched."""

    permission_classes = [IsAuthenticated]

    @extend_schema(exclude=True)
    def post(self, request):
        revoke_sessions(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FileFilterOptionsView(APIView):
    """What the filters of the list of files can offer: the values that exist among the
    files the user may see."""

    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def get(self, request):
        files = visible_files(request.user)

        def distinct(*paths):
            found = set()
            for path in paths:
                found |= set(files.values_list(path, flat=True))
            return sorted(v for v in found if v)

        return Response(
            {
                name: distinct(
                    f"subjects__animal_profile__{lookup}",
                    f"recording_session__animal_profiles__{lookup}",
                )
                for name, lookup in ANIMAL_FACETS.items()
            }
            | {
                "format": distinct("format"),
                "repository": distinct("repository__name"),
            }
        )


# ----------------------------
# Contact
# ----------------------------
class ContactViewSet(viewsets.ModelViewSet):
    queryset = Contact.objects.all().order_by("last_name")
    serializer_class = ContactSerializer

    def get_permissions(self):
        if self.action == "create":
            return [IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def get_queryset(self):
        user = self.request.user
        search_query = self.request.GET.get("search", "").strip()
        status_query = self.request.GET.get("status", "")

        qs = Contact.objects.all().order_by("last_name")

        qs = visible_to(qs, user)
        if status_query and user.is_authenticated:
            qs = qs.filter(status=status_query)

        if search_query:
            search_fields = ["last_name", "first_name", "institution", "status"]
            if user.is_authenticated:  # e-mail is hidden from anonymous users
                search_fields.append("email")
            q = Q()
            for f in search_fields:
                q |= Q(**{f"{f}__icontains": search_query})
            qs = qs.filter(q).distinct()

        if user.is_authenticated:
            favorite_ids = Favorite.objects.filter(
                user=user,
                content_type=ContentType.objects.get_for_model(Contact),
            ).values_list("object_id", flat=True)

            qs = qs.annotate(
                is_favorite=Case(
                    When(id__in=favorite_ids, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            ).order_by(
                F("is_favorite").desc(),
                F("status").desc(),
                F("last_name").asc(nulls_last=True),
            )
        else:
            qs = qs.order_by(F("last_name").asc(nulls_last=True))

        return qs

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        paginator = FilePagination()
        paginated = paginator.paginate_queryset(queryset, request)
        serializer = self.get_serializer(paginated, many=True)
        return paginator.get_paginated_response(serializer.data)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contact = serializer.save(created_by=request.user)
        return Response(
            self.get_serializer(contact).data, status=status.HTTP_201_CREATED
        )

    def perform_create(self, serializer):
        # kept for compatibility if other code calls perform_create
        serializer.save(created_by=self.request.user)


# ----------------------------
# Software
# ----------------------------
@extend_schema(
    parameters=[OpenApiParameter("id", type=int, location=OpenApiParameter.PATH)]
)
class SoftwareViewSet(viewsets.ModelViewSet):
    serializer_class = SoftwareSerializer
    lookup_field = "pk"

    def get_permissions(self):
        if self.action in ["create"]:
            return [permissions.IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [permissions.IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def get_queryset(self):
        qs = Software.objects.all()

        qs = visible_to(qs, self.request.user)
        status_query = self.request.GET.get("status")
        if status_query and self.request.user.is_authenticated:
            qs = qs.filter(status=status_query)

        search_query = self.request.GET.get("search", "")
        if search_query:
            software_fields = [
                "name",
                "type",
                "made_by",
                "description",
                "technical_requirements",
            ]
            reference_fields = ["name", "description", "url", "doi"]
            contact_fields = ["last_name", "institution"]
            if self.request.user.is_authenticated:
                contact_fields.append(
                    "email"
                )  # hidden from visitors: do not let them probe it

            # every word must be found somewhere (name, maker, references, contacts...)
            for term in search_query.split():
                q = Q()
                for f in software_fields:
                    q |= Q(**{f"{f}__icontains": term})
                for f in reference_fields:
                    q |= Q(**{f"references__{f}__icontains": term})
                for f in contact_fields:
                    q |= Q(**{f"contacts__{f}__icontains": term})
                qs = qs.filter(q)
            qs = qs.distinct()

        filter_query = self.request.GET.get("filter")
        ALLOWED_FILTERS = ["acquisition", "analysis", "acquisition and analysis"]
        if filter_query in ALLOWED_FILTERS:
            qs = qs.filter(type=filter_query)
        qs = filter_catalog(
            qs, self.request, ["versions__recording_sessions_as_software"]
        )

        if self.action == "retrieve":
            qs = SoftwareSerializer.annotate_queryset(
                qs, user=self.request.user, detail=True
            )

        return qs.order_by("name")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["detail"] = self.action == "retrieve"
        context["user"] = self.request.user
        return context

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="search", description="Text search", required=False, type=str
            ),
            OpenApiParameter(
                name="filter", description="Type filter", required=False, type=str
            ),
        ]
    )
    def _check_editable(self, software):
        other_sessions_count = (
            software.versions.annotate(
                cnt=Count(
                    "recording_sessions_as_software",
                    filter=~Q(
                        recording_sessions_as_software__created_by=self.request.user
                    ),
                )
            ).aggregate(total=Sum("cnt"))["total"]
            or 0
        )

        if other_sessions_count > 0:
            raise PermissionDenied(
                "This software is linked to recording sessions from other users and cannot be edited or deleted."
            )

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        paginator = FilePagination()
        paginated = paginator.paginate_queryset(queryset, request)
        serializer = self.get_serializer(paginated, many=True)
        return paginator.get_paginated_response(serializer.data)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        software = serializer.save(created_by=request.user)
        return Response(
            self.get_serializer(software).data, status=status.HTTP_201_CREATED
        )

    def retrieve(self, request, *args, **kwargs):
        software = self.get_object()
        serializer = self.get_serializer(software)
        return Response(serializer.data)

    def update(self, request, *args, **kwargs):
        software = self.get_object()
        self._check_editable(software)
        serializer = self.get_serializer(software, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        software = self.get_object()
        self._check_editable(software)
        serializer = self.get_serializer(software, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        software = self.get_object()
        self._check_editable(software)
        software.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(
    parameters=[OpenApiParameter("id", type=int, location=OpenApiParameter.PATH)]
)
class SoftwareVersionViewSet(viewsets.ModelViewSet):
    serializer_class = SoftwareVersionSerializer
    pagination_class = FilePagination
    filterset_fields = ["software"]

    def get_permissions(self):
        if self.action in ["create"]:
            return [permissions.IsAuthenticated()]
        if self.action in ["update", "partial_update", "destroy"]:
            return [permissions.IsAuthenticated(), IsCreatorOrReadOnly()]
        return [permissions.AllowAny()]

    def get_queryset(self):
        queryset = SoftwareVersion.objects.all().order_by("software__name", "version")

        if not self.request.user.is_authenticated:
            queryset = queryset.filter(software__status="validated")
        else:
            queryset = queryset.filter(
                Q(software__status="validated")
                | Q(software__created_by=self.request.user)
            )

        search_query = self.request.query_params.get("search")
        if search_query:
            queryset = queryset.filter(
                Q(software__name__icontains=search_query)
                | Q(version__icontains=search_query)
            )

        if self.action == "retrieve":
            # for a visitor, every linked session belongs to "other users"
            others = (
                ~Q(recording_sessions_as_software__created_by=self.request.user)
                if self.request.user.is_authenticated
                else None
            )
            queryset = queryset.annotate(
                linked_sessions_count=Count("recording_sessions_as_software"),
                linked_sessions_from_other_users=Count(
                    "recording_sessions_as_software", filter=others
                ),
            )

        return queryset

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def _check_editable(self, version: SoftwareVersion):
        other_sessions_count = version.recording_sessions_as_software.exclude(
            created_by=self.request.user
        ).count()
        if other_sessions_count > 0:
            raise PermissionDenied(
                "This software version is linked to recording sessions from other users "
                "and cannot be edited or deleted."
            )

    def update(self, request, *args, **kwargs):
        version = self.get_object()
        self._check_editable(version)
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        version = self.get_object()
        self._check_editable(version)
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        version = self.get_object()
        self._check_editable(version)
        return super().destroy(request, *args, **kwargs)


# ----------------------------
# Favorite
# ----------------------------
class FavoriteViewSet(viewsets.ModelViewSet):
    """
    Manage user favorites (protocol, software, hardware).
    - Only authenticated users can access.
    - Users can only see, add, or remove their own favorites.
    """

    serializer_class = FavoriteSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Favorite.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        favorite = self.get_object()
        obj = favorite.content_object
        if (
            favorite.user != request.user
            and getattr(obj, "status", None) != "validated"
        ):
            return Response(
                {
                    "detail": "You can only remove favorites for validated objects of other users."
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().destroy(request, *args, **kwargs)


# ----------------------------
# Track Page
# ----------------------------
class TrackPageView(GenericAPIView):
    serializer_class = TrackPageSerializer
    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def post(self, request):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        path = serializer.validated_data["path"]

        today = now().date()

        obj, created = PageView.objects.get_or_create(
            path=path, date=today, defaults={"count": 1}
        )

        if not created:
            PageView.objects.filter(pk=obj.pk).update(count=F("count") + 1)

        # cache.add is atomic and the cache is shared (Redis): one export per day
        if cache.add(f"pageview-log-generated-{today}", True, 60 * 60 * 24):
            export_page_views.delay()

        return Response(PageViewSerializer(obj).data, status=status.HTTP_200_OK)


def stats_view(request):
    year = now().year
    filename = f"stats_{year}.html"
    output_path = os.path.join(settings.LOGS_DIR, filename)

    if not os.path.exists(output_path):
        return render(request, "error.html", {"message": "Stat file not found!"})

    with open(output_path, "r") as f:
        content = f.read()

    return render(request, "stats_view.html", {"content": content})


@extend_schema(exclude=True)
class SchemaDetailView(APIView):
    """
    Return the content of a JSON schema file from static/json/schemas/,
    with local $ref resolved (non-recursively).
    """

    def get(self, request, filename):
        schema_dir = os.path.join(settings.BASE_DIR, "static", "json", "schemas")
        file_path = os.path.join(schema_dir, filename)

        if not os.path.isfile(file_path):
            raise Http404("Schema file not found")

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                schema = json.load(f)

            # Inline local $ref files (basic version, non-recursive)
            schema = self.resolve_refs(schema, schema_dir)

            return Response(schema)

        except json.JSONDecodeError:
            return Response(
                {"error": "Invalid JSON format."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def resolve_refs(self, schema, schema_dir):
        """
        Resolve local $ref keys pointing to other .json files (non-recursive).
        """
        if isinstance(schema, dict):
            for key, value in list(schema.items()):
                if key == "$ref" and isinstance(value, str) and value.endswith(".json"):
                    ref_path = os.path.join(schema_dir, value)
                    if os.path.isfile(ref_path):
                        with open(ref_path, "r", encoding="utf-8") as ref_file:
                            ref_content = json.load(ref_file)
                        return self.resolve_refs(ref_content, schema_dir)
                else:
                    schema[key] = self.resolve_refs(value, schema_dir)

        elif isinstance(schema, list):
            return [self.resolve_refs(item, schema_dir) for item in schema]

        return schema


# ----------------------------
# Dataset
# ----------------------------
class DatasetViewSet(viewsets.ModelViewSet):
    queryset = Dataset.objects.all().order_by("name")
    serializer_class = DatasetSerializer
    filter_backends = [filters.SearchFilter]
    # the name, but also what people look for: a file, a session, an animal profile, a DOI
    search_fields = [
        "name",
        "description",
        "doi",
        "recording_session_list__name",
        "recording_session_list__file__name",
        "recording_session_list__file__doi",
        "recording_session_list__animal_profiles__name",
        # what the file rows show as chips (sex, age, duration, cage, bedding)
        "recording_session_list__protocol__animals_sex",
        "recording_session_list__protocol__animals_age",
        "recording_session_list__protocol__context_duration",
        "recording_session_list__protocol__context_cage",
        "recording_session_list__protocol__context_bedding",
    ]

    def get_permissions(self):
        # get_permissions replaces the permission_classes given to @action, so every
        # admin-only action must be listed here
        if self.action in [
            "create",
            "update",
            "partial_update",
            "destroy",
            "session_choices",
        ]:
            return [IsAuthenticated(), IsAdminUser()]
        return [permissions.AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(exclude=True)
    @action(
        detail=False,
        methods=["get"],
        url_path="metadata",
        permission_classes=[AllowAny],
    )
    def metadata_all(self, request):
        """Metadata JSON of every dataset (public, like the Dataset page)."""
        return Response(
            {
                "datasets": [
                    build_dataset_metadata(d, request.user)["dataset"]
                    for d in self.get_queryset()
                ]
            }
        )

    @extend_schema(exclude=True)
    @action(
        detail=True, methods=["get"], url_path="metadata", permission_classes=[AllowAny]
    )
    def metadata(self, request, pk=None):
        """Metadata JSON of one dataset: sessions, protocols, animals, equipment, files."""
        return Response(build_dataset_metadata(self.get_object(), request.user))

    @extend_schema(exclude=True)
    @action(
        detail=False,
        methods=["get"],
        url_path="session-choices",
        permission_classes=[IsAuthenticated, IsAdminUser],
    )
    def session_choices(self, request):
        """Sessions an admin can put in a dataset (all of them, not only their own)."""
        search = request.query_params.get("search", "").strip()
        sessions = RecordingSession.objects.select_related("laboratory").annotate(
            files_count=Count("file")
        )
        if search:
            sessions = sessions.filter(
                Q(name__icontains=search) | Q(laboratory__name__icontains=search)
            )
        return Response(
            [
                {
                    "id": rs.id,
                    "name": rs.name,
                    "laboratory": rs.laboratory.name if rs.laboratory else None,
                    "files_count": rs.files_count,
                }
                for rs in sessions.order_by("name")[:50]
            ]
        )


class PublicIndexView(APIView):
    """The identifiers of what a visitor may open, for the sitemap of the website.

    Always read as a visitor, whatever token comes with the request: the list is made for the
    search engines."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    # shortcut: a sitemap holds 50,000 addresses at most; past this, make several sitemaps
    LIMIT = 10000

    @extend_schema(exclude=True)
    def get(self, request):
        visitor = AnonymousUser()

        def ids(queryset):
            return list(
                queryset.order_by("pk").values_list("pk", flat=True)[: self.LIMIT]
            )

        return Response(
            {
                "dataset": ids(Dataset.objects.all()),
                "file": ids(visible_files(visitor)),
                "software": ids(visible_to(Software.objects.all(), visitor)),
                "hardware": ids(visible_to(Hardware.objects.all(), visitor)),
            }
        )
