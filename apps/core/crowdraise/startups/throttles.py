from rest_framework.request import Request

from crowdraise.platform.throttling import _Throttle, _user_or_ip


class RecheckThrottle(_Throttle):
    scope = "artifact_recheck"
    rate_setting = "THROTTLE_ARTIFACT_RECHECK"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)


class EinViewThrottle(_Throttle):
    scope = "ein_view"
    rate_setting = "THROTTLE_EIN_VIEW"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)


class PitchTurnThrottle(_Throttle):
    scope = "pitch_turn"
    rate_setting = "THROTTLE_PITCH_TURN"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)
