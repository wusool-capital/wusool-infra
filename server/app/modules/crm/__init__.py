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
from app.modules.crm.application.ports.roles import RoleWriterPort
from app.modules.crm.application.service import CrmService
from app.modules.crm.bootstrap import configure_role_writer, crm_service
from app.modules.crm.domain.roles import BuyersPage, SellersPage
from app.modules.utilities.api.problems import ProblemDetail

__all__ = [
    "ApiModel",
    "BuyerFilterOptionsView",
    "BuyerFilterQuery",
    "BuyerQuery",
    "BuyerRoleView",
    "BuyersPage",
    "CrmService",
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
