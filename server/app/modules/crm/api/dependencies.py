"""The crm services the routes share; who is calling comes from `identity`."""

from typing import Annotated

from fastapi import Depends

from app.modules.crm.application.lookup_service import LookupService
from app.modules.crm.application.service import CrmService
from app.modules.crm.bootstrap import crm_service, lookup_service

Service = Annotated[CrmService, Depends(crm_service)]
LookupServiceDep = Annotated[LookupService, Depends(lookup_service)]
