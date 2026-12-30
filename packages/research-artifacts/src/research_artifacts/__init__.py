"""Verify and materialize local research artifacts by content identity."""

from .local import ArtifactError, ArtifactRef, materialize_local

__all__ = ["ArtifactError", "ArtifactRef", "materialize_local"]
