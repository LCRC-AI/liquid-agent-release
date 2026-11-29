"""Actual BAM pair semantics, rather than read spans masquerading as fragments."""
import hashlib
import pysam
from liquidbiopsy_agent.preprocessing.signal_inputs import _iter_alignment_fragments


def test_pairs_count_once_correct_signed_tlen_and_reject_invalid_pairs(tmp_path):
    path = tmp_path / "pairs.bam"
    header = {"HD": {"VN": "1.6"}, "SQ": [{"SN": "chr1", "LN": 1000}, {"SN": "chr2", "LN": 1000}]}
    def read(name, flag, start, mate, tlen, mate_ref=0):
        row = pysam.AlignedSegment()
        row.query_name = name; row.flag = flag; row.reference_id = 0; row.reference_start = start
        row.query_sequence = "A" * 30; row.cigartuples = [(0, 30)]; row.mapping_quality = 60
        row.next_reference_id = mate_ref; row.next_reference_start = mate; row.template_length = tlen
        return row
    with pysam.AlignmentFile(path, "wb", header=header) as out:
        for row in [read("positive", 99, 100, 170, 100), read("positive", 147, 170, 100, -100),
                    read("negative", 83, 370, 300, -100), read("negative", 163, 300, 370, 100),
                    read("zero", 99, 500, 550, 0), read("cross-chrom", 99, 500, 550, 100, 1),
                    read("improper", 65, 500, 550, 100), read("qcfail", 99 | 512, 500, 550, 100),
                    read("duplicate", 99 | 1024, 500, 550, 100), read("outside", 99, 970, 950, 200),
                    read("incoherent", 99, 500, 550, 10), read("mate-outside", 99, 500, 900, 100),
                    read("single", 0, 800, -1, 0)]:
            out.write(row)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    assert list(_iter_alignment_fragments(path)) == [("chr1", 100, 200), ("chr1", 300, 400), ("chr1", 800, 830)]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
