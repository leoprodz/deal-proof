from segundo_lector.baseline import BM25, chunk_text, retrieve
from segundo_lector.eval import T2_GOLD, match_strategy, score_run, t2_retrieval_recall
from segundo_lector.verify import CitationCheck, Verification


def test_bm25_ranks_relevant_chunk_first():
    docs = ["cats are nice", "power congestion trading strategy", "weather tomorrow"]
    scores = BM25(docs).scores("congestion strategy")
    assert scores.index(max(scores)) == 1


def test_chunk_text_keeps_all_lines():
    text = "\n".join(f"line {i} with some words" for i in range(500))
    chunks = chunk_text(text, chunk_tokens=50, overlap=10)
    assert len(chunks) > 1
    assert "line 0" in chunks[0] and "line 499" in chunks[-1]


def test_retrieve_respects_window():
    chunks = ["\n".join(["word"] * 100) for _ in range(10)]
    chosen = retrieve("word", chunks, window_tokens=250)
    assert len(chosen) == 2


def test_match_strategy_uses_aliases():
    assert match_strategy("Load Shift") == "load shift"
    assert match_strategy("ricochet") == "ricochet / megawatt laundering"
    assert match_strategy("megawatt laundering") == "ricochet / megawatt laundering"
    assert match_strategy("made up thing") is None


def test_score_run_math():
    verification = Verification(
        [CitationCheck(0, 0, "msg-1", True), CitationCheck(0, 1, "msg-2", False)]
    )
    run = score_run([{}, {}], verification, ["load shift", "load shift", "invented"])
    assert run["recall"] == round(1 / 7, 3)
    assert run["precision"] == 0.5  # 1 matched of 2 unique emitted strategies
    assert run["citation_accuracy"] == 0.5


def test_t2_retrieval_recall_counts_gold_ids():
    chunks = [f"--- MSG {T2_GOLD[0]} x ---\nbody", "nothing", f"--- MSG {T2_GOLD[1]} y ---\nbody"]
    assert t2_retrieval_recall(chunks, [0, 1]) == 0.2
    assert t2_retrieval_recall(chunks, [0, 1, 2]) == 0.4
