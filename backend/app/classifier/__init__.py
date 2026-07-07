from app.classifier.embedding_classifier import EmbeddingClassifier
from app.router.capabilities import RequiredCapabilities

_classifier = EmbeddingClassifier()


async def classify(transcript: str) -> RequiredCapabilities:
    return await _classifier.classify(transcript)


__all__ = ["classify"]
