"""Render an ECS service or migration task definition from the active revision."""

import argparse
import json
from pathlib import Path

APP_CONTAINER = "order-inventory-system"
READ_ONLY_FIELDS = (
    "taskDefinitionArn", "revision", "status", "requiresAttributes",
    "compatibilities", "registeredAt", "registeredBy", "deregisteredAt",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("image")
    parser.add_argument("output", type=Path)
    parser.add_argument("--migration-secret-arn")
    args = parser.parse_args()

    definition = json.loads(args.input.read_text(encoding="utf-8"))
    for field in READ_ONLY_FIELDS:
        definition.pop(field, None)

    container = next(
        (item for item in definition["containerDefinitions"] if item["name"] == APP_CONTAINER),
        None,
    )
    if container is None:
        parser.error(f"Task definition must include {APP_CONTAINER}.")
    container["image"] = args.image
    container["readonlyRootFilesystem"] = True
    container["stopTimeout"] = 35
    container["healthCheck"] = {
        "command": ["CMD", "python", "-c",
                    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"],
        "interval": 30,
        "timeout": 5,
        "retries": 3,
        "startPeriod": 15,
    }
    if args.migration_secret_arn:
        definition["family"] += "-migration"
        definition["containerDefinitions"] = [container]
        container.pop("healthCheck")
        container.pop("dependsOn", None)
        container.pop("entryPoint", None)
        container["command"] = ["alembic", "upgrade", "head"]
        container["portMappings"] = []
        container["environment"] = [
            item for item in container.get("environment", []) if item["name"] != "DATABASE_URL"
        ]
        container["secrets"] = [
            item for item in container.get("secrets", []) if item["name"] != "DATABASE_URL"
        ] + [{"name": "DATABASE_URL", "valueFrom": args.migration_secret_arn}]

    args.output.write_text(json.dumps(definition, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
