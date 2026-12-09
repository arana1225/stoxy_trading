import json
import os
import re
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv

load_dotenv()

POSITIVE_TOKENS = {
    "beat", "growth", "surge", "gain", "approval", "upgrade", "strong", "record",
    "expansion", "profit", "bullish", "outperform", "win", "acquire",
}
NEGATIVE_TOKENS = {
    "miss", "drop", "fall", "downgrade", "weak", "loss", "probe", "fine",
    "lawsuit", "debt", "default", "fraud", "bearish", "cut", "resign",
}


@dataclass
class SentimentResult:
    label: str
    score: float
    confidence: float
    model_name: str
    reasoning: str | None = None


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _coerce_confidence(value: Any) -> float:
    if isinstance(value, str):
        normalized = value.strip().lower()
        confidence_map = {
            "very high": 0.95,
            "high": 0.85,
            "medium": 0.6,
            "moderate": 0.6,
            "low": 0.35,
            "very low": 0.2,
        }
        if normalized in confidence_map:
            return confidence_map[normalized]
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.5


def _label_from_score(score: float) -> str:
    if score > 0.1:
        return "positive"
    if score < -0.1:
        return "negative"
    return "neutral"


class BaseSentimentEngine:
    model_name = "base"

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        raise NotImplementedError


class KeywordSentimentEngine(BaseSentimentEngine):
    model_name = "keyword"

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        tokens = set(re.findall(r"[A-Za-z]+", (text or "").lower()))
        positive_hits = sum(token in POSITIVE_TOKENS for token in tokens)
        negative_hits = sum(token in NEGATIVE_TOKENS for token in tokens)
        total_hits = positive_hits + negative_hits
        if total_hits == 0:
            score = 0.0
            confidence = 0.15
        else:
            score = float((positive_hits - negative_hits) / total_hits)
            confidence = _clamp(0.35 + 0.15 * total_hits, 0.2, 0.85)
        return SentimentResult(
            label=_label_from_score(score),
            score=score,
            confidence=confidence,
            model_name=self.model_name,
            reasoning="keyword_financial_tokens",
        )


class ProviderSentimentEngine(BaseSentimentEngine):
    model_name = "provider"

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        context = context or {}
        score = float(context.get("provider_sentiment_score", 0.0) or 0.0)
        relevance = float(context.get("provider_relevance_score", 0.0) or 0.0)
        confidence = _clamp(max(abs(score), relevance), 0.2, 0.98)
        provider = context.get("provider", "provider")
        return SentimentResult(
            label=_label_from_score(score),
            score=score,
            confidence=confidence,
            model_name=f"{provider}_sentiment",
            reasoning="provider_score",
        )


class FinBertSentimentEngine(BaseSentimentEngine):
    def __init__(self, model_name: str = "ProsusAI/finbert") -> None:
        self.model_name = model_name
        self._classifier = None

    def _get_classifier(self):
        if self._classifier is None:
            from transformers import pipeline

            self._classifier = pipeline(
                "text-classification",
                model=self.model_name,
                tokenizer=self.model_name,
            )
        return self._classifier

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        classifier = self._get_classifier()
        result = classifier((text or "")[:512])[0]
        raw_label = str(result.get("label", "neutral")).lower()
        score_value = float(result.get("score", 0.5) or 0.5)

        if "positive" in raw_label:
            score = score_value
        elif "negative" in raw_label:
            score = -score_value
        else:
            score = 0.0

        return SentimentResult(
            label=_label_from_score(score),
            score=float(_clamp(score, -1.0, 1.0)),
            confidence=float(_clamp(score_value, 0.2, 0.99)),
            model_name=self.model_name,
            reasoning="finbert_classification",
        )


