"""Local runtime-only package (V3-05A).

This package exists solely so the fixture/local-only Prefect
orchestration experiment of
``docs/architecture/2026-10-25-v3-05a-prefect-local-operational-poc-adr.md``
has an isolated home that no domain, application, persistence,
candidate-store, V2, CLI, trading, or OpenClaw/Gateway module can
reach by accident. It deliberately exports nothing and imports
nothing: importing ``trader.runtime`` has no side effect, and the one
module it hosts (``sidecar_prefect_poc``) is imported only by the
hermetic POC tests. No production module may import this package or
its module; Prefect is an optional extra (``v3-prefect-poc``), never
a runtime dependency of the installed package.
"""
