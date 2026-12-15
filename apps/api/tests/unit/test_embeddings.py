from app.pipeline.embeddings import HashingEmbedder, chunk_text


def test_chunks_overlap_and_cover_text():
    text = " ".join(f"word{i}" for i in range(1000))
    chunks = chunk_text(text, size=500, overlap=50)
    assert len(chunks) > 5
    assert all(len(c) <= 500 for c in chunks)
    assert chunks[0].split()[0] == "word0"
    assert chunks[-1].split()[-1] == "word999"


def test_short_and_empty_text():
    assert chunk_text("hello") == ["hello"]
    assert chunk_text("   ") == []


def test_hashing_embedder_is_normalised_and_deterministic():
    emb = HashingEmbedder(64)
    a, b = emb.embed(["invoice total due", "invoice total due"])
    assert a == b
    assert abs(sum(v * v for v in a) - 1) < 1e-9
