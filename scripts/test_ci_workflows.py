"""Contracts that prevent required checks or release validations disappearing."""

from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
BUILDKIT_IMAGE = (
    "mirror.gcr.io/moby/buildkit:buildx-stable-1@"
    "sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c"
)
BINFMT_IMAGE = (
    "mirror.gcr.io/tonistiigi/binfmt:latest@"
    "sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0"
)
GO_BUILD_IMAGE = (
    "mirror.gcr.io/library/golang:1.26.12-bookworm@"
    "sha256:3b99e9aac875be108f84977411858dff8155b1ee26f154a4c025139f7b3353ff"
)


def workflow(name):
    # BaseLoader preserves GitHub's `on` key and expression strings verbatim.
    return yaml.load((ROOT / f".github/workflows/{name}.yml").read_text(), Loader=yaml.BaseLoader)


class WorkflowContracts(unittest.TestCase):
    def test_container_toolchain_uses_pinned_mirrors(self):
        for name in ("container-build", "container-publish", "release-recovery"):
            document = workflow(name)
            self.assertEqual(BUILDKIT_IMAGE, document["env"]["BUILDKIT_IMAGE"])
            setup_steps = [
                step
                for job in document["jobs"].values()
                for step in job.get("steps", [])
                if step.get("uses", "").startswith("docker/setup-buildx-action@")
            ]
            self.assertTrue(setup_steps)
            self.assertTrue(all(
                step.get("with", {}).get("driver-opts") == "image=${{ env.BUILDKIT_IMAGE }}"
                for step in setup_steps
            ))

        container = workflow("container-build")
        self.assertEqual(BINFMT_IMAGE, container["env"]["BINFMT_IMAGE"])
        self.assertEqual(GO_BUILD_IMAGE, container["env"]["GO_BUILD_IMAGE"])
        qemu = next(
            step for step in container["jobs"]["images"]["steps"]
            if step.get("uses", "").startswith("docker/setup-qemu-action@")
        )
        self.assertEqual("${{ env.BINFMT_IMAGE }}", qemu["with"]["image"])
        builds = [
            step for step in container["jobs"]["images"]["steps"]
            if step.get("uses", "").startswith("docker/build-push-action@")
        ]
        self.assertTrue(all("GO_IMAGE=${{ env.GO_BUILD_IMAGE }}" in step["with"]["build-args"]
                            for step in builds))

        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertFalse(dockerfile.startswith("# syntax="))
        upstream = GO_BUILD_IMAGE.removeprefix("mirror.gcr.io/library/")
        self.assertIn(f"ARG GO_IMAGE={upstream}", dockerfile)
        self.assertIn("FROM --platform=$BUILDPLATFORM ${GO_IMAGE} AS build", dockerfile)

    def test_write_jobs_pin_external_actions_including_composites(self):
        def check_reference(ref, location, permissions):
            with self.subTest(location=location, reference=ref):
                if ref.startswith("./.github/workflows/"):
                    check_workflow(ROOT / ref, permissions)
                elif ref.startswith("./"):
                    folder = ROOT / ref
                    manifest = next(p for p in (folder / "action.yml", folder / "action.yaml") if p.is_file())
                    action = yaml.load(manifest.read_text(), Loader=yaml.BaseLoader)
                    for step in action["runs"].get("steps", []):
                        if "uses" in step:
                            check_reference(step["uses"], ref, permissions)
                elif ref.startswith("docker://"):
                    self.assertRegex(ref, r"@sha256:[a-f0-9]{64}$")
                else:
                    self.assertRegex(ref, r"@[a-f0-9]{40}$")

        def check_workflow(path, inherited):
            doc = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
            for job_id, job in doc["jobs"].items():
                permissions = job.get("permissions", doc.get("permissions", inherited))
                if permissions != "write-all" and not (
                    isinstance(permissions, dict) and "write" in permissions.values()
                ):
                    continue
                for step in [job, *job.get("steps", [])]:
                    if "uses" in step:
                        check_reference(step["uses"], f"{path.name}/{job_id}", permissions)

        for path in (ROOT / ".github/workflows").glob("*.y*ml"):
            check_workflow(path, {})

    def test_pr_checks_always_start(self):
        for name in ("build", "browser-ui"):
            triggers = workflow(name)["on"]
            self.assertIn("pull_request", triggers)
            self.assertFalse(triggers["pull_request"])

    def test_build_gate_waits_for_every_validation_and_rejects_skips(self):
        jobs = workflow("build")["jobs"]
        gate = jobs["build"]
        required = {"plan", "docs", "quality", "fuzz", "race", "terminal", "packages",
                    "containers", "endurance", "windows", "windows-package", "macos"}
        self.assertEqual(required, set(gate["needs"]))
        self.assertEqual("${{ !cancelled() }}", gate["if"])
        command = gate["steps"][-1]["run"]
        self.assertEqual(required, set(command.split("--required ")[1].split(" --docs-skips")[0].split()))
        self.assertEqual({"quality", "fuzz", "race", "terminal", "packages"},
                         set(command.split("--docs-skips ")[1].split()))
        self.assertIn("build", jobs["publish-containers"]["needs"])

    def test_windows_archive_has_no_fuzz_race_terminal_or_quality_dependency(self):
        for name in ("build", "release"):
            jobs = workflow(name)["jobs"]
            self.assertIn("packages", jobs["windows-package"]["needs"])
            forbidden = {"build", "validate", "quality", "fuzz", "race", "terminal", "windows"}
            self.assertFalse(forbidden.intersection(jobs["windows-package"]["needs"]))
            self.assertFalse(forbidden.intersection(jobs["packages"].get("needs", [])))
        package = workflow("package-snapshot")["jobs"]["package"]
        upload = package["steps"][-1]
        self.assertEqual("windows-x64-release-zip", upload["with"]["name"])
        download = workflow("windows-package")["jobs"]["package"]["steps"][2]
        self.assertEqual(upload["with"]["name"], download["with"]["name"])
        self.assertNotIn("run-id", download["with"])
        self.assertNotIn("github-token", download["with"])

    def test_original_check_names_have_documentation_fast_paths(self):
        expected = {"windows": ("windows", "Native Windows x64"),
                    "windows-package": ("package", "Windows release ZIP"),
                    "endurance": ("endurance", "Endurance (${{ matrix.os }})"),
                    "container-build": ("images", "Images (${{ matrix.id }})")}
        for name, (job_id, check) in expected.items():
            document = workflow(name)
            self.assertEqual("true", document["on"]["workflow_call"]["inputs"]["full"]["default"])
            job = document["jobs"][job_id]
            self.assertEqual(check, job["name"])
            self.assertNotIn("if", job)
            self.assertTrue(any(step.get("name") == "Report documentation fast path" for step in job["steps"]))
            for step in job["steps"][2:]:
                self.assertIn("inputs.full", step["if"])
        browser = workflow("browser-ui")["jobs"]["browser"]
        self.assertEqual(["chromium", "firefox"], browser["strategy"]["matrix"]["browser"])
        self.assertEqual("${{ !cancelled() }}", browser["if"])

    def test_superseded_runs_release_their_qualification_jobs(self):
        for name in ("build", "browser-ui"):
            concurrency = workflow(name)["concurrency"]
            self.assertEqual("true", concurrency["cancel-in-progress"])
            self.assertIn("github.event.pull_request.number || github.ref", concurrency["group"])

        # On a live docs run the package build is deliberately skipped. On a
        # full run only verified packages may reach native platform tests.
        jobs = workflow("build")["jobs"]
        for name in ("macos", "windows-package"):
            self.assertEqual(
                "${{ !cancelled() && needs.plan.result == 'success' && "
                "(needs.plan.outputs.mode == 'docs' || needs.packages.result == 'success') }}",
                jobs[name]["if"])

    def test_releases_preserve_all_final_gates(self):
        document = workflow("release")
        self.assertEqual({"push"}, set(document["on"]))
        self.assertEqual(["v*.*.*"], document["on"]["push"]["tags"])
        jobs = document["jobs"]
        self.assertNotIn("recover-publication", jobs)
        self.assertEqual("Validate tagged commit before publishing", jobs["validate"]["name"])
        self.assertEqual("always()", jobs["validate"]["if"])
        self.assertEqual({"docs", "quality", "fuzz", "race", "terminal", "packages"}, set(jobs["validate"]["needs"]))
        self.assertEqual({"validate", "browser", "windows", "windows-package", "endurance", "containers",
                          "gui-installer", "sign-macos", "macos"},
                         set(jobs["release"]["needs"]))
        for name in ("docs", "quality", "fuzz", "race", "terminal", "packages"):
            self.assertNotIn("if", jobs[name])
            self.assertEqual("${{ github.ref_name }}", jobs[name]["with"]["release_tag"])

    def test_only_release_signing_can_access_apple_keys(self):
        release = workflow("release")["jobs"]
        signer = release["sign-macos"]
        self.assertEqual("apple-signing", signer["environment"])
        self.assertEqual({"contents": "read"}, signer["permissions"])
        self.assertEqual({"validate", "packages"}, set(signer["needs"]))
        self.assertEqual({"amd64", "arm64"}, {row["arch"] for row in signer["strategy"]["matrix"]["include"]})
        self.assertIn("github.repository == 'fantuz/entropy-service'", signer["if"])
        self.assertIn("github.ref_type == 'tag'", signer["if"])
        for step in signer["steps"]:
            if "uses" in step:
                self.assertRegex(step["uses"], r"@[0-9a-f]{40}$")
        self.assertTrue(any("--stage-only" in step.get("run", "") for step in signer["steps"]))
        exposed = [step["run"] for job in release.values() for step in job.get("steps", [])
                   if "secrets.APPLE_" in str(step)]
        self.assertEqual(["bash scripts/apple_keychain.sh"], exposed)
        mac = workflow("macos")
        self.assertNotIn("secrets.APPLE_", str(mac))
        self.assertEqual("false", mac["on"]["workflow_call"]["inputs"]["notarized"]["default"])
        self.assertIn("sign-macos", release["macos"]["needs"])
        self.assertEqual("true", release["macos"]["with"]["notarized"])
        for arch in ("amd64", "arm64"):
            self.assertEqual("${{ needs.sign-macos.outputs." + arch + "_id }}",
                             release["macos"]["with"]["signed_" + arch + "_id"])
        for job in mac["jobs"].values():
            self.assertTrue(any("test_macos_finder.py" in s.get("run", "") and "--require-notarized" in s["run"]
                                for s in job["steps"]))
        self.assertIn("--notarized macos-apps", str(mac["jobs"]["macos"]["steps"]))

    def test_published_release_downloads_checked_with_read_only_access(self):
        document = workflow("ci-docs")
        self.assertEqual({"contents": "read"}, document["permissions"])
        steps = document["jobs"]["docs"]["steps"]
        fetch = next(s for s in steps if "gh api --paginate" in s.get("run", ""))
        audit = next(s for s in steps if "--check-published" in s.get("run", ""))
        self.assertLess(steps.index(fetch), steps.index(audit))
        self.assertIn("published-assets.jsonl", fetch["run"])
        self.assertIn("published-assets.jsonl", audit["run"])
        self.assertNotIn("GH_TOKEN", audit.get("env", {}))

    def test_publication_uses_rendered_notes_and_verified_tag(self):
        for workflow_name, job, renderer in (
            ("release", "release", "scripts/release_notes.py"),
            ("release-recovery", "recover", "../tools/scripts/release_notes.py"),
        ):
            steps = workflow(workflow_name)["jobs"][job]["steps"]
            render = next(s for s in steps if f"python3 {renderer} " in s.get("run", ""))
            publish = next(s for s in steps if s.get("uses", "").startswith("goreleaser/"))
            self.assertLess(steps.index(render), steps.index(publish))
            self.assertIn("--output \"$RUNNER_TEMP/release-notes.md\"", render["run"])
            self.assertNotIn("--release-notes=docs/", publish["with"]["args"])
            if job == "release":
                self.assertTrue(any('ci_release_tag.py --check-target "$GITHUB_SHA"' in s.get("run", "")
                                    for s in steps[:steps.index(publish)]))
                self.assertIn("steps.release-notes.outputs.args", publish["with"]["args"])
            else:
                self.assertEqual(render["working-directory"], "source")
                self.assertIn("runner.temp }}/release-notes.md", publish["with"]["args"])

    def test_release_recovery_uses_default_branch_workflow_code(self):
        document = workflow("release-recovery")
        self.assertEqual({"repository_dispatch"}, set(document["on"]))
        self.assertEqual(["release-recovery"], document["on"]["repository_dispatch"]["types"])

        recover = document["jobs"]["recover"]
        checkout = recover["steps"][0]
        self.assertEqual("${{ github.sha }}", checkout["with"]["ref"])
        self.assertEqual("false", checkout["with"]["persist-credentials"])
        validation = next(step for step in recover["steps"] if step.get("id") == "validation")
        self.assertEqual("${{ github.event.client_payload.release_tag }}", validation["env"]["RELEASE_TAG"])
        self.assertEqual("${{ github.event.client_payload.validated_run_id }}", validation["env"]["VALIDATED_RUN"])
        latest_checkout = document["jobs"]["latest"]["steps"][0]
        self.assertEqual("${{ github.sha }}", latest_checkout["with"]["ref"])
        self.assertEqual("false", latest_checkout["with"]["persist-credentials"])
        self.assertNotIn("inputs.", (ROOT / ".github/workflows/release-recovery.yml").read_text())

    def test_offline_bundles_gate_publication_and_use_exact_exports(self):
        jobs = workflow("container-build")["jobs"]
        self.assertEqual("images", jobs["bundles"]["needs"])
        builds = [step for step in jobs["images"]["steps"] if step.get("uses", "").startswith("docker/build-push-action@")]
        self.assertEqual(2, len(builds))
        for step in builds:
            self.assertNotIn("load", step["with"])
            self.assertTrue(step["with"]["outputs"].startswith("type=oci,dest="))
        self.assertEqual("container-oci-bundles", jobs["bundles"]["steps"][-1]["with"]["name"])
        release = workflow("release")["jobs"]["release"]["steps"]
        self.assertTrue(any(step.get("with", {}).get("name") == "container-oci-bundles" for step in release))
        self.assertTrue(any("--oci-artifacts bin/oci-release" in step.get("run", "") for step in release))
        publication = workflow("container-publish")["jobs"]["publish"]["steps"]
        self.assertTrue(any(step.get("with", {}).get("pattern") == "container-oci-bundles" for step in publication))

    def test_container_backfill_uses_default_branch_workflow_code(self):
        document = workflow("container-backfill")
        self.assertEqual({"repository_dispatch"}, set(document["on"]))
        self.assertEqual(["container-backfill"], document["on"]["repository_dispatch"]["types"])

        jobs = document["jobs"]
        release = jobs["release"]
        resolver = next(step for step in release["steps"] if step.get("id") == "release")
        self.assertEqual("${{ github.event.client_payload.release_tag }}", resolver["env"]["RELEASE_TAG"])
        self.assertEqual("${{ steps.release.outputs.release_tag }}", release["outputs"]["release_tag"])

        self.assertEqual("./.github/workflows/container-build.yml", jobs["images"]["uses"])
        self.assertEqual("./.github/workflows/container-publish.yml", jobs["publish"]["uses"])
        self.assertEqual("${{ needs.release.outputs.release_tag }}", jobs["publish"]["with"]["tag"])

    def test_optional_oci_downloads_have_explicit_consumer_directories(self):
        # download-artifact v8 flattens one pattern match even without
        # merge-multiple. Pin the destination instead of assuming a name folder.
        expected = {
            "container-publish": ["tested-images/container-oci-bundles"],
            "release-recovery": ["source/bin/oci-release-download/container-oci-bundles",
                                 "source/tested-images/container-oci-bundles"],
        }
        for name, paths in expected.items():
            downloads = [step["with"] for job in workflow(name)["jobs"].values()
                         for step in job.get("steps", [])
                         if step.get("with", {}).get("pattern") == "container-oci-bundles"]
            with self.subTest(workflow=name):
                self.assertEqual(paths, [step["path"] for step in downloads])
                self.assertTrue(all(step.get("merge-multiple") == "true" for step in downloads))
                self.assertTrue(all("name" not in step for step in downloads))

    def test_native_packages_are_built_once_tested_and_promoted(self):
        steps = workflow("package-snapshot")["jobs"]["package"]["steps"]
        builds = [s["with"]["args"] for s in steps if s.get("uses", "").startswith("goreleaser/")]
        self.assertEqual("release --skip=publish --clean", builds[0])
        self.assertIn("--skip=publish", builds[1])
        self.assertIn("native-dry-run.yml", builds[1])
        staged = {s.get("with", {}).get("name"): s["with"]["path"] for s in steps if s.get("uses", "").startswith("actions/upload-artifact@")}
        self.assertEqual(staged["native-release-payloads"], "bin/native-release/")
        for name in ("macos-cli-archives", "windows-x64-release-zip"):
            self.assertTrue(all(line.startswith("bin/native-release/") for line in staged[name].splitlines()))
            self.assertIn("bin/native-release/checksums.txt", staged[name])
        windows = workflow("windows-package")["jobs"]["package"]["steps"]
        self.assertTrue(any("--checksums windows-release/checksums.txt" in s.get("run", "") for s in windows))
        release = workflow("release")["jobs"]["release"]["steps"]
        self.assertTrue(any(s.get("with", {}).get("name") == "native-release-payloads" for s in release))
        self.assertTrue(any("scripts/native_release.py prepare --native bin/native-release" in s.get("run", "") for s in release))

    def test_macos_compatibility_and_publisher_use_qualified_artifact_ids(self):
        document = workflow("macos")
        inputs = document["on"]["workflow_call"]["inputs"]
        self.assertEqual("true", inputs["compatibility"]["default"])

        build_call = workflow("build")["jobs"]["macos"]
        release_call = workflow("release")["jobs"]["macos"]
        self.assertEqual("false", build_call["with"]["compatibility"])
        self.assertEqual("true", release_call["with"]["compatibility"])

        mac = document["jobs"]
        compatibility = mac["compatibility"]
        self.assertEqual("macos-26", compatibility["runs-on"])
        self.assertEqual("macos", compatibility["needs"])
        self.assertIn("inputs.compatibility", compatibility["if"])
        self.assertNotIn("continue-on-error", compatibility)
        download = next(s["with"] for s in compatibility["steps"]
                        if s.get("uses", "").startswith("actions/download-artifact@"))
        self.assertEqual("${{ needs.macos.outputs.arm64_artifact_id }}", download["artifact-ids"])
        self.assertEqual("true", download["merge-multiple"])
        self.assertTrue(any("test_macos_finder.py" in s.get("run", "") for s in compatibility["steps"]))

        # The oldest system that selects the native windows is a release gate
        # of the same kind: the same artifact, launched without Homebrew.
        floor = mac["floor"]
        self.assertEqual(("macos-14", "macos"), (floor["runs-on"], floor["needs"]))
        self.assertIn("inputs.compatibility", floor["if"])
        self.assertNotIn("continue-on-error", floor)
        delivered = next(s["with"] for s in floor["steps"]
                         if s.get("uses", "").startswith("actions/download-artifact@"))
        self.assertEqual("${{ needs.macos.outputs.arm64_artifact_id }}", delivered["artifact-ids"])
        runs = " ".join(s.get("run", "") for s in floor["steps"])
        self.assertIn("test_macos_finder.py --packages macos-apps --os-major 14 --arch arm64 --native-only", runs)
        self.assertIn("test_native_monitor.py", runs)
        self.assertNotIn("brew ", runs)

        publishing = workflow("release")["jobs"]["release"]["steps"]
        ids = next(s for s in publishing if s.get("id") == "macos-artifacts")
        self.assertEqual({"${{ needs.macos.outputs.amd64_artifact_id }}",
                          "${{ needs.macos.outputs.arm64_artifact_id }}"}, set(ids["env"].values()))
        download = next(s["with"] for s in publishing if s.get("with", {}).get("path") == "bin/macos-gui")
        self.assertEqual("${{ steps.macos-artifacts.outputs.ids }}", download["artifact-ids"])

    def test_macos_intel_gui_uses_an_immutable_bottled_runtime(self):
        job = workflow("macos")["jobs"]["macos"]
        matrix = {entry["arch"]: entry for entry in job["strategy"]["matrix"]["include"]}
        self.assertEqual("45", matrix["amd64"]["timeout_minutes"])
        self.assertEqual("35", matrix["arm64"]["timeout_minutes"])
        self.assertEqual("1", job["env"]["HOMEBREW_NO_AUTO_UPDATE"])
        self.assertEqual("4851c1f19466880a685aafb3241e4b20328a0c72",
                         job["env"]["INTEL_HOMEBREW_CORE_SHA"])

        pin = next(step for step in job["steps"] if step.get("id") == "intel-bottles")
        self.assertNotIn("continue-on-error", pin)
        self.assertIn("matrix.arch == 'amd64'", pin["if"])
        self.assertIn("steps.archives.outcome == 'success'", pin["if"])
        for required in (
            "HOMEBREW_NO_INSTALL_FROM_API=1",
            "for attempt in 1 2 3",
            "delay=$((attempt * 5))",
            'if [[ "$attempt" == 3 ]]',
            "return 1",
            "core=$(brew --repository homebrew/core)",
            'if [[ ! -d "$core/.git" ]]',
            'git init --quiet "$core"',
            'git -C "$core" remote add origin https://github.com/Homebrew/homebrew-core.git',
            'retry_network git -C "$core" fetch --no-tags --depth=1 origin "$CORE_SHA"',
            "checkout --detach",
            "rev-parse HEAD",
        ):
            self.assertIn(required, pin["run"])
        self.assertNotIn("brew tap --force", pin["run"])
        self.assertNotIn("git clone", pin["run"])
        self.assertLess(pin["run"].index("retry_network git"),
                        pin["run"].index("checkout --detach"))

        bindings = next(step for step in job["steps"] if step.get("id") == "bindings")
        self.assertIn("steps.intel-bottles.outcome == 'success'", bindings["if"])
        for required in (
            "4.22.4",
            "3.56.3",
            "feac21bdf3f9625e7ee42e7e2398ad4c07a37c0b3d976aab6365ad4c0d5aaf17",
            "fe7694cb7e11b373bd8f20f7268a9123a87f46b2534b2a1693aa63fbefd65008",
            "--force-bottle",
            "poured_from_bottle",
            "--formula gtk4 pygobject3",
        ):
            self.assertIn(required, bindings["run"])
        self.assertNotIn("--installed", bindings["run"])

        formula = next(step for step in job["steps"]
                       if step.get("name") == "Install and exercise the pinned Homebrew formula on Intel")
        self.assertIn("steps.bindings.outcome == 'success'", formula["if"])
        for name in ("Test GUI models and process lifecycle with Homebrew Python",
                     "Build and test the relocated Finder apps"):
            step = next(step for step in job["steps"] if step.get("name") == name)
            self.assertIn("steps.bindings.outcome == 'success'", step["if"])

    def test_windows_installer_qualifications_share_one_verified_executable(self):
        jobs = workflow("windows-gui-installer")["jobs"]
        build = jobs["build"]
        checkpoint = next(step for step in build["steps"] if step.get("id") == "checkpoint")
        self.assertEqual("gui-installer/*_gui_setup.exe", checkpoint["with"]["path"])
        self.assertEqual("0", checkpoint["with"]["compression-level"])
        self.assertEqual("${{ steps.checkpoint.outputs.artifact-id }}", build["outputs"]["setup_artifact_id"])

        qualify = jobs["qualify"]
        self.assertEqual("build", qualify["needs"])
        self.assertEqual({"per-user", "service"}, set(qualify["strategy"]["matrix"]["suite"]))
        self.assertEqual("false", qualify["strategy"]["fail-fast"])
        downloads = [step["with"] for step in qualify["steps"]
                     if step.get("uses", "").startswith("actions/download-artifact@")]
        self.assertEqual([{"artifact-ids": "${{ needs.build.outputs.setup_artifact_id }}",
                           "path": "gui-setup-checkpoint", "merge-multiple": "true"}], downloads)
        verify = next(step for step in qualify["steps"] if "EXPECTED_SHA256" in step.get("env", {}))
        self.assertEqual("${{ needs.build.outputs.setup_sha256 }}", verify["env"]["EXPECTED_SHA256"])
        self.assertLess(verify["run"].index("Get-FileHash"), verify["run"].index("python scripts/"))
        for scenario in ("--qualify-v260", "--service-only"):
            self.assertIn(scenario, verify["run"])

    def test_release_downloads_the_bundle_identified_by_the_installer_gate(self):
        installer = workflow("windows-gui-installer")
        self.assertEqual({"build", "qualify"}, set(installer["jobs"]["installer"]["needs"]))
        output = installer["on"]["workflow_call"]["outputs"]["gui_artifact_id"]
        self.assertEqual("${{ jobs.installer.outputs.gui_artifact_id }}", output["value"])
        steps = workflow("release")["jobs"]["release"]["steps"]
        download = next(step for step in steps if step.get("with", {}).get("path") == "bin/gui-release")
        guard = next(step for step in steps if "GUI_ARTIFACT_ID" in step.get("env", {}))
        qualified_id = "${{ needs.gui-installer.outputs.gui_artifact_id }}"
        self.assertEqual(qualified_id, guard["env"]["GUI_ARTIFACT_ID"])
        self.assertLess(steps.index(guard), steps.index(download))
        self.assertEqual({"artifact-ids": qualified_id, "merge-multiple": "true",
                          "path": "bin/gui-release"}, download["with"])

    def test_cache_maintenance_uses_only_default_branch_tools(self):
        document = workflow("cache-maintenance")
        self.assertEqual({"schedule", "workflow_dispatch"}, set(document["on"]))
        job = document["jobs"]["cleanup"]
        self.assertEqual("github.ref == format('refs/heads/{0}', github.event.repository.default_branch)", job["if"])
        checkout = job["steps"][0]
        self.assertEqual("${{ github.event.repository.default_branch }}", checkout["with"]["ref"])
        self.assertEqual("false", checkout["with"]["persist-credentials"])
        inputs = document["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual("true", inputs["dry_run"]["default"])
        self.assertEqual("string", inputs["closed_pr"]["type"])
        self.assertEqual("${{ inputs.closed_pr }}", job["steps"][1]["env"]["CLOSED_PR"])
        self.assertEqual("write", document["permissions"]["actions"])
        self.assertEqual("read", workflow("build")["permissions"]["contents"])

    def test_go_and_browser_caches_contain_inputs_only(self):
        document = yaml.load((ROOT / ".github/actions/setup-go-cache/action.yml").read_text(), Loader=yaml.BaseLoader)
        steps = document["runs"]["steps"]
        self.assertEqual("false", steps[0]["with"]["cache"])
        caches = [step for step in steps if step.get("uses", "").startswith("actions/cache@")]
        self.assertEqual(2, len(caches))
        self.assertEqual({"${{ steps.paths.outputs.modules }}", "${{ steps.paths.outputs.build }}"},
                         {step["with"]["path"] for step in caches})
        self.assertIn("inputs.profile", caches[1]["with"]["key"])
        self.assertIn("hashFiles('**/*.go'", caches[1]["with"]["key"])
        browser_steps = workflow("browser-ui")["jobs"]["browser"]["steps"]
        browser_cache = next(step for step in browser_steps if step.get("uses", "").startswith("actions/cache@"))
        self.assertIn("matrix.browser", browser_cache["with"]["key"])
        self.assertIn("steps.playwright.outputs.version", browser_cache["with"]["key"])
        install = next(step for step in browser_steps if step.get("name") == "Install OS dependencies and verify matching browser revision")
        self.assertIn("install-deps", install["run"])
        self.assertIn("playwright install ${{ matrix.browser }}", install["run"])
        self.assertNotIn("cache-hit", install["if"])

    def test_armeb_records_are_discovered_deterministically(self):
        steps = workflow("ci-docs")["jobs"]["docs"]["steps"]
        command = next(step["run"] for step in steps
                       if step.get("name") == "Validate ARMEB qualification schema and evidence boundaries")
        self.assertIn("find docs/hardware-validation/armeb -type f -name record.json -print0", command)
        self.assertIn("sort -z", command)
        self.assertIn('validate_armeb_qualification.py "$record"', command)
        self.assertIn("if [[ -d docs/hardware-validation/armeb ]]", command)
