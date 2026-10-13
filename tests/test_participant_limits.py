"""Boundary checks for fixed participant resource and artifact limits."""
import json
import subprocess
from unittest.mock import patch
import pytest
from triad_bluff.resources import ResourceLimits
from triad_bluff.limits import MAX_RAM_BYTES, MAX_GPU_BYTES, MAX_SUBMISSION_BYTES, validate_image_size
from triad_bluff.submissions import inspect_image
from triad_bluff import submissions
import io
import tarfile

IMAGE = "example/agent@sha256:" + "a" * 64


def test_resource_caps_allow_boundary_and_reject_one_byte_over():
    assert ResourceLimits().ram_bytes == MAX_RAM_BYTES
    ResourceLimits(ram_bytes=MAX_RAM_BYTES, gpu_bytes=MAX_GPU_BYTES)
    for field, limit in [("ram_bytes", MAX_RAM_BYTES), ("gpu_bytes", MAX_GPU_BYTES)]:
        with pytest.raises(ValueError, match="1 GiB"):
            ResourceLimits(**{field: limit + 1})


def test_image_size_boundary_and_missing_size():
    validate_image_size({"Size": MAX_SUBMISSION_BYTES})
    for size in [MAX_SUBMISSION_BYTES + 1, -1, None, True]:
        with pytest.raises(ValueError):
            validate_image_size({"Size": size})


def test_admission_rejects_large_image_before_agent_launch():
    data = {"Size": MAX_SUBMISSION_BYTES + 1}
    with patch("triad_bluff.submissions.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps([data]))):
        with pytest.raises(ValueError, match="1.5 GiB"):
            inspect_image(IMAGE)


def test_archive_cannot_override_complete_submission_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(submissions, "MAX_SUBMISSION_BYTES", 1024)
    path = tmp_path / "submission.tar.gz"
    with tarfile.open(path, "w:gz") as stream:
        member = tarfile.TarInfo("model.bin")
        member.size = 1025
        stream.addfile(member, io.BytesIO(b"a" * member.size))
    assert path.stat().st_size < 1024
    with pytest.raises(ValueError, match="extraction limits"):
        submissions.safe_extract_tar(path, tmp_path / "extracted", max_total_bytes=10000, max_file_bytes=10000)
