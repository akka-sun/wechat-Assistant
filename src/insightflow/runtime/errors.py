class RuntimeErrorBase(Exception):
    """Base class for sanitized errors safe to expose outside the runtime."""


class MaxStepsExceeded(RuntimeErrorBase):
    pass


class StructuredOutputError(RuntimeErrorBase):
    pass


class ContextBudgetExceeded(RuntimeErrorBase):
    pass


class ModelAuthenticationError(RuntimeErrorBase):
    pass


class ModelRateLimitError(RuntimeErrorBase):
    pass


class ModelTimeoutError(RuntimeErrorBase):
    pass


class ModelResponseError(RuntimeErrorBase):
    pass


class ModelProviderError(RuntimeErrorBase):
    pass
