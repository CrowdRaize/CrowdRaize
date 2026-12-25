from crowdraise.platform.errors import DomainError


class ReleaseNotAuthorized(DomainError):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("release_not_authorized", "This release is not authorized.", 409, {"reasons": reasons})
