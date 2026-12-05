from healthrag.ingestion.phi import redact, contains_phi
from healthrag.ingestion.entities import get_resolver
from healthrag.ingestion.loaders import Document
from healthrag.ingestion.chunking import chunk_document
from healthrag.ingestion.tokenizer import count_tokens
from healthrag.ingestion.extract import extract_triples
from healthrag.config import HP


def test_phi_redaction_covers_identifiers():
    t, c = redact("patient Jonathan Q. Sample MRN 00481516 SSN 123-45-6789 DOB 04/12/1961 jon@x.org 555-201-3344 Aadhaar 4821 7733 9015")
    assert not contains_phi(t) and {"SSN", "MRN", "EMAIL", "PHONE", "AADHAAR", "NAME"} <= set(c)


def test_canonical_resolution_brand_generic_codes():
    r = get_resolver()
    assert r.resolve("Zocor").id == r.resolve("simvastatin").id == r.resolve("36567").id == "RXN:36567"
    assert r.resolve("N18.4").id == r.resolve("CKD stage 4").id == "ICD10:N18.4"
    assert [e.id for e in r.entities_in("Coumadin with Pacerone")] == ["RXN:11289", "RXN:703"]


def test_chunk_size_overlap_and_table_integrity():
    para = " ".join(f"Metformin requires dose adjustment in chronic kidney disease stage 3 note {i}." for i in range(300))
    doc = Document("D", "d.md", "# T\n## Sec\n" + para + "\n| Drug | Tier | Prior Authorization | Policy |\n|---|---|---|---|\n| simvastatin | Tier 2 | Yes | PA-CARD-014 |\n", "md")
    ch = chunk_document(doc)
    assert len(ch) > 2 and all(c.tokens <= HP.chunk_size + 5 for c in ch)
    assert all(c.text.startswith("[T > Sec]") for c in ch)               # header preserved
    assert sum("| simvastatin |" in c.text and "| Drug |" in c.text for c in ch) == 1   # table never split
    assert "RXN:6809" in ch[0].entity_ids                                  # chunk -> entity pointer


def test_triple_extraction_patterns():
    doc = Document("D", "d.md", "# T\n## S\nClarithromycin inhibits CYP3A4 (strong inhibition).\nCo-administration of simvastatin with clarithromycin is a major interaction (severity: major) that increases risk of rhabdomyolysis.\n", "md")
    ts = {(t.head, t.relation, t.tail): t for c in chunk_document(doc) for t in extract_triples(c)}
    assert ("RXN:21212", "INHIBITS", "ENZ:CYP3A4") in ts
    i = ts[("RXN:36567", "INTERACTS_WITH", "RXN:21212")]
    assert i.props["severity"] == "major" and i.props["outcome"] == "rhabdomyolysis" and i.weight == 1.0
    assert not any(k[1] == "INCREASES_RISK_OF" for k in ts)                # no mis-attributed single-drug risk


def test_tokenizer_budget():
    assert 0 < count_tokens("hello world") < 5
