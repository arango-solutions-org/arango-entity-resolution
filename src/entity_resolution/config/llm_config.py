"""``active_learning:`` in pipeline config, and the LLM provider it calls."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class LLMProviderConfig:
    """Structured LLM provider configuration.

    Translates provider/model settings into a litellm model string.
    litellm already supports Ollama natively via ``ollama/model_name``
    with ``base_url`` pointing at the local server.

    Example (Ollama)::

        LLMProviderConfig(provider='ollama', model='llama3.1:8b')
        # to_litellm_model_string() -> 'ollama/llama3.1:8b'

    Example (OpenRouter)::

        LLMProviderConfig(provider='openrouter', model='google/gemini-2.0-flash')
        # to_litellm_model_string() -> 'openrouter/google/gemini-2.0-flash'
    """

    PROVIDER_BASE_URLS = {
        "ollama": "http://localhost:11434",
    }

    VALID_PROVIDERS = ("openrouter", "openai", "anthropic", "ollama")

    def __init__(
        self,
        provider: str = "openrouter",
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key_env: Optional[str] = None,
        timeout_seconds: int = 60,
        healthcheck_on_start: bool = False,
        fallback_provider: Optional[str] = None,
    ):
        self.provider = provider
        self.model = model
        self.base_url = base_url or self.PROVIDER_BASE_URLS.get(provider)
        self.api_key_env = api_key_env
        self.timeout_seconds = timeout_seconds
        self.healthcheck_on_start = healthcheck_on_start
        self.fallback_provider = fallback_provider

        if fallback_provider is not None:
            import warnings

            # Parsed and validated so existing configs still load, but nothing
            # reads it: a failed call is not retried against another provider.
            warnings.warn(
                f"LLMProviderConfig.fallback_provider={fallback_provider!r} has no "
                "effect: provider fallback is not implemented, so a failed LLM "
                "call is not retried against another provider.",
                UserWarning,
                stacklevel=2,
            )

    def to_litellm_model_string(self) -> Optional[str]:
        """Return the litellm model string, or ``None`` if model is unset."""
        if not self.model:
            return None
        if self.provider in self.VALID_PROVIDERS:
            return f"{self.provider}/{self.model}"
        return self.model

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'LLMProviderConfig':
        return cls(
            provider=config_dict.get("provider", "openrouter"),
            model=config_dict.get("model"),
            base_url=config_dict.get("base_url"),
            api_key_env=config_dict.get("api_key_env"),
            timeout_seconds=config_dict.get("timeout_seconds", 60),
            healthcheck_on_start=config_dict.get("healthcheck_on_start", False),
            fallback_provider=config_dict.get("fallback_provider"),
        )

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "provider": self.provider,
            "timeout_seconds": self.timeout_seconds,
            "healthcheck_on_start": self.healthcheck_on_start,
        }
        if self.model is not None:
            result["model"] = self.model
        if self.base_url is not None:
            result["base_url"] = self.base_url
        if self.api_key_env is not None:
            result["api_key_env"] = self.api_key_env
        if self.fallback_provider is not None:
            result["fallback_provider"] = self.fallback_provider
        return result

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.provider not in self.VALID_PROVIDERS:
            errors.append(
                f"provider must be one of {self.VALID_PROVIDERS}, got: {self.provider!r}"
            )
        if self.timeout_seconds < 1:
            errors.append(
                f"timeout_seconds must be >= 1, got: {self.timeout_seconds}"
            )
        if self.fallback_provider is not None and self.fallback_provider not in self.VALID_PROVIDERS:
            errors.append(
                f"fallback_provider must be one of {self.VALID_PROVIDERS}, "
                f"got: {self.fallback_provider!r}"
            )
        return errors


class ActiveLearningConfig:
    """Opt-in active learning / LLM verification configuration.

    The ``llm`` field accepts a structured :class:`LLMProviderConfig`.
    When set, ``effective_model_string()`` prefers it over the bare
    ``model`` string for backward compatibility.
    """

    def __init__(
        self,
        enabled: bool = False,
        feedback_collection: Optional[str] = None,
        refresh_every: int = 100,
        model: Optional[str] = None,
        low_threshold: Optional[float] = None,
        high_threshold: Optional[float] = None,
        optimizer_target_precision: float = 0.95,
        optimizer_min_samples: int = 20,
        llm: Optional[LLMProviderConfig] = None,
        mask_fields: Optional[List[str]] = None,
    ):
        self.enabled = enabled
        self.feedback_collection = feedback_collection
        self.refresh_every = refresh_every
        self.model = model
        # Unset means the verifier's default band, which has no evidence behind
        # it (PRD REQ-L05); band_is_default lets the pipeline say so.
        from ..learning.review_band import DEFAULT_REVIEW_BAND

        self.band_is_default = low_threshold is None and high_threshold is None
        self.low_threshold = DEFAULT_REVIEW_BAND[0] if low_threshold is None else low_threshold
        self.high_threshold = DEFAULT_REVIEW_BAND[1] if high_threshold is None else high_threshold
        self.optimizer_target_precision = optimizer_target_precision
        self.optimizer_min_samples = optimizer_min_samples
        self.llm = llm
        #: Fields whose values are hashed before a record is sent to the LLM.
        #: Identifier-like fields only: the model then sees equality, not the
        #: value, which costs verdict quality on anything fuzzy.
        self.mask_fields = list(mask_fields or [])

    def effective_model_string(self) -> Optional[str]:
        """Return the litellm model string, preferring ``llm`` over bare ``model``."""
        if self.llm is not None:
            return self.llm.to_litellm_model_string()
        return self.model

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'ActiveLearningConfig':
        """Create from dictionary."""
        llm_dict = config_dict.get("llm")
        llm = LLMProviderConfig.from_dict(llm_dict) if llm_dict else None
        return cls(
            enabled=config_dict.get('enabled', False),
            feedback_collection=config_dict.get('feedback_collection'),
            refresh_every=config_dict.get('refresh_every', 100),
            model=config_dict.get('model'),
            low_threshold=config_dict.get('low_threshold'),
            high_threshold=config_dict.get('high_threshold'),
            optimizer_target_precision=config_dict.get('optimizer_target_precision', 0.95),
            optimizer_min_samples=config_dict.get('optimizer_min_samples', 20),
            llm=llm,
            mask_fields=config_dict.get('mask_fields'),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result: Dict[str, Any] = {
            'enabled': self.enabled,
            'refresh_every': self.refresh_every,
            'optimizer_target_precision': self.optimizer_target_precision,
            'optimizer_min_samples': self.optimizer_min_samples,
        }
        if self.feedback_collection is not None:
            result['feedback_collection'] = self.feedback_collection
        if self.model is not None:
            result['model'] = self.model
        if self.llm is not None:
            result['llm'] = self.llm.to_dict()
        if self.mask_fields:
            result['mask_fields'] = list(self.mask_fields)
        # Only a chosen band round-trips; writing the default back out would
        # turn "nobody chose this" into an explicit setting.
        if not self.band_is_default:
            result['low_threshold'] = self.low_threshold
            result['high_threshold'] = self.high_threshold
        return result

    def validate(self) -> List[str]:
        """Validate active learning configuration."""
        errors = []
        if self.refresh_every < 1:
            errors.append(f"refresh_every must be >= 1, got: {self.refresh_every}")
        if not all(isinstance(f, str) and f for f in self.mask_fields):
            errors.append(f"mask_fields must be a list of field names, got: {self.mask_fields!r}")
        if not 0.0 <= self.low_threshold <= 1.0:
            errors.append(f"low_threshold must be between 0.0 and 1.0, got: {self.low_threshold}")
        if not 0.0 <= self.high_threshold <= 1.0:
            errors.append(f"high_threshold must be between 0.0 and 1.0, got: {self.high_threshold}")
        if self.low_threshold >= self.high_threshold:
            errors.append(
                f"low_threshold ({self.low_threshold}) must be < high_threshold ({self.high_threshold})"
            )
        if not 0.0 < self.optimizer_target_precision <= 1.0:
            errors.append(
                "optimizer_target_precision must be > 0.0 and <= 1.0, "
                f"got: {self.optimizer_target_precision}"
            )
        if self.optimizer_min_samples < 1:
            errors.append(
                f"optimizer_min_samples must be >= 1, got: {self.optimizer_min_samples}"
            )
        if self.llm is not None:
            errors.extend(self.llm.validate())
        return errors
