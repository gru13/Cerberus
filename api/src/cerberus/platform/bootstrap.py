"""Intent: Prepare the database for a start of Cerberus (`cerberus migrate`)."""

from sqlalchemy.ext.asyncio import AsyncSession

from cerberus.config import Settings
from cerberus.errors import CerberusError
from cerberus.platform.db.migrate import Upgrade, upgraded_database
from cerberus.platform.identity.schemas import SeededIdentity
from cerberus.platform.identity.service import seed_identity
from cerberus.platform.logging import EntityRef, LogContext, log_context, log_event
from cerberus.platform.providers import identity_seed

SERVICE_NAME = "migrate"
SERVICE = EntityRef(type="Service", id=SERVICE_NAME)


def _log_upgrade(upgrade: Upgrade) -> None:
    """Log the successful upgrade with the revision change.

    Functional: The line names the database and both revisions, but not the URL.
    Technical: The revisions go in `detail`.
    """
    log_event(
        level="info",
        event="db.migrate",
        msg="The database schema is up to date.",
        subject=SERVICE,
        predicate="migrates",
        object_=EntityRef(type="Database", id=upgrade.database),
        detail=f"from={upgrade.revision_before} to={upgrade.revision_after}",
    )


def _log_seed(identity: SeededIdentity) -> None:
    """Log the first creation of the seeded identity.

    Functional: The line carries the organization id and the user id.
    Technical: Binds both ids only for this line.
    """
    with log_context(LogContext(org_id=str(identity.org_id), user_id=str(identity.user_id))):
        log_event(
            level="info",
            event="db.seed",
            msg="The migration creates the local user.",
            subject=SERVICE,
            predicate="seeds",
            object_=EntityRef(type="User", id=str(identity.user_id)),
        )


async def migrate_database(settings: Settings) -> Upgrade:
    """Upgrade the schema, then seed the identity of the mode.

    Functional: Safe to run again and from two processes at the same time.
    Technical: The migration lock covers the upgrade and the seed transaction.
    Errors: DatabaseUnavailableError, MigrationFailedError, MigrationsMissingError.
    """
    identity = None
    try:
        async with upgraded_database(settings) as (connection, upgrade):
            seed = identity_seed(settings)
            if seed is not None:
                async with AsyncSession(bind=connection) as session, session.begin():
                    identity = await seed_identity(session, seed)
    except CerberusError as error:
        log_event(
            level="error",
            event="db.migrate.fail",
            msg="The database migration fails.",
            subject=SERVICE,
            predicate="fails",
            object_=SERVICE,
            detail=f"code={error.code} reason={error.details.get('reason')}",
        )
        raise
    _log_upgrade(upgrade)
    if identity is not None and identity.created:
        _log_seed(identity)
    return upgrade
