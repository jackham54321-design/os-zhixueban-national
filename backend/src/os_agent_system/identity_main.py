"""Dedicated public identity application entry point.

The identity process intentionally exposes only authentication, role-grant and
health routes.  Learning, pilot, QA and deployment-attestation routes remain in
the runtime process.
"""

from os_agent_system.main import create_identity_app

app = create_identity_app()

__all__ = ["app", "create_identity_app"]
