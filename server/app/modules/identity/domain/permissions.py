"""Permission codes the Engine's routes require. Each matches a `ref.permissions.code`."""

from enum import StrEnum


class Permission(StrEnum):
    PROFILE_VIEW_OWN = "profile.view_own"
    PROFILE_EDIT_OWN = "profile.edit_own"
    BUYERS_VIEW = "buyers.view"
    BUYERS_EDIT = "buyers.edit"
    SELLERS_VIEW = "sellers.view"
    SELLERS_EDIT = "sellers.edit"
    ORGANIZATIONS_VIEW = "organizations.view"
    PEOPLE_VIEW = "people.view"
