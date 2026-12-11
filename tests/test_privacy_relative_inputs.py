import json

import pytest

from liquidbiopsy_agent.agent.privacy import PrivacyGateway


def test_relative_scientific_files_are_whole_resolvable_handles():
    gateway = PrivacyGateway()
    contract = {
        "read1": "test_run/sample_1.fastq",
        "read2": "test_run/sample_2.fastq.gz",
        "annotations": {"db": "nullomer_lists/annotation.tsv"},
        "index_prefix": "mapping_indices/author-index",
    }
    wire = json.loads(gateway.message(json.dumps(contract)))
    assert wire["read1"].startswith("local:")
    assert wire["read2"].startswith("local:")
    assert wire["annotations"]["db"].startswith("local:")
    assert "test_run/" not in json.dumps(wire)
    assert gateway.resolve(wire) == contract


def test_same_basename_in_distinct_directories_keeps_distinct_bindings():
    gateway = PrivacyGateway()
    wire = gateway.message("Compare first/counts.csv and second/counts.csv, without rerunning.")
    assert set(gateway.bindings.values()) == {"first/counts.csv", "second/counts.csv"}
    assert len(gateway.bindings) == 2
    assert "first/" not in wire and "second/" not in wire
    assert all(gateway.resolve(key) == path for key, path in gateway.bindings.items())


def test_urls_and_existing_handles_are_not_rebound():
    gateway = PrivacyGateway()
    message = "See https://example.org/study/counts.csv; use local:abcdef0123456789."
    assert gateway.message(message) == message
    assert not gateway.bindings


def test_assignment_labels_do_not_become_part_of_relative_resource_names():
    gateway=PrivacyGateway()
    wire=gateway.message('pairing=pairing.csv; file=inputs/longRNA.csv; seed=3; use https://example.org/x.csv')
    assert set(gateway.bindings.values())=={'pairing.csv','inputs/longRNA.csv'}
    assert 'pairing=local:' in wire and 'file=local:' in wire and 'seed=3' in wire
    assert 'https://example.org/x.csv' in wire
    assert all(gateway.resolve(handle)==name for handle,name in gateway.bindings.items())


def test_quoted_equals_filename_is_preserved_and_assignment_final_stop_is_not_a_filename():
    gateway=PrivacyGateway()
    wire=json.loads(gateway.message(json.dumps({'file':'sample=1.csv'})))
    assert gateway.resolve(wire)=={'file':'sample=1.csv'}
    other=PrivacyGateway(); wire=other.message('Use pairing=pairing.csv.')
    assert set(other.bindings.values())=={'pairing.csv'} and wire.endswith('.')


def test_resolved_traversal_still_fails_source_containment(tmp_path):
    from liquidbiopsy_agent.analysis.target_sequence_task_adapter import _path

    gateway = PrivacyGateway()
    handle = gateway.message("../outside.fastq")
    assert gateway.resolve(handle) == "../outside.fastq"
    with pytest.raises(ValueError, match="relative within"):
        _path(tmp_path, gateway.resolve(handle))


@pytest.mark.parametrize("data,index", [
    ("Input/sample1.bam", "Input/sample1.bam.bai"),
    ("Input/sample1.bam", "Input/sample1.bai"),
    ("alignments/sample.cram", "alignments/sample.cram.crai"),
    ("reference/genome.fasta", "reference/genome.fasta.fai"),
    ("variants/panel.vcf.gz", "variants/panel.vcf.gz.tbi"),
    ("alignments/sample.bam", "alignments/sample.bam.csi"),
])
@pytest.mark.parametrize("index_first", [False, True])
def test_data_and_index_are_distinct_whole_handles_in_either_order(data, index, index_first):
    gateway = PrivacyGateway()
    items = [("data", data), ("index", index)]
    if index_first:
        items.reverse()
    contract = {"files": dict(items), "repeat": {"data": data, "index": index}}
    wire_text = gateway.message(json.dumps(contract))
    wire = json.loads(wire_text)
    assert gateway.resolve(wire) == contract
    assert set(gateway.bindings.values()) == {data, index}
    assert len(gateway.bindings) == 2
    assert wire["files"]["data"] != wire["files"]["index"]
    for name, handle in wire["files"].items():
        assert handle == wire["repeat"][name]
        assert handle.startswith("local:") and len(handle) == len("local:") + 16
    assert data not in wire_text and index not in wire_text


def test_appending_index_suffix_does_not_create_or_resolve_a_new_handle():
    gateway = PrivacyGateway()
    bam = gateway.message("Input/sample1.bam")
    fabricated = bam + ".bai"
    before = dict(gateway.bindings)
    assert gateway.message(fabricated) == fabricated
    assert gateway.bindings == before
    assert gateway.resolve(fabricated) == fabricated  # Never derive a local path from a handle prefix.
    bai = gateway.message("Input/sample1.bam.bai")
    assert bai != fabricated and bai != bam
    assert gateway.resolve(bai) == "Input/sample1.bam.bai"
    assert gateway.resolve(bam) == "Input/sample1.bam"


def test_index_urls_existing_handles_and_sentence_punctuation_are_preserved():
    gateway = PrivacyGateway()
    external = "https://example.org/Input/sample1.bam.bai"
    wire = gateway.message(f"Use Input/sample1.bam and Input/sample1.bam.bai. See {external}.")
    assert external in wire
    assert len(gateway.bindings) == 2
    assert set(gateway.bindings.values()) == {"Input/sample1.bam", "Input/sample1.bam.bai"}
    assert ".bai" not in wire.replace(external, "")
