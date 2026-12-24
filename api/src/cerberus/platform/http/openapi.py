"""Intent: Describe the error response in the OpenAPI schema."""

from typing import Any

from fastapi import FastAPI

from cerberus.platform.http.models import PROBLEM_MEDIA_TYPE, Problem

SCHEMA_REF = "#/components/schemas/"
STOCK_SCHEMAS = ("HTTPValidationError", "ValidationError")


def _rewrite(schema: dict[str, Any]) -> None:
    """Give every operation the Problem default response.

    Functional: Removes the stock 422 response and its schemas.
    Technical: Edits the schema in place; a second run changes nothing.
    """
    schemas = schema.setdefault("components", {}).setdefault("schemas", {})
    problem = Problem.model_json_schema(ref_template=SCHEMA_REF + "{model}")
    schemas.update(problem.pop("$defs", {}))
    schemas["Problem"] = problem
    content = {PROBLEM_MEDIA_TYPE: {"schema": {"$ref": f"{SCHEMA_REF}Problem"}}}
    stock_ref = f"{SCHEMA_REF}{STOCK_SCHEMAS[0]}"
    for path in schema.get("paths", {}).values():
        for operation in path.values():
            responses = operation["responses"]
            body = responses.get("422", {}).get("content", {}).get("application/json", {})
            if body.get("schema", {}).get("$ref") == stock_ref:
                del responses["422"]
            responses.setdefault("default", {"description": "Error", "content": content})
    for name in STOCK_SCHEMAS:
        schemas.pop(name, None)


def document_problems(app: FastAPI) -> None:
    """Make the OpenAPI schema of an app show the one error shape.

    Functional: Generated clients see `Problem` with its media type for every error.
    Technical: Wraps `app.openapi`, as the FastAPI documentation shows for schema changes.
    """
    build = app.openapi

    def openapi() -> dict[str, Any]:
        """Return the schema with the Problem response."""
        schema = build()
        _rewrite(schema)
        return schema

    app.openapi = openapi
