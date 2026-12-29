"""Intent: Build the image of a project on the local Docker host."""

from cerberus.platform.docker import DockerRunner, checked
from cerberus.platform.interfaces import ProjectImage, ProjectSource
from cerberus.projects.content import GitContent
from cerberus.projects.errors import ProjectBuildError
from cerberus.projects.reports import failure_text

IMAGE_PREFIX = "cerberus-proj-"
TAG_CHARS = 12
BUILD_SECONDS_MAX = 15 * 60

# ==================== HELPERS ====================


def _reference(name: str, source: ProjectSource) -> str:
    """Return the image name of one project at one commit."""
    return f"{IMAGE_PREFIX}{name}:{source.commit.commit_sha[:TAG_CHARS]}"


# ==================== CORE ====================


# :::prv:::
# one image per commit
class LocalBuild:
    """Build project images from the content repository (the ImageProvider of local mode)."""

    def __init__(self, docker: DockerRunner, content: GitContent) -> None:
        """Keep the Docker client and the content repository."""
        self._docker = docker
        self._content = content

    async def find(self, name: str, source: ProjectSource) -> ProjectImage | None:
        """Return the image of this commit, or None when Docker does not have it.

        Functional: A different Docker failure is an error, not a missing image.
        Technical: `docker image inspect` with the name and the first 12 characters of the commit.
        Errors: DockerFailedError, DockerUnavailableError, ProgramMissingError.
        """
        reference = _reference(name, source)
        result = await self._docker(["image", "inspect", "--format", "{{.Id}}", reference])
        if result.code != 0 and b"no such image" in result.stderr.lower():
            return None
        image_id = checked(result, "image inspect").stdout.decode("ascii").strip()
        return ProjectImage(reference=reference, image_id=image_id)

    async def prepare(self, name: str, source: ProjectSource) -> ProjectImage:
        """Return the image of this commit, and build it when it is missing.

        Functional: A removed image of an old version is built again from its commit.
        Technical: The project folder goes to `docker build` as a tar archive on stdin.
        Limits: 15 minutes for the build.
        Errors: ProjectBuildError, ContentUnavailableError,
            DockerFailedError, DockerUnavailableError, ProgramMissingError.
        """
        if found := await self.find(name, source):
            return found
        reference = _reference(name, source)
        archive = await self._content.archive(source)
        args = ["build", "--progress=plain", "--tag", reference, "-"]
        built = await self._docker(args, BUILD_SECONDS_MAX, stdin=archive)
        if built.timed_out:
            reason = failure_text("The build takes longer than 15 minutes.", built)
            raise ProjectBuildError(details={"reason": reason})
        if built.code != 0:
            reason = failure_text("The image does not build.", built)
            raise ProjectBuildError(details={"reason": reason})
        if image := await self.find(name, source):
            return image
        raise ProjectBuildError(details={"reason": "Docker does not have the built image."})
