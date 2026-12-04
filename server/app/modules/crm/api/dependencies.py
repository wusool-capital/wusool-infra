"""The crm service the routes share; who is calling comes from `identity`."""

from typing import Annotated

from fastapi import Depends

from app.modules.crm.application.service import CrmService
from app.modules.crm.bootstrap import crm_service

Service = Annotated[CrmService, Depends(crm_service)]
