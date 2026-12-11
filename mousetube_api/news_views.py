"""The news: everybody reads the published ones, administrators write them.

The rights are checked here, not in the website: the "News" page is only a door to this API.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.decorators import action
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from mousetube_api.models import News, NewsSettings
from mousetube_api.serializers import NewsSerializer, NewsSettingsSerializer
from mousetube_api.utils.audit import audit
from mousetube_api.utils.news_image import clean_picture


def news_settings():
    """The saved choices, or the default ones: reading writes nothing."""
    return NewsSettings.objects.filter(pk=1).first() or NewsSettings(pk=1)


class PublicNews:
    """The same answer for everybody: no token is read (an expired one would be refused)."""

    authentication_classes = []
    permission_classes = [AllowAny]


class NewsListView(PublicNews, ListAPIView):
    """Every published news, the newest first (the "News" page)."""

    serializer_class = NewsSerializer
    queryset = News.objects.filter(is_published=True)


class NewsDetailView(PublicNews, RetrieveAPIView):
    """One published news, for its page. A draft is not found."""

    serializer_class = NewsSerializer
    queryset = News.objects.filter(is_published=True)


class HomeNewsView(PublicNews, APIView):
    """The latest published news, as many as chosen, and how the home page shows them."""

    @extend_schema(exclude=True)
    def get(self, request):
        chosen = news_settings()
        latest = News.objects.filter(is_published=True)[: chosen.home_count]
        return Response(
            {
                "display": chosen.home_display,
                "news": NewsSerializer(latest, many=True).data,
            }
        )


class NewsAdminViewSet(ModelViewSet):
    """Every news, drafts included, and the settings of the home page. Administrators only."""

    permission_classes = [IsAdminUser]
    # shortcut: the whole list at once; paginate when the news are counted in hundreds
    pagination_class = None
    serializer_class = NewsSerializer
    queryset = News.objects.all()

    @extend_schema(request=NewsSettingsSerializer, responses=NewsSettingsSerializer)
    @action(detail=False, methods=["get", "put"], url_path="settings")
    def home_settings(self, request):
        chosen = news_settings()
        if request.method == "GET":
            return Response(NewsSettingsSerializer(chosen).data)
        serializer = NewsSettingsSerializer(chosen, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @extend_schema(exclude=True)
    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def image(self, request, pk=None):
        """Send (or replace) the image of a news, or remove it."""
        news = self.get_object()
        old = news.image.name
        news.image = (
            clean_picture(request.FILES.get("image"))
            if request.method == "POST"
            else ""
        )
        news.save(update_fields=["image"])
        if old:
            news.image.storage.delete(old)  # no orphan on the disk
        audit(
            "news_image",
            request,
            request.user,
            news_id=news.pk,
            action="set" if request.method == "POST" else "remove",
            stored=news.image.name,
        )
        return Response(NewsSerializer(news).data)
