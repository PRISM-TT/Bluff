"""Dependency exemptions require exact approved ancestry, never image claims."""

import gzip
import io
import json
import subprocess
import tarfile
from unittest.mock import patch

import pytest

from triad_bluff import image_size, limits
from triad_bluff.resources import ResourceLimits
from triad_bluff.submissions import ImageSubmission, inspect_image

BASE = "registry.example/base@sha256:" + "a" * 64
DEEP_BASE = "registry.example/deep@sha256:" + "b" * 64
TEAM = "registry.example/team@sha256:" + "c" * 64
LAYERS = ["sha256:" + char * 64 for char in "123"]


def metadata(layers, reference=BASE):
    return {
        "Os": "linux",
        "Architecture": "amd64",
        "RepoDigests": [reference],
        "RootFS": {"Layers": layers},
        "Size": 6 * 1024**3,
    }


def test_only_longest_exact_approved_prefix_is_exempt():
    target = metadata(LAYERS, TEAM)
    bases = {BASE: metadata(LAYERS[:1]), DEEP_BASE: metadata(LAYERS[:2], DEEP_BASE)}
    with patch.object(image_size, "_inspect", side_effect=bases.__getitem__):
        assert image_size.approved_base_prefix(target, [BASE, DEEP_BASE]) == (
            DEEP_BASE,
            2,
        )


@pytest.mark.parametrize(
    "layers", [LAYERS[1:], list(reversed(LAYERS)), [LAYERS[1], LAYERS[0]]]
)
def test_same_or_reordered_layers_elsewhere_do_not_authorize_exemption(layers):
    with (
        patch.object(image_size, "_inspect", return_value=metadata(LAYERS[:1])),
        pytest.raises(ValueError, match="does not extend"),
    ):
        image_size.approved_base_prefix(metadata(layers, TEAM), [BASE])


@pytest.mark.parametrize("bases", ["base:latest", ["base:latest"], [None], [{}]])
def test_mutable_or_malformed_base_approval_is_rejected(bases):
    with pytest.raises(ValueError):
        image_size.approved_base_prefix(metadata(LAYERS, TEAM), bases)


def test_base_must_confirm_digest_and_platform():
    base = metadata(LAYERS[:1])
    for field, bad in [("RepoDigests", []), ("Architecture", "arm64")]:
        with (
            patch.object(image_size, "_inspect", return_value={**base, field: bad}),
            pytest.raises(ValueError),
        ):
            image_size.approved_base_prefix(metadata(LAYERS, TEAM), [BASE])


def test_large_base_is_exempt_but_exact_participant_boundary_is_enforced():
    target = metadata(LAYERS[:2], TEAM)
    with patch.object(image_size, "_inspect", return_value=metadata(LAYERS[:1])):
        with patch.object(
            image_size,
            "exported_layer_sizes",
            return_value=[5 * 1024**3, limits.MAX_SUBMISSION_BYTES],
        ):
            report = limits.validate_image_size(target, TEAM, [BASE])
            assert (
                report["ok"]
                and report["participant_bytes"] == limits.MAX_SUBMISSION_BYTES
            )
            assert report["exempt_base_bytes"] == 5 * 1024**3
        with (
            patch.object(
                image_size,
                "exported_layer_sizes",
                return_value=[5 * 1024**3, limits.MAX_SUBMISSION_BYTES + 1],
            ),
            pytest.raises(ValueError, match="participant layers"),
        ):
            limits.validate_image_size(target, TEAM, [BASE])


def test_unapproved_large_image_retains_legacy_rejection():
    with pytest.raises(ValueError, match="complete-submission"):
        limits.validate_image_size(metadata(LAYERS, TEAM), TEAM)


def test_export_layer_count_must_match_inspect():
    with (
        patch.object(image_size, "_inspect", return_value=metadata(LAYERS[:1])),
        patch.object(image_size, "exported_layer_sizes", return_value=[100]),
        pytest.raises(ValueError, match="do not match"),
    ):
        image_size.measure_submission_image(
            TEAM, [BASE], data=metadata(LAYERS[:2], TEAM)
        )


class Export:
    def __init__(self, raw):
        self.stdout = io.BytesIO(raw)

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0


def test_compressed_layers_count_uncompressed_bytes_in_manifest_order():
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        for name, data in [
            ("base.bin", gzip.compress(b"a" * 4096)),
            ("model.bin", gzip.compress(b"b" * 1025)),
            (
                "manifest.json",
                json.dumps([{"Layers": ["model.bin", "base.bin"]}]).encode(),
            ),
        ]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    with patch.object(
        image_size.subprocess, "Popen", return_value=Export(raw.getvalue())
    ):
        assert image_size.exported_layer_sizes(TEAM) == [1025, 4096]


def test_empty_oci_layer_without_ustar_header_is_counted():
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        for name, data in [
            ("blobs/sha256/empty", bytes(1024)),
            ("manifest.json", b'[{"Layers":["blobs/sha256/empty"]}]'),
        ]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    with patch.object(
        image_size.subprocess, "Popen", return_value=Export(raw.getvalue())
    ):
        assert image_size.exported_layer_sizes(TEAM) == [1024]


def test_large_approved_image_still_enforces_agent_ram_limit():
    data = metadata(LAYERS, TEAM)
    data["Id"] = "sha256:local"
    data["Config"] = {
        "Entrypoint": ["python", "src/agent.py"],
        "User": "10000:10000",
        "Labels": {
            "org.triad-bluff." + k: v
            for k, v in {
                "protocol": "1.0",
                "runtime": "2",
                "cpu": "1",
                "ram-bytes": str(1024**3 + 1),
                "scratch-bytes": "1024",
                "gpu": "false",
                "gpu-bytes": "0",
            }.items()
        },
    }
    with (
        patch(
            "triad_bluff.submissions.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, json.dumps([data])),
        ),
        patch.object(image_size, "measure_submission_image", return_value={"ok": True}),
        pytest.raises(ValueError, match="RAM allowance"),
    ):
        inspect_image(TEAM, approved_bases=[BASE])


@pytest.mark.parametrize("command", ["match", "evaluate"])
def test_cli_forwards_approval_and_reuses_inspection(command, tmp_path, monkeypatch):
    from triad_bluff import cli
    from triad_bluff.worker import Worker

    item = ImageSubmission(TEAM, "sha256:local", ResourceLimits())
    jobs = []

    def run(self, pending, artifacts=None):
        jobs.extend(pending)
        return iter(())

    monkeypatch.setattr(Worker, "run", run)
    args = [command, "--approved-base", BASE]
    if command == "match":
        args += ["--image", TEAM, "--games", "2"]
    else:
        roster = tmp_path / "entries.json"
        roster.write_text(json.dumps({f"team-{i}": TEAM for i in range(4)}))
        args += ["--entries", str(roster), "--appearances", "1"]
    with patch("triad_bluff.submissions.inspect_image", return_value=item) as inspect:
        assert cli.main(args) == 0
    assert inspect.call_count == 1
    assert inspect.call_args.kwargs["approved_bases"] == [BASE]
    assert jobs and all(
        value is item for job in jobs for value in job.commands.values()
    )
