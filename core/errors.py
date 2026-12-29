class RuleError(Exception):
    """A business rule stopped the action. Carries every reason, so the user can fix them in one go."""

    def __init__(self, *problems):
        self.problems = [p for p in problems if p]
        super().__init__(' '.join(self.problems))


class AccessDenied(RuleError):
    """The user's role or project access does not allow the action."""