class OpenAISentimentEngine(BaseSentimentEngine):
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI

            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError("OPENAI_API_KEY is not set.")
            self._client = OpenAI(api_key=api_key)
        return self._client

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        client = self._get_client()
        context = context or {}
        prompt = (
            "You are scoring financial sentiment for Indian equity research. "
            "Return compact JSON with keys: label, score, confidence, reasoning. "
            "Score must be between -1 and 1. Confidence must be between 0 and 1. "
            f"Provider={context.get('provider', 'unknown')}; Source={context.get('source', 'unknown')}; "
            f"Ticker={context.get('ticker', 'unknown')}.\n\n"
            f"Text:\n{text[:4000]}"
        )
        request_kwargs = {
            "model": self.model_name,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Return only valid JSON. Keep reasoning under 20 words. "
                        "Confidence must be numeric between 0 and 1."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
        if not self.model_name.startswith("gpt-5"):
            request_kwargs["temperature"] = 0

        response = client.chat.completions.create(**request_kwargs)
        payload = json.loads(response.choices[0].message.content)
        score = float(payload.get("score", 0.0) or 0.0)
        confidence = _coerce_confidence(payload.get("confidence", 0.5) or 0.5)
        return SentimentResult(
            label=str(payload.get("label")
                      or _label_from_score(score)).lower(),
            score=float(_clamp(score, -1.0, 1.0)),
            confidence=float(_clamp(confidence, 0.0, 1.0)),
            model_name=self.model_name,
            reasoning=str(payload.get("reasoning", "openai_sentiment"))[:120],
        )


class HybridSentimentEngine(BaseSentimentEngine):
    model_name = "hybrid"

    def __init__(
        self,
        provider_threshold: float,
        finbert_threshold: float,
        openai_threshold: float,
        use_finbert: bool,
        use_openai: bool,
        openai_model: str,
        finbert_model_name: str,
        logger=None,
    ) -> None:
        self.provider_engine = ProviderSentimentEngine()
        self.keyword_engine = KeywordSentimentEngine()
        self.provider_threshold = provider_threshold
        self.finbert_threshold = finbert_threshold
        self.openai_threshold = openai_threshold
        self.use_finbert = use_finbert
        self.use_openai = use_openai
        self.openai_model = openai_model
        self.finbert_model_name = finbert_model_name
        self.logger = logger
        self._finbert_engine = None
        self._openai_engine = None

    def _get_finbert_engine(self) -> FinBertSentimentEngine | None:
        if not self.use_finbert:
            return None
        if self._finbert_engine is None:
            try:
                self._finbert_engine = FinBertSentimentEngine(
                    self.finbert_model_name)
            except Exception as exc:
                if self.logger:
                    self.logger.warning(
                        "FinBERT unavailable, falling back: %s", exc)
                self.use_finbert = False
        return self._finbert_engine

    def _get_openai_engine(self) -> OpenAISentimentEngine | None:
        if not self.use_openai:
            return None
        if self._openai_engine is None:
            try:
                self._openai_engine = OpenAISentimentEngine(self.openai_model)
            except Exception as exc:
                if self.logger:
                    self.logger.warning(
                        "OpenAI sentiment unavailable, falling back: %s", exc)
                self.use_openai = False
        return self._openai_engine

    def score(self, text: str, context: dict[str, Any] | None = None) -> SentimentResult:
        context = context or {}
        provider_result = self.provider_engine.score(text, context)
        if provider_result.confidence >= self.provider_threshold:
            return provider_result

        finbert_engine = self._get_finbert_engine()
        if finbert_engine is not None:
            try:
                finbert_result = finbert_engine.score(text, context)
                if (
                    finbert_result.confidence >= self.finbert_threshold
                    or finbert_result.confidence >= self.openai_threshold
                    or not self.use_openai
                ):
                    return finbert_result
            except Exception as exc:
                if self.logger:
                    self.logger.warning(
                        "FinBERT scoring failed, falling back: %s", exc)

        openai_engine = self._get_openai_engine()
        if openai_engine is not None:
            try:
                return openai_engine.score(text, context)
            except Exception as exc:
                if self.logger:
                    self.logger.warning(
                        "OpenAI scoring failed, falling back: %s", exc)

        return self.keyword_engine.score(text, context)


def build_sentiment_engine(sentiment_cfg: dict[str, Any] | None = None, logger=None) -> BaseSentimentEngine:
    sentiment_cfg = sentiment_cfg or {}
    engine_name = str(sentiment_cfg.get("engine", "hybrid")).lower()

    if engine_name == "keyword":
        return KeywordSentimentEngine()
    if engine_name == "provider":
        return ProviderSentimentEngine()
    if engine_name == "finbert":
        return FinBertSentimentEngine(
            sentiment_cfg.get("finbert_model_name", "ProsusAI/finbert")
        )
    if engine_name == "openai":
        return OpenAISentimentEngine(
            sentiment_cfg.get("model", "gpt-5")
        )

    return HybridSentimentEngine(
        provider_threshold=float(sentiment_cfg.get(
            "provider_confidence_threshold", 0.6)),
        finbert_threshold=float(sentiment_cfg.get(
            "finbert_confidence_threshold", 0.7)),
        openai_threshold=float(sentiment_cfg.get(
            "openai_confidence_threshold", 0.55)),
        use_finbert=bool(sentiment_cfg.get("use_finbert", False)),
        use_openai=bool(sentiment_cfg.get("use_openai", False)),
        openai_model=str(sentiment_cfg.get("model", "gpt-5")),
        finbert_model_name=str(sentiment_cfg.get(
            "finbert_model_name", "ProsusAI/finbert")),
        logger=logger,
    )
