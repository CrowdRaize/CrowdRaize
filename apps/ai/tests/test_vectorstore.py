"""ADVS-F01: the Chroma client (ADVS-T08..T12)."""

from uuid import uuid4

import pytest

from app.errors import ApiError
from app.providers.embeddings import FakeEmbeddingProvider
from app.vectorstore import MEMORY_URL, VectorStore, validate_collection_name


class OtherProvider(FakeEmbeddingProvider):
    name = "other"


def make_store(dim: int = 64, provider: type[FakeEmbeddingProvider] = FakeEmbeddingProvider) -> VectorStore:
    return VectorStore(MEMORY_URL, lambda: provider(dim))


def axis(index: int, sign: float = 1.0, dim: int = 64) -> list[float]:
    return [sign if i == index else 0.0 for i in range(dim)]


def test_advs_t08_collection_names() -> None:
    startup = f"startup_{uuid4()}"
    assert validate_collection_name(startup) == startup
    assert validate_collection_name("kb_global") == "kb_global"
    for name in ("startup_x", "kb_other", startup.capitalize(), f"{startup}/..", f"{startup}\n", ""):
        with pytest.raises(ApiError) as error:
            validate_collection_name(name)
        assert (error.value.code, error.value.status) == ("collection_not_allowed", 400)


def test_advs_t09_cosine_becomes_a_similarity_between_0_and_1() -> None:
    store, name = make_store(), f"startup_{uuid4()}"
    vectors = {"same": axis(0), "orthogonal": axis(1), "opposite": axis(0, -1.0)}
    store.upsert(name, list(vectors), list(vectors), list(vectors.values()), [{"k": 1}] * 3)
    found = {hit.id: hit.similarity for hit in store.query(name, axis(0), 3)}
    assert found == pytest.approx({"same": 1.0, "orthogonal": 0.5, "opposite": 0.0}, abs=1e-6)


@pytest.mark.parametrize(
    ("dim", "provider", "current"),
    [
        (128, FakeEmbeddingProvider, {"provider": "fake", "dim": 128}),
        (64, OtherProvider, {"provider": "other", "dim": 64}),
    ],
)
def test_advs_t10_a_collection_of_another_embedder_is_refused(
    dim: int, provider: type[FakeEmbeddingProvider], current: dict[str, object]
) -> None:
    name = f"startup_{uuid4()}"
    make_store().collection(name)
    with pytest.raises(ApiError) as error:
        make_store(dim, provider).collection(name)
    assert (error.value.code, error.value.status) == ("embedding_mismatch", 409)
    assert error.value.details["stored"] == {"provider": "fake", "dim": 64}
    assert error.value.details["current"] == current


def test_advs_t11_missing_and_small_collections() -> None:
    store, name = make_store(), f"startup_{uuid4()}"
    assert store.query(name, axis(0), 5) == []
    assert store.exists(name) is False  # asking did not create it
    store.upsert(name, ["a", "b"], ["a", "b"], [axis(0), axis(1)], [{"k": 1}] * 2)
    assert len(store.query(name, axis(0), 50)) == 2


def test_advs_t12_unreachable_chroma() -> None:
    store = VectorStore("http://127.0.0.1:9", lambda: FakeEmbeddingProvider(64))
    with pytest.raises(ApiError) as error:
        store.query("kb_global", axis(0), 1)
    assert (error.value.code, error.value.status) == ("ai_unavailable", 503)
    assert error.value.message == "The knowledge store is temporarily unavailable."
