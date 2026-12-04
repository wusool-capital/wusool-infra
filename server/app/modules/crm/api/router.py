"""Thin routes: parse, authenticate, call the use case, return the view."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response

from app.modules.crm.api.dependencies import LookupServiceDep, Service
from app.modules.crm.api.problems import problem
from app.modules.crm.api.schemas import (
    BuyerCreate,
    BuyerFilterOptionsView,
    BuyerQuery,
    BuyerRolePage,
    BuyerRoleView,
    BuyerUpdate,
    OrganizationPage,
    OrganizationParams,
    OrganizationView,
    PersonLookupPage,
    PersonLookupView,
    PersonParams,
    SellerCreate,
    SellerFilterOptionsView,
    SellerQuery,
    SellerRolePage,
    SellerRoleView,
    SellerUpdate,
)
from app.modules.identity import (
    CurrentUser,
    Idempotent,
    Permission,
    WriteContext,
    idempotency_key,
    require,
    write_context,
)
from app.modules.utilities.api.problems import ProblemDetail

_PROBLEMS: dict[int | str, dict[str, type[ProblemDetail]]] = {
    status: {"model": ProblemDetail}
    for status in (400, 401, 403, 404, 409, 412, 422, 428, 502, 503)
}

router = APIRouter(prefix="/api/v1", tags=["crm"], responses=_PROBLEMS)

IfMatch = Annotated[str | None, Header()]
BuyerIdempotency = Annotated[Idempotent, idempotency_key("buyer_role.create")]
SellerIdempotency = Annotated[Idempotent, idempotency_key("seller_role.create")]
# Declared after the idempotency claim, so it commits before the claim's release runs.
Unit = Annotated[WriteContext, Depends(write_context)]


def _require_if_match(if_match: str | None) -> str:
    if not if_match:
        raise problem(
            428,
            "if_match_required",
            "Precondition required",
            "Reload the page and try again: this edit has no version to check against.",
        )
    return if_match


def _etag(response: Response, etag: str) -> None:
    response.headers["ETag"] = f'"{etag}"'


@router.get(
    "/organizations",
    operation_id="listOrganizations",
    response_model=OrganizationPage,
    dependencies=[require(Permission.ORGANIZATIONS_VIEW)],
)
async def list_organizations(
    service: LookupServiceDep, query: OrganizationParams
) -> OrganizationPage:
    page = await service.organizations(query.q, query.cursor, query.limit)
    return OrganizationPage(
        rows=[OrganizationView.model_validate(row) for row in page.rows],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/people",
    operation_id="listPeople",
    response_model=PersonLookupPage,
    dependencies=[require(Permission.PEOPLE_VIEW)],
)
async def list_people(service: LookupServiceDep, query: PersonParams) -> PersonLookupPage:
    page = await service.people(query.q, query.cursor, query.limit)
    return PersonLookupPage(
        rows=[PersonLookupView.model_validate(row) for row in page.rows],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/buyer-roles",
    operation_id="listBuyerRoles",
    response_model=BuyerRolePage,
    dependencies=[require(Permission.BUYERS_VIEW)],
)
async def list_buyer_roles(
    _user: CurrentUser, service: Service, query: BuyerQuery
) -> BuyerRolePage:
    page = await service.buyers(query.to_domain(), query.cursor, query.limit)
    return BuyerRolePage(
        rows=[BuyerRoleView.model_validate(row) for row in page.rows],
        matched=page.matched,
        total=page.total,
        next_cursor=page.next_cursor,
        options=BuyerFilterOptionsView.model_validate(page.options),
    )


@router.post(
    "/buyer-roles",
    operation_id="addBuyer",
    response_model=BuyerRoleView,
    status_code=201,
    dependencies=[require(Permission.BUYERS_EDIT)],
)
async def add_buyer(
    body: BuyerCreate,
    user: CurrentUser,
    service: Service,
    idem: BuyerIdempotency,
    unit: Unit,
    response: Response,
) -> BuyerRoleView:
    if idem.replay is not None:
        role = await service.buyer(idem.replay.resource_id)
        response.status_code = idem.replay.response_status
    else:
        role = await service.add_buyer(user, body.to_domain())
        await unit.record_resource(
            event_type="buyer_role.created",
            summary="Buyer role created",
            resource="buyer_role",
            resource_id=role.id,
            response_status=201,
            idempotency=idem,
        )
    response.headers["Location"] = f"/api/v1/buyer-roles/{role.id}"
    _etag(response, role.etag)
    return BuyerRoleView.model_validate(role)


@router.get(
    "/buyer-roles/{role_id}",
    operation_id="getBuyerRole",
    response_model=BuyerRoleView,
    dependencies=[require(Permission.BUYERS_VIEW)],
)
async def get_buyer_role(
    role_id: str, _user: CurrentUser, service: Service, response: Response
) -> BuyerRoleView:
    role = await service.buyer(role_id)
    _etag(response, role.etag)
    return BuyerRoleView.model_validate(role)


@router.patch(
    "/buyer-roles/{role_id}",
    operation_id="updateBuyer",
    response_model=BuyerRoleView,
    dependencies=[require(Permission.BUYERS_EDIT)],
)
async def update_buyer(
    role_id: str,
    body: BuyerUpdate,
    user: CurrentUser,
    service: Service,
    response: Response,
    if_match: IfMatch = None,
) -> BuyerRoleView:
    role = await service.edit_buyer(user, role_id, body.to_domain(), _require_if_match(if_match))
    _etag(response, role.etag)
    return BuyerRoleView.model_validate(role)


@router.get(
    "/seller-roles",
    operation_id="listSellerRoles",
    response_model=SellerRolePage,
    dependencies=[require(Permission.SELLERS_VIEW)],
)
async def list_seller_roles(
    _user: CurrentUser, service: Service, query: SellerQuery
) -> SellerRolePage:
    page = await service.sellers(query.to_domain(), query.cursor, query.limit)
    return SellerRolePage(
        rows=[SellerRoleView.model_validate(row) for row in page.rows],
        matched=page.matched,
        total=page.total,
        next_cursor=page.next_cursor,
        options=SellerFilterOptionsView.model_validate(page.options),
    )


@router.post(
    "/seller-roles",
    operation_id="addSeller",
    response_model=SellerRoleView,
    status_code=201,
    dependencies=[require(Permission.SELLERS_EDIT)],
)
async def add_seller(
    body: SellerCreate,
    user: CurrentUser,
    service: Service,
    idem: SellerIdempotency,
    unit: Unit,
    response: Response,
) -> SellerRoleView:
    if idem.replay is not None:
        role = await service.seller(idem.replay.resource_id)
        response.status_code = idem.replay.response_status
    else:
        role = await service.add_seller(user, body.to_domain())
        await unit.record_resource(
            event_type="seller_role.created",
            summary="Seller role created",
            resource="seller_role",
            resource_id=role.id,
            response_status=201,
            idempotency=idem,
        )
    response.headers["Location"] = f"/api/v1/seller-roles/{role.id}"
    _etag(response, role.etag)
    return SellerRoleView.model_validate(role)


@router.get(
    "/seller-roles/{role_id}",
    operation_id="getSellerRole",
    response_model=SellerRoleView,
    dependencies=[require(Permission.SELLERS_VIEW)],
)
async def get_seller_role(
    role_id: str, _user: CurrentUser, service: Service, response: Response
) -> SellerRoleView:
    role = await service.seller(role_id)
    _etag(response, role.etag)
    return SellerRoleView.model_validate(role)


@router.patch(
    "/seller-roles/{role_id}",
    operation_id="updateSeller",
    response_model=SellerRoleView,
    dependencies=[require(Permission.SELLERS_EDIT)],
)
async def update_seller(
    role_id: str,
    body: SellerUpdate,
    user: CurrentUser,
    service: Service,
    response: Response,
    if_match: IfMatch = None,
) -> SellerRoleView:
    role = await service.edit_seller(user, role_id, body.to_domain(), _require_if_match(if_match))
    _etag(response, role.etag)
    return SellerRoleView.model_validate(role)
