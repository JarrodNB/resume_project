"""Give Logfire traces a cost for every model we bill, even ones genai-prices does not know yet.

Pydantic AI writes `operation.cost` on each model-call span from the genai-prices catalogue.
The catalogue bundled with the pinned package can lag behind new models (it has no
gpt-6.1-terra), and the hourly background download only helps once it has finished and
only when it succeeds. This module adds our reviewed rates from `llm/model_prices.py` for
any model the catalogue cannot find, so the trace cost matches what Rails bills.

Only missing models are added. A model genai-prices already prices keeps its catalogue
entry, so nothing is counted twice. Realtime speech models (separate audio rates) are
never added here; their sessions record their own cost.
"""

import dataclasses
import re
from decimal import Decimal

from genai_prices import UpdatePrices, types
from genai_prices.data_snapshot import DataSnapshot, get_snapshot, set_custom_snapshot

from llm.model_prices import MODEL_PRICES, ModelPrice


def _catalogue_entry(model_name: str, price: ModelPrice) -> types.ModelInfo:
    """A genai-prices model for one reviewed price, matching dated snapshots like the billing does."""
    rates = {"input_mtok": price.input, "cache_read_mtok": price.cached_input, "output_mtok": price.output,
             "cache_write_mtok": price.cache_write}
    return types.ModelInfo(
        id=model_name,
        match=types.ClauseOr(or_=[types.ClauseEquals(equals=model_name),
                                  types.ClauseRegex(regex=rf"^{re.escape(model_name)}-\d{{4}}-\d{{2}}-\d{{2}}$")]),
        price_comments="Careerdrafter reviewed rate from llm/model_prices.py.",
        prices=types.ModelPrice(**{unit: Decimal(str(rate)) for unit, rate in rates.items() if rate is not None}),
    )


def with_reviewed_prices(snapshot: DataSnapshot) -> DataSnapshot:
    """Return the snapshot plus our reviewed rates for the models it cannot price.

    Returns the same snapshot when nothing is missing, so calling it again is harmless.
    """
    missing: dict[str, list[types.ModelInfo]] = {}
    for priced_name, price in MODEL_PRICES.items():
        provider_id, _, model_name = priced_name.partition(":")
        if not model_name or price.audio_input is not None:
            continue
        try:
            provider = snapshot.find_provider(None, provider_id, None)
        except LookupError:
            continue  # a provider genai-prices does not know at all is left unpriced
        if provider.find_model(model_name, all_providers=snapshot.providers) is None:
            missing.setdefault(provider.id, []).append(_catalogue_entry(model_name, price))
    if not missing:
        return snapshot
    providers = [dataclasses.replace(provider, models=[*provider.models, *missing[provider.id]])
                 if provider.id in missing else provider for provider in snapshot.providers]
    return DataSnapshot(providers, from_auto_update=snapshot.from_auto_update, timestamp=snapshot.timestamp)


class ReviewedPriceUpdater(UpdatePrices):
    """The genai-prices hourly download, with our reviewed rates filling any gaps it leaves."""

    def fetch(self) -> DataSnapshot | None:
        # A None snapshot would make genai-prices fall back to its bundled data, without our rates.
        return with_reviewed_prices(super().fetch() or get_snapshot())


def install_reviewed_trace_prices() -> None:
    """Make the prices in use now (bundled or already downloaded) cover every billed model."""
    set_custom_snapshot(with_reviewed_prices(get_snapshot()))
