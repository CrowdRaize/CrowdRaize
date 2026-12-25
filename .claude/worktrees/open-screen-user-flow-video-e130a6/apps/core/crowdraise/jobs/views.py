from typing import cast

from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.jobs import registry, services
from crowdraise.jobs.models import Job
from crowdraise.jobs.serializers import JobSerializer


def _visible_job(request: Request, job_id: str, *, owner_only: bool) -> Job:
    """The job, or 404 for an unknown id and for someone else's job (no hint that it exists)."""
    job = Job.objects.filter(pk=job_id).first()
    if job is None:
        raise NotFound()
    allowed = job.owner_id == request.user.pk if owner_only else registry.can_read(cast("User", request.user), job)
    if not allowed:
        raise NotFound()
    return job


class JobDetailView(APIView):
    @extend_schema(responses=JobSerializer, operation_id="jobs_retrieve")
    def get(self, request: Request, job_id: str) -> Response:
        return Response(JobSerializer(_visible_job(request, job_id, owner_only=False)).data)


class JobRetryView(APIView):
    @extend_schema(request=None, responses=JobSerializer, operation_id="jobs_retry")
    def post(self, request: Request, job_id: str) -> Response:
        job = _visible_job(request, job_id, owner_only=True)
        return Response(JobSerializer(services.retry(job)).data)
