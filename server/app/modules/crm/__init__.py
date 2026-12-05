"""Buyer and seller roles for the Engine: reads with server-side filters, search and
cursor paging, and writes sent through `ddl_commands` (Attio first, then Postgres).
The `engine` module composes these into page views."""

from app.modules.crm.api.problems import ProblemError, install_problem_handlers, problem
from app.modules.crm.api.router import router
from app.modules.crm.api.schemas import (
    ApiModel,
    BuyerFilterOptionsView,
    BuyerFilterQuery,
    BuyerQuery,
    BuyerRoleView,
    PersonView,
    SellerFilterOptionsView,
    SellerFilterQuery,
    SellerQuery,
    SellerRoleView,
    TeamMemberView,
)
from app.modules.crm.application.ports.core_mirror import CoreMirrorPort
from app.modules.crm.application.ports.roles import RoleWriterPort
from app.modules.crm.application.service import CrmService
from app.modules.crm.bootstrap import configure_role_writer, crm_service
from app.modules.crm.domain.core_records import (
    CoreBuyerRole,
    CoreInteractionStats,
    CoreMandate,
    CoreMandateStats,
    CoreMeeting,
    CoreNote,
    CoreOrganization,
    CorePairDeal,
    CorePerson,
    CoreSellerRole,
    CoreUser,
    MirrorEntity,
    MirrorEvent,
    MirrorOutcome,
    MirrorTally,
    SkipCode,
    SkipReason,
    TallyLine,
    ref_missing,
)
from app.modules.crm.domain.roles import BuyersPage, SellersPage
from app.modules.crm.persistence.core_links import (
    BUYER_TARGET_SECTOR,
    CORE_LINKS,
    CodeSource,
    LinkSpec,
    junction_codes,
    resolve_codes,
)
from app.modules.crm.persistence.core_mirror import (
    NoopCoreMirror,
    SqlAlchemyCoreMirror,
    core_dual_write_enabled,
    core_mirror,
)
from app.modules.utilities.api.problems import ProblemDetail

__all__ = [
    "ApiModel",
    "BuyerFilterOptionsView",
    "BuyerFilterQuery",
    "BuyerQuery",
    "BuyerRoleView",
    "BuyersPage",
    "CoreBuyerRole",
    "CoreInteractionStats",
    "CoreMandate",
    "CoreMandateStats",
    "CorePairDeal",
    "CoreMeeting",
    "CoreMirrorPort",
    "LinkSpec",
    "CoreNote",
    "CoreOrganization",
    "CorePerson",
    "CoreSellerRole",
    "CoreUser",
    "CodeSource",
    "BUYER_TARGET_SECTOR",
    "CORE_LINKS",
    "CrmService",
    "MirrorEntity",
    "MirrorEvent",
    "MirrorOutcome",
    "MirrorTally",
    "SkipCode",
    "SkipReason",
    "TallyLine",
    "NoopCoreMirror",
    "SqlAlchemyCoreMirror",
    "core_dual_write_enabled",
    "core_mirror",
    "junction_codes",
    "ref_missing",
    "resolve_codes",
    "PersonView",
    "RoleWriterPort",
    "ProblemDetail",
    "ProblemError",
    "SellerFilterOptionsView",
    "SellerFilterQuery",
    "SellerQuery",
    "SellerRoleView",
    "SellersPage",
    "TeamMemberView",
    "configure_role_writer",
    "crm_service",
    "install_problem_handlers",
    "problem",
    "router",
]
