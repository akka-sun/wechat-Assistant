from insightflow.runtime.summary import SummaryRequest, SummaryResponse


class FakeSummaryModel:
    def __init__(self, response: SummaryResponse | Exception) -> None:
        self._response = response
        self.requests: list[SummaryRequest] = []

    async def summarize(
        self,
        request: SummaryRequest,
        timeout_seconds: float,
    ) -> SummaryResponse:
        self.requests.append(request.model_copy(deep=True))
        if isinstance(self._response, Exception):
            raise self._response
        return self._response
