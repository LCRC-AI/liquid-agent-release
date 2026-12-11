from pathlib import Path
import threading

import pysam
import pytest

from liquidbiopsy_agent.analysis import cfrna_target_sequence_detection as target


def record(sequence="ACGT" * 20, *, mapq=60, cigar=None, start=0, flag=65, score=160, extra_tags=()):
    read = pysam.AlignedSegment()
    read.query_name = "pair"
    read.query_sequence = sequence
    read.flag = flag
    read.reference_id = 0
    read.reference_start = start
    read.mapping_quality = mapq
    read.cigartuples = cigar or [(0, len(sequence))]
    read.query_qualities = pysam.qualitystring_to_array("I" * len(sequence))
    read.tags = list(extra_tags) + ([] if score is None else [("AS", score)])
    return read


def fastq(path, entries):
    path.write_bytes(b"".join(b"@" + name + b"\n" + seq + b"\n+\n" + qual + b"\n" for name, seq, qual in entries))
    return path


def metadata(**kwargs):
    values = dict(molecular_material="cfRNA", specimen_type="plasma", representation="paired_fastq_reads",
        library_orientation="R1_forward_R2_reverse", library_protocol="test declared library",
        platform="Illumina", database_version="fixture-v1", reference_build="GRCh38-cds",
        database_provenance="explicit synthetic engineering reference")
    values.update(kwargs)
    return target.TargetSequenceInput(**values)


