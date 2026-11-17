from fastapi.routing import APIRoute

from backend.main import app


def test_every_operation_has_an_id_and_a_one_line_docstring():
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    for route in routes:
        assert route.operation_id == route.name, route.path
        docstring = (route.endpoint.__doc__ or "").strip()
        assert docstring, route.path
        assert "\n" not in docstring, route.path


def test_no_operation_has_optional_inputs():
    schema = app.openapi()
    components = schema["components"]["schemas"] if "components" in schema else {}
    for path, operations in schema["paths"].items():
        for operation in operations.values():
            for parameter in operation.get("parameters", []):
                assert parameter["required"], (path, parameter["name"])
            body = operation.get("requestBody")
            if body:
                assert body["required"], path
                ref = body["content"]["application/json"]["schema"]["$ref"]
                fields = components[ref.split("/")[-1]]
                assert set(fields["properties"]) == set(fields["required"]), path
