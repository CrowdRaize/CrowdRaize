"""The `embeddings` provider (ADVS-F01). Vectors come from the AI service, which decides fake or real."""

from crowdraise.platform import providers


class EmbeddingsClient:
    def embed(self, texts: list[str]) -> list[list[float]]:
        body = providers.get("llm").post("/v1/embeddings/embed", {"texts": texts}, user_id=None, task=None)
        vectors: list[list[float]] = body["vectors"]
        return vectors


def register_provider() -> None:
    providers.register("embeddings", interface=EmbeddingsClient, real=EmbeddingsClient, fake=EmbeddingsClient)
