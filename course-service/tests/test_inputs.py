"""Границы входных данных проверяются отдельно от HTTP и БД."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.web.inputs import (
    AssignmentUpdate,
    CheckEvent,
    CourseUpdate,
    ReviewUpdate,
    SubmissionCreate,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("limit", [3, 10])
def test_valid_attempt_limits(limit):
    assert AssignmentUpdate(attempts_limit=limit).attempts_limit == limit


@pytest.mark.parametrize("limit", [2, 11, 3.5, True])
def test_invalid_attempt_limits(limit):
    with pytest.raises(ValidationError):
        AssignmentUpdate(attempts_limit=limit)


@pytest.mark.parametrize("fields", [{}, {"status": None}, {"teacher_id": uuid4()}])
def test_course_patch_rejects_empty_null_and_reassignment(fields):
    with pytest.raises(ValidationError):
        CourseUpdate.model_validate(fields)


@pytest.mark.parametrize("mark", [0, 100, 91.5])
def test_grade_boundaries(mark):
    assert ReviewUpdate(mark=mark).mark == mark


@pytest.mark.parametrize("mark", [-1, 101, False])
def test_invalid_grade(mark):
    with pytest.raises(ValidationError):
        ReviewUpdate(mark=mark)


@pytest.mark.parametrize("url", ["file:///tmp/work", "ftp://example.org", "not a URL"])
def test_repository_requires_http(url):
    with pytest.raises(ValidationError):
        SubmissionCreate(assignment_id=uuid4(), repository_url=url)


@pytest.mark.parametrize("status,mark", [("COMPLETED", None), ("FAILED", 90)])
def test_check_status_must_match_score(status, mark):
    with pytest.raises(ValidationError):
        CheckEvent(event_id=uuid4(), submission_id=uuid4(), status=status, mark=mark)
