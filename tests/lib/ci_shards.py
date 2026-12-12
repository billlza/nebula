"""Stable CI assignment. Durations affect placement only, never selection or timeouts."""

from __future__ import annotations

from typing import Any

# Rounded seconds from successful December 2026 macOS and Ubuntu runs. Only
# expensive cases need a specific estimate. Others use the mean for the suite
# after those outliers are removed. Shard one also runs the CTest baseline.
_CTEST_SECONDS = 100
_SUITE_SECONDS = {
    "abi": 3,
    "bench": 6,
    "build": 4,
    "check": 1,
    "run": 5,
    "safety": 1,
    "test": 6
}
_CASE_SECONDS = {
    "BLD-013-system-no-std-smoke-build-policy-markers": 27,
    "BLD-020-freestanding-transaction-and-toolchain": 47,
    "TST-035-workspace-root-lock-drives-member-resolution": 23,
    "TST-104-official-crypto-random-bytes-huge-error": 25,
    "TST-105-installed-binary-official-crypto-git-smoke": 22,
    "TST-113-official-tls-package-smoke": 33,
    "TST-114-official-tls-partial-ca-bundle-rejected": 34,
    "TST-115-official-tls-default-roots-self-signed-rejected": 33,
    "TST-118-official-tls-http-client-smoke": 40,
    "TST-120-official-tls-dial-host-http-smoke": 53,
    "TST-124-official-tls-http-head-no-body-smoke": 59,
    "TST-131-official-pqc-protocols-package-smoke": 21,
    "TST-142-official-tls-http-until-eof-limit-incremental": 34,
    "TST-147-official-tls-hostname-mismatch-rejected": 32,
    "TST-148-official-tls-split-brain-server-name-rejected": 48,
    "TST-149-installed-binary-official-tls-path-smoke": 34,
    "TST-152-official-crypto-aead-known-answer": 21,
    "TST-155-official-qcomm-sim-bb84-smoke": 23,
    "TST-156-example-pqc-secure-service-e2e": 78,
    "TST-157-example-qcomm-bb84-lab-smoke": 20,
    "TST-164-example-hello-api-smoke": 20,
    "TST-173-install-prefix-backend-sdk-opt-in-smoke": 25,
    "TST-180-official-tls-server-name-contract": 28,
    "TST-181-official-tls13-only-server-required": 29,
    "TST-182-official-tls-client-cert-required-rejected": 35,
    "TST-185-example-pqc-signed-service-verify-smoke": 23,
    "TST-199-competitive-benchmark-nebula-runner-smoke": 29,
    "TST-207-example-cli-service-workspace-root-smoke": 205,
    "TST-208-example-cli-service-workspace-integration-smoke": 62,
    "TST-209-example-cli-service-workspace-drain-status-smoke": 74,
    "TST-210-example-cli-service-workspace-reverse-proxy-smoke": 67,
    "TST-212-example-cli-service-workspace-config-catalog-smoke": 66,
    "TST-213-example-cli-service-workspace-config-persistence-smoke": 92,
    "TST-214-example-cli-service-workspace-config-reverse-proxy-smoke": 65,
    "TST-215-example-cli-service-workspace-auth-smoke": 54,
    "TST-216-example-cli-service-workspace-https-ctl-smoke": 38,
    "TST-218-example-cli-service-workspace-startup-preflight-smoke": 24,
    "TST-221-example-release-control-plane-workspace-root-smoke": 285,
    "TST-222-example-release-control-plane-workspace-release-smoke": 129,
    "TST-223-new-control-plane-workspace-template-smoke": 53,
    "TST-224-example-release-control-plane-workspace-approval-runner-smoke": 188,
    "TST-225-official-tls-server-package-smoke": 31,
    "TST-226-official-service-tls-listener-smoke": 33,
    "TST-227-official-service-tls-mtls-principal-smoke": 34,
    "TST-228-official-tls-http2-package-smoke": 52,
    "TST-229-official-service-tls-http2-smoke": 75,
    "TST-230-official-tls-alpn-http11-fallback-smoke": 34,
    "TST-231-official-service-tls-mtls-peer-identity-smoke": 38,
    "TST-232-official-tls-http2-concurrency-diagnostic": 26,
    "TST-233-official-tls-http2-flow-control-diagnostic": 31,
    "TST-234-official-service-tls-http2-observe-debug-smoke": 39,
    "TST-236-official-tls-http2-runtime-timeline-smoke": 27,
    "TST-242-app-platform-nebula-thin-host-bench-smoke": 29,
    "TST-244-app-platform-nebula-cli-service-bench-smoke": 39,
    "TST-245-app-platform-nebula-resident-memory-smoke": 81,
    "TST-246-release-control-plane-secret-file-auth-smoke": 186,
    "TST-250-example-release-control-plane-workspace-config-catalog-smoke": 148,
    "TST-251-example-release-control-plane-workspace-config-auth-smoke": 119,
    "TST-256-release-control-plane-platform-preview-smoke": 146,
    "TST-257-release-control-plane-dag-worker-readiness-smoke": 109,
    "TST-258-release-control-plane-schedule-tick-smoke": 121,
    "TST-259-release-control-plane-broker-outbox-smoke": 118,
    "TST-260-release-control-plane-webhook-ingress-smoke": 110,
    "TST-263-release-control-plane-shell-sidecar-smoke": 158,
    "TST-264-release-control-plane-deploy-sidecar-smoke": 108,
    "TST-266-release-control-plane-postgres-preview-preflight": 56,
    "TST-267-release-control-plane-postgres-data-plane-smoke": 111,
    "TST-270-release-control-plane-lease-concurrency-smoke": 124,
    "TST-271-release-control-plane-jwt-auth-smoke": 157,
    "TST-276-release-control-plane-policy-authz-smoke": 105,
    "TST-277-release-control-plane-token-scope-authz-smoke": 91,
    "TST-278-release-control-plane-jwt-scope-authz-smoke": 125,
    "TST-279-release-control-plane-background-scope-authz-smoke": 215,
    "TST-281-runner-timeout-kills-process-group": 41,
    "TST-283-release-control-plane-publishable-standard": 150,
    "TST-284-release-control-plane-jobs-kernel-apply-retry-smoke": 112,
    "TST-287-app-platform-cpp-compare-smoke": 62,
    "TST-288-official-config-secrets-smoke": 35,
    "TST-290-control-plane-installed-preview-platform-proof-smoke": 236,
    "TST-295-official-qkd-provider-contract-smoke": 27,
    "TST-296-official-qkd-mtls-adapter-smoke": 31,
    "TST-297-thin-host-gui-host-shell-pilot-smoke": 58,
    "TST-298-nebula-ui-window-lifecycle-preview-smoke": 46,
    "TST-299-app-platform-cpp-ui-reference-smoke": 69,
    "TST-302-thin-host-app-bundle-preview-smoke": 32,
    "TST-308-app-local-env-preflight-contract-smoke": 26,
    "TST-309-app-local-runtime-context-contract-smoke": 22,
    "TST-310-app-local-sqlite-runtime-receipts-smoke": 21,
    "TST-312-app-local-startup-recovery-policy-smoke": 23,
    "TST-313-thin-host-startup-recovery-policy-smoke": 41,
    "TST-314-thin-host-app-runtime-preflight-smoke": 30,
    "TST-316-app-local-runtime-session-summary-smoke": 27,
    "TST-317-app-local-host-snapshot-readiness-smoke": 35,
    "TST-318-thin-host-media-player-skeleton-smoke": 31,
    "TST-319-media-player-command-rejection-smoke": 25,
    "TST-320-media-player-bundle-update-recovery-smoke": 30,
    "TST-323-media-player-phase1-app-flow-smoke": 26,
    "TST-325-thin-host-media-player-feasibility-smoke": 63,
    "TST-329-universeos-gate-registry-docs-contract": 26,
    "TST-333-example-universe-control-plane-smoke": 105,
    "TST-343-release-control-plane-postgres-preflight": 44,
    "TST-344-release-control-plane-sqlite-restart-migrations": 126,
    "TST-395-crypto-tls-interop": 27
}


def estimated_seconds(case: dict[str, Any]) -> int:
    return _CASE_SECONDS.get(case["id"], _SUITE_SECONDS[case["suite"]])


def ci_shard(cases: list[dict[str, Any]], index: int, total: int) -> list[dict[str, Any]]:
    """Distribute one batch of similarly expensive cases at a time.

    Assign the longest remaining case to the least loaded shard, with at most
    one case per shard in each batch. Ties use names and then shard numbers.
    Return cases in their normal order so execution remains reproducible.
    """
    if total >= len(cases) or total == 1:
        return cases[index - 1 :: total]
    loads = [_CTEST_SECONDS] + [0] * (total - 1)
    ranked = sorted(cases, key=lambda case: (-estimated_seconds(case), case["id"]))
    selected: set[str] = set()
    for offset in range(0, len(cases), total):
        order = sorted(range(total), key=loads.__getitem__)
        batch = ranked[offset : offset + total]
        for slot, case in zip(order, batch, strict=False):
            loads[slot] += estimated_seconds(case)
            if slot == index - 1:
                selected.add(case["id"])
    return [case for case in cases if case["id"] in selected]