def resources(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    word = b"ACGTTGCATGTCAGTA"
    left = source / "r1.fastq"
    right = source / "r2.fastq"
    fastq(left, [(b"pair/1", b"A" * 40, b"I" * 40)])
    fastq(right, [(b"pair/2", b"T" * 40, b"I" * 40)])
    n1 = source / "n1.tsv"
    n2 = source / "n2.tsv"
    n1.write_bytes(word + b"\n")
    n2.write_bytes(target.reverse_complement(word) + b"\n")
    ann = source / "IEDB.tsv"
    ann.write_text(word.decode() + "\t" + word.decode() + "\tWT->MUT\tENST1\ttest\n")
    gene = source / "genes.tsv"
    gene.write_text("ENST1\tENSG1\tTEST\n")
    index = source / "index"
    for suffix in target.INDEX_SUFFIXES:
        Path(str(index) + suffix).write_bytes(b"synthetic-index-not-used")
    return dict(read1=left, read2=right, output_dir=tmp_path / "result", metadata=metadata(),
        nullomer_lists={"epitope": (n1, n2)}, annotation_files={"epitope": {"IEDB": ann}},
        indices={"epitope": index}, gene_map=gene, bowtie2_executable=tmp_path / "bowtie2-not-called")


def test_original_strict_quality_and_repeated_scan_positions():
    options = target.TargetDetectionOptions(nullomer_length=8, min_base_quality=20)
    word = b"ACGTACGT"
    sequence = word + word
    assert target.scan_nullomers(sequence, b"5" * len(sequence), {word}, options) == []
    assert target.scan_nullomers(sequence, b"6" * len(sequence), {word}, options) == [(word, 0), (word, 4), (word, 8)]
    assert target.reverse_complement(b"ACGTN") == b"NACGT"


def test_paired_ids_orientation_and_count_are_actual_not_row_inference(tmp_path):
    first = fastq(tmp_path / "1.fq", [(b"a/1", b"ACGT", b"IIII")])
    second = fastq(tmp_path / "2.fq", [(b"a/2", b"TGCA", b"IIII")])
    pairs = list(target.iter_paired_fastq(first, second, target.TargetDetectionOptions()))
    assert pairs[0][0].name == pairs[0][1].name == "a"
    fastq(second, [(b"wrong/2", b"TGCA", b"IIII")])
    with pytest.raises(ValueError, match="matching identifiers"):
        list(target.iter_paired_fastq(first, second, target.TargetDetectionOptions()))


@pytest.mark.parametrize("payload", [b"@a\nACGT\n+\nIII\n", b"@a\nACGT\n+\nIIII", b"@a\nacgt\n+\nIIII\n", b"@a\nACGT\n+\nIIII\n@a\nACGT\n+\nIIII\n"])
def test_invalid_fastq_rejected(tmp_path, payload):
    path = tmp_path / "bad.fq"
    path.write_bytes(payload)
    with pytest.raises(ValueError):
        list(target._read_fastq(path, max_records=5, check=lambda: None))


def test_no_silent_pair_limit_truncation(tmp_path):
    data = [(b"a", b"ACGT", b"IIII"), (b"b", b"ACGT", b"IIII")]
    a, b = fastq(tmp_path / "1.fq", data), fastq(tmp_path / "2.fq", data)
    with pytest.raises(ValueError, match="no silent truncation"):
        list(target.iter_paired_fastq(a, b, target.TargetDetectionOptions(max_pairs=1)))


def test_source_as_slope_and_named_tag_fix():
    options = target.TargetDetectionOptions()
    assert options.score_slope == 1.85
    read = record(sequence="A" * 35, mapq=0, score=64, extra_tags=[("NM", 0)])
    assert target.alignment_filter(read, options, kind="epitope") is None
    read.set_tag("AS", 63)
    assert target.alignment_filter(read, options, kind="epitope") == "low_alignment_score"
    read.set_tag("AS", None)
    assert target.alignment_filter(read, options, kind="epitope") == "missing_alignment_score"


def test_author_fixture_library_compatibility_is_separate_and_records_inactive_lengths(tmp_path):
    path = tmp_path / "legacy.tsv"
    path.write_bytes(b"ACGTTGCATGTCAGTA\nACGTTGCATGTCAGTN\nA\n")
    with pytest.raises(ValueError, match="strict nullomer"):
        target.read_nullomer_list(path, target.TargetDetectionOptions())
    active = target.read_nullomer_list(path, target.TargetDetectionOptions(library_policy="author_fixture_compatibility"))
    assert active == {b"ACGTTGCATGTCAGTA", b"ACGTTGCATGTCAGTN"}
    _, audit = target.read_nullomer_list(path, target.TargetDetectionOptions(library_policy="author_fixture_compatibility"), with_audit=True)
    assert audit["source_rows"] == 3 and audit["inactive_non_k_length_rows"] == 1


def test_high_mapq_source_clipping_and_primary_filter():
    options = target.TargetDetectionOptions()
    read = record(cigar=[(4, 60), (0, 20)], score=40)
    assert target.alignment_filter(read, options, kind="epitope") is None
    read.mapping_quality = 0
    assert target.alignment_filter(read, options, kind="epitope") == "excessive_soft_clipping"
    read.flag |= 256
    assert target.alignment_filter(read, options, kind="epitope") == "nonprimary_alignment"


def test_fusion_actual_both_sides_and_deletion_is_not_coverage():
    options = target.TargetDetectionOptions()
    assert target.alignment_filter(record(sequence="A" * 10, start=495), options, kind="fusion") is None
    assert target.alignment_filter(record(sequence="A" * 10, start=496), options, kind="fusion") == "insufficient_junction_overlap"
    assert target.alignment_filter(record(sequence="A" * 10, start=490, cigar=[(0, 4), (2, 11), (0, 6)]), options, kind="fusion") == "insufficient_junction_overlap"


def test_mapped_read_counts_not_occurrences_or_independent_molecules(tmp_path):
    options = target.TargetDetectionOptions(nullomer_length=8)
    word = b"ACGTACGT"
    ann = tmp_path / "ann.tsv"
    ann.write_text(word.decode() + ";\t" + word.decode() + "\tWT->MUT\tENST1\ttest\n")
    gene = tmp_path / "gene.tsv"
    gene.write_text("ENST1\tENSG1\tTEST\n")
    candidates, homology = target.load_candidate_annotations({"IEDB": ann}, gene, options, kind="epitope")
    homology[word].add("homologous-transcript")
    bam = tmp_path / "alignments.bam"
    with pysam.AlignmentFile(str(bam), "wb", header={"HD": {"VN": "1.6"}, "SQ": [{"SN": "ENST1.4", "LN": 1000}]}) as out:
        out.write(record(sequence="ACGTACGTACGTACGT", flag=65))
        out.write(record(sequence="ACGTACGTACGTACGT", flag=129, extra_tags=[("XS", 31)]))
    raw, summary, diag = target.count_target_alignments(bam, candidates, homology, options,
        kind="epitope", evidence_file=tmp_path / "evidence.tsv")
    assert raw[0]["read_count"] == summary[0]["read_count"] == 2
    assert summary[0]["read_pair_support"] == summary[0]["both_mates_support"] == 1
    assert summary[0]["independent_molecule_support"] is None
    assert summary[0]["ambiguous_read_support"] == 2
    assert summary[0]["nullomer_count"] == 1
    assert diag["candidate_evidence_rows"] == 2


@pytest.mark.parametrize("invalid", [dict(molecular_material="cfDNA"), dict(representation="gene_matrix"),
    dict(specimen_type="CSF"), dict(library_orientation="unstranded"), dict(platform="")])
def test_material_and_specific_sequence_contract(invalid):
    with pytest.raises(ValueError):
        metadata(**invalid).validate()


def test_valid_negative_is_completed_without_faking_alignment_or_clinical_absence(tmp_path):
    args = resources(tmp_path)
    result = target.run_target_sequence_detection(**args)
    assert result["summary"]["detection_status"] == "no_reportable_candidate_support"
    assert result["summary"]["input_pairs"] == 1
    assert result["summary"]["clinical_inference"] is False
    assert result["summary"]["independent_molecule_support"] is None
    assert (args["output_dir"] / ".complete.json").is_file()
    original = (args["output_dir"] / "summary.json").read_bytes()
    with pytest.raises(ValueError, match="new output directory"):
        target.run_target_sequence_detection(**args)
    assert (args["output_dir"] / "summary.json").read_bytes() == original


def test_cancellation_and_library_mismatch_do_not_publish(tmp_path):
    args = resources(tmp_path)
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        target.run_target_sequence_detection(**args, cancel_event=event)
    assert not args["output_dir"].exists()
    args["nullomer_lists"]["epitope"][1].write_text("AAAAAAAAAAAAAAAA\n")
    with pytest.raises(ValueError, match="exact reverse complements"):
        target.run_target_sequence_detection(**args)
    assert not args["output_dir"].exists()
    assert not list(tmp_path.glob(".result.owned-*"))
