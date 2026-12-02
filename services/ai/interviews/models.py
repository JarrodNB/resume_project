"""Admit and price each concrete interviewer or screening model request.

Accounting wraps the provider, below agent validation retries, for both whole and
streamed requests. Missing or unexpected
usage remains unknown, and transport retries are disabled in both provider clients.
Luna and Terra use implicit prompt caching fixed to the 30-minute lifetime, so cache reads
and writes are priced exactly. Unsupported long-context or inconsistent token counts cannot
become a known bill.
"""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx
import httpx2
from openai import AsyncOpenAI
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.models.typesafe import TypeSafeModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.typesafe import TypeSafeProvider
from typesafe_sdk import AsyncTypeSafeClient, RetryPolicy

from conversation_logging import observe_request
from interviews.audio_providers import ProviderError
from interviews.provider_calls import ProviderCalls
from interviews.provider_transport import provider_transport
from llm.model_prices import build_model_usage, priced_cache_settings


class InterviewModel(WrapperModel):
    """One registered observation per actual model request, including invalid outputs."""

    def __init__(self, wrapped, rails, claim, stage, provider, model):
        super().__init__(wrapped)
        # Pydantic AI's model span already carries this request's cost.
        self.calls, self.claim = ProviderCalls(rails, model_spans_record_cost=True), claim
        self.stage, self.provider_name, self.configured = stage, provider, model

    def _request_settings(self, settings):
        output_cap = 4096 if self.claim.kind == "preparation" and self.stage == "interviewer" else 1024
        model_settings = {**(settings or {}), **({"max_tokens": output_cap} if self.provider_name == "openai" else {})}
        if self.provider_name == "openai":
            model_settings["openai_service_tier"] = "default"
        # Luna and Terra cache writes are pinned to the priced lifetime; Nano keeps its default.
        model_settings.update(priced_cache_settings(f"{self.provider_name}:{self.configured}"))
        return model_settings

    def _known_usage(self, response):
        usage = response.usage
        # Never price an unknown model as the configured one or fabricate zero. The price
        # check rejects inconsistent counts and long-context input, leaving usage unknown.
        if response.model_name in {self.configured, f"{self.provider_name}:{self.configured}"} and (
            usage.input_tokens > 0 or usage.output_tokens > 0
        ):
            priced = build_model_usage(f"{self.provider_name}:{self.configured}", usage)
            if priced.cost_microdollars is not None:
                return [priced.model_dump(exclude={"model"}, exclude_none=True)]
        return []

    async def request(self, messages, settings, model_request_parameters):
        entries = []

        async def dispatch():
            nonlocal entries
            response = await observe_request(self.wrapped, messages, self._request_settings(settings), model_request_parameters)
            entries = self._known_usage(response)
            return response, entries

        response = await self.calls.run(self.claim, self.stage, self.provider_name, self.configured, dispatch)
        if not entries:
            raise ProviderError("unknown_provider_usage")
        return response

    @asynccontextmanager
    async def request_stream(self, messages, settings, model_request_parameters, run_context=None):
        """Stream one accounted request; only a complete, priced response becomes a known bill."""
        entries = []

        def finished(response):
            nonlocal entries
            entries = self._known_usage(response) if response.state == "complete" else []
            return entries

        async with self.calls.stream(self.claim, self.stage, self.provider_name, self.configured,
                lambda: self.wrapped.request_stream(messages, self._request_settings(settings),
                                                    model_request_parameters, run_context),
                finished) as response:
            yield response
        if not entries:
            raise ProviderError("unknown_provider_usage")


class InterviewModels:
    """Own clients for fixed approved models; construction requires both credentials."""

    def __init__(self, *, openai_key, typesafe_key, openai_transport=None, typesafe_transport=None):
        if not isinstance(openai_key, str) or not openai_key.strip() or not isinstance(typesafe_key, str) or not typesafe_key.strip():
            raise ValueError("Missing interview provider credentials")
        self._stack = AsyncExitStack()
        self.openai = AsyncOpenAI(api_key=openai_key, max_retries=0, base_url="https://api.openai.com/v1",
                                 http_client=httpx.AsyncClient(trust_env=False,
                                     transport=openai_transport or provider_transport(httpx.AsyncHTTPTransport), timeout=30))
        self.typesafe = AsyncTypeSafeClient(api_key=typesafe_key, retry=RetryPolicy(max_retries=0),
                                           base_url="https://api.typesafe.ai", timeout=3,
                                           http_client=httpx2.AsyncClient(trust_env=False,
                                               transport=typesafe_transport or provider_transport(httpx2.AsyncHTTPTransport), timeout=3))
        self.models = {
            "gpt-6-luna": OpenAIResponsesModel("gpt-6-luna", provider=OpenAIProvider(openai_client=self.openai)),
            "gpt-6.1-terra": OpenAIResponsesModel("gpt-6.1-terra", provider=OpenAIProvider(openai_client=self.openai)),
            "gpt-5-nano": OpenAIResponsesModel("gpt-5-nano", provider=OpenAIProvider(openai_client=self.openai)),
            "jev-1.13.0": TypeSafeModel("jev-1.13.0", provider=TypeSafeProvider(typesafe_client=self.typesafe)),
        }

    async def __aenter__(self):
        await self._stack.enter_async_context(self.openai)
        await self._stack.enter_async_context(self.typesafe)
        return self

    async def __aexit__(self, *exc):
        return await self._stack.__aexit__(*exc)

    def accounted(self, rails, claim, stage, model):
        provider = "typesafe" if model == "jev-1.13.0" else "openai"
        return InterviewModel(self.models[model], rails, claim, stage, provider, model)
