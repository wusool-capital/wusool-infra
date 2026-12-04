"""Every `/api/v1` operation `main.app` serves is in the Engine's OpenAPI spec, so the
generated client never misses an endpoint. The CI drift check then keeps the spec current."""

import main
from scripts.export_openapi import build_app


def _operations(paths: dict[str, dict[str, object]]) -> set[tuple[str, str]]:
    return {
        (path, method)
        for path, item in paths.items()
        if path.startswith("/api/v1")
        for method in item
    }


def test_every_served_api_operation_is_in_the_engine_spec() -> None:
    served = _operations(main.app.openapi()["paths"])
    spec = _operations(build_app("engine").openapi()["paths"])

    assert served, "main.app serves no /api/v1 routes"
    assert served - spec == set()
