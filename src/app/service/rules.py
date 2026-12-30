import asyncio
import re

import yaml
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import ConflictError, InvalidInputError, NotFoundError
from ..infra.realtime import notify
from ..model import Court, Ruleset, User
from ..schema.rules import Publication
from .venue import get_venue, require_management


class PolicyLoader(yaml.SafeLoader):
    """Only allow small trees of plain YAML values, with unique string keys."""

    depth = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        if (
            self.depth >= 10
            or getattr(event, "anchor", None)
            or getattr(event, "tag", None)
        ):
            raise yaml.YAMLError(
                "Anchors, aliases, explicit tags and deep nesting are not allowed"
            )
        self.depth += 1
        try:
            node = super().compose_node(parent, index)
            if node is None:
                raise yaml.YAMLError("Invalid YAML node")
            # PyYAML otherwise converts padded integers as octal and times as base 60.
            if node.tag in {"tag:yaml.org,2002:int", "tag:yaml.org,2002:float"}:
                if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:[.][0-9]+)?", node.value):
                    raise InvalidInputError(
                        "Use plain decimal numbers without leading zeros"
                    )
            if node.tag not in {
                "tag:yaml.org,2002:map",
                "tag:yaml.org,2002:seq",
                "tag:yaml.org,2002:str",
                "tag:yaml.org,2002:int",
                "tag:yaml.org,2002:float",
                "tag:yaml.org,2002:null",
            }:
                raise yaml.YAMLError("Unsupported YAML type")
            return node
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise yaml.YAMLError("Invalid or duplicate key")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def parse_rules(source: str) -> Publication:
    try:
        return Publication.model_validate(yaml.load(source, Loader=PolicyLoader))
    except (yaml.YAMLError, ValidationError, ValueError, OverflowError) as exc:
        raise InvalidInputError(
            "Invalid pricing or refund policy. Check the YAML schema and tier order."
        ) from exc


async def load_rules(
    db: AsyncSession, venue_id: int, version: int | None = None
) -> Ruleset:
    query = select(Ruleset).where(Ruleset.venue_id == venue_id)
    if version is not None:
        query = query.where(Ruleset.version == version)
    rules = await db.scalar(query.order_by(Ruleset.version.desc()).limit(1))
    if rules is None:
        if version is None:
            raise ConflictError("Venue has no published pricing rules")
        raise NotFoundError()
    return rules


async def read_rules(
    db: AsyncSession, user: User, venue_id: int, version: int | None
) -> Ruleset:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user)
    return await load_rules(db, venue_id, version)


async def publish_rules(
    db: AsyncSession, user: User, venue_id: int, source: str
) -> Ruleset:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    policy = await asyncio.to_thread(parse_rules, source)
    # Acquire before reading the latest version, so the next statement sees the prior commit.
    await get_venue(db, venue_id, lock=True)
    ids = {c.court_id for c in policy.pricing.courts}
    if ids:
        active = set(
            await db.scalars(
                select(Court.id).where(
                    Court.venue_id == venue_id,
                    Court.archived_at.is_(None),
                    Court.id.in_(ids),
                )
            )
        )
        if ids != active:
            raise InvalidInputError("Choose active courts from this venue for pricing")
    current = await db.scalar(
        select(Ruleset.version)
        .where(Ruleset.venue_id == venue_id)
        .order_by(Ruleset.version.desc())
        .limit(1)
    )
    version = (current or 0) + 1
    if policy.version is not None and policy.version != version:
        raise ConflictError("Expected the next rule version")
    rules = Ruleset(
        venue_id=venue.id,
        version=version,
        published_by=user.id,
        body=policy.model_dump(mode="json", by_alias=True, exclude={"version"}),
    )
    await notify(db, venue_id)
    db.add(rules)
    await db.commit()
    return rules
