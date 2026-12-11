from liquidbiopsy_agent.pipeline.nodes.meth_proxy import count_midpoints_fallback, load_regions


def test_builtin_counter_matches_half_open_interval_join(tmp_path):
    regions = tmp_path / "panel.bed"
    regions.write_text("1\t5\t10\n1\t5\t10\n1\t7\t11\n01\t10\t12\n")
    samples = tmp_path / "samples.bed"
    # At 5 both duplicate regions match, at 7 all three match, at 10 only one.
    samples.write_text("1\t4\t6\n1\t6\t8\n1\t9\t11\n1\t11\t12\n01\t10\t11\n2\t5\t6\n")
    assert count_midpoints_fallback(samples, load_regions(regions)) == 7
