"""Project-layer errors, all user-fixable and surfaced by the API/CLI."""

from ..errors import ScriptError


class ProjectError(ScriptError):
    """Base class for project schema, storage and operation errors."""


class ProjectFormatError(ProjectError):
    """The project file is malformed or missing required data."""


class ProjectVersionError(ProjectError):
    """The project needs a newer (or unsupported) schema version."""


class OperationError(ProjectError):
    """A project operation was rejected by validation."""


class ProjectConflictError(ProjectError):
    """The project file changed on disk behind the open session."""
