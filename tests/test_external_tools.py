from __future__ import annotations

from dataclasses import asdict

import json

from liquidbiopsy_agent.analysis import run_copywriter_like_cnv_proxy
from liquidbiopsy_agent.methods import (
    bootstrap_external_tools,
    external_tool_status,
    external_tool_bootstrap_keys,
    get_external_tool_spec,
    get_external_tool_spec_for_method,
    install_external_tool,
    list_external_tool_specs,
    recommend_liquid_biopsy_methods,
)
from liquidbiopsy_agent.shell import (
    _external_tool_key_from_text,
    _looks_like_copywriter_proxy_request,
    _looks_like_external_tool_status_request,
)


REQUESTED_TOOL_KEYS = {
    "methylbert",
    "cfdecon",
    "celfie_ish",
    "celfeer",
    "uxm",
    "methatlas",
    "cfnome",
    "metdecode",
    "cpgpt",
    "methylgpt",
    "methformer",
    "cfmethylpre",
    "dorado_modkit",
    "copywriter",
    "facets",
    "purecn",
    "bayescnv",
    "cfdna_uniflow",
    "cfdnafe",
    "cfdnaanalyzer",
    "emit",
    "deepfrag",
    "finaletoolkit",
    "cnvkit",
}


def test_external_tool_registry_covers_requested_tools() -> None:
    keys = {spec.key for spec in list_external_tool_specs()}
    assert REQUESTED_TOOL_KEYS.issubset(keys)
    for spec in list_external_tool_specs():
        for method_key in spec.method_keys:
            assert get_external_tool_spec_for_method(method_key) is not None


def test_external_tool_specs_model_cross_language_runtime_types() -> None:
    assert get_external_tool_spec("purecn").r_package_checks == ("PureCN",)
    assert get_external_tool_spec("facets").r_package_checks == ("facets",)
    assert get_external_tool_spec("dorado_modkit").executable_checks == ("modkit",)
    assert get_external_tool_spec("methylbert").conda_env == "liquid_tool_methylbert"


def test_external_tool_bootstrap_profiles_are_user_facing() -> None:
    core = external_tool_bootstrap_keys("core")
    all_tools = external_tool_bootstrap_keys("all")
    dry_run = bootstrap_external_tools(profile="core", execute=False)

    assert {"cnvkit", "finaletoolkit", "purecn", "facets", "dorado_modkit"}.issubset(set(core))
    assert set(core).issubset(set(all_tools))
    assert dry_run["execute"] is False
    assert dry_run["tool_count"] == len(core)
    assert "Dry run" in dry_run["note"]


def test_copywriter_is_explicit_reimplementation_candidate() -> None:
    spec = get_external_tool_spec("copywriter")
    status = external_tool_status("copywriter")
    dry_run = install_external_tool("copywriter", execute=False)

    assert spec.reimplementation_candidate is True
    assert spec.compatibility_proxy_key == "copywriter_like_cnv_proxy"
    assert status.reimplementation_candidate is True
    assert status.compatibility_proxy_api == "liquidbiopsy_agent.analysis.run_copywriter_like_cnv_proxy"
    assert status.compatibility_proxy_cli.startswith("liquid-agent copywriter-proxy")
    assert status.auto_installable is False
    assert status.ready is False
    assert dry_run["installable"] is False
    assert "old r-base" in dry_run["reason"].lower()


def test_method_advice_exposes_external_runtime_status() -> None:
    advice = recommend_liquid_biopsy_methods(query="PureCN FACETS CopywriteR Dorado modkit", limit=8)
    methods = {item["key"]: item for item in advice["methods"]}

    assert methods["purecn_targeted_copy_number"]["external_tool_status"]["key"] == "purecn"
    assert methods["facets_allele_specific_cnv"]["external_tool_status"]["key"] == "facets"
    assert methods["dorado_modkit_nanopore_methylation"]["external_tool_status"]["key"] == "dorado_modkit"
    assert methods["copywriter_offtarget_cnv"]["external_tool_status"]["reimplementation_candidate"] is True
    assert methods["copywriter_offtarget_cnv"]["external_tool_status"]["compatibility_proxy_key"] == "copywriter_like_cnv_proxy"
    assert asdict(external_tool_status("copywriter"))["cannot_auto_install_reason"]


def test_shell_can_recognize_natural_external_tool_status_question() -> None:
    text = "Check whether PureCN is callable and installed locally."

    assert _looks_like_external_tool_status_request(text) is True
    assert _external_tool_key_from_text(text) == "purecn"


def test_shell_can_recognize_natural_copywriter_proxy_request() -> None:
    assert _looks_like_copywriter_proxy_request("Run the internal CopywriteR-like CNV proxy on this folder.") is True
    assert _looks_like_copywriter_proxy_request("Is CopywriteR installed locally?") is False


def test_copywriter_like_cnv_proxy_runs_on_toy_interval_inputs(tmp_path) -> None:
    input_dir = tmp_path / "intervals"
    input_dir.mkdir()
    (input_dir / "sample_a.bed").write_text(
        "\n".join(
            [
                "chr1\t100\t170",
                "chr1\t200\t270",
                "chr1\t1250000\t1250100",
                "chr2\t200\t260",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (input_dir / "sample_b.bed").write_text(
        "\n".join(
            [
                "chr1\t100\t170",
                "chr1\t1300000\t1300100",
                "chr1\t1350000\t1350100",
                "chr2\t200\t260",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    exclude_bed = tmp_path / "targets.bed"
    exclude_bed.write_text("chr1\t180\t300\n", encoding="utf-8")

    summary = run_copywriter_like_cnv_proxy(
        input_path=input_dir,
        output_dir=tmp_path / "out",
        exclude_regions=exclude_bed,
        bin_size=1_000_000,
    )

    assert summary["method"] == "copywriter_like_cnv_proxy"
    assert summary["samples"] == 2
    payload = json.loads((tmp_path / "out" / "copywriter_like__analysis_summary.json").read_text(encoding="utf-8"))
    assert payload["samples"] == 2
    counts = (tmp_path / "out" / "copywriter_like__bin_counts.csv").read_text(encoding="utf-8")
    assert "sample_a" in counts
    assert "sample_b" in counts
    signal = (tmp_path / "out" / "copywriter_like__bin_signal.csv").read_text(encoding="utf-8")
    assert "log2_ratio" in signal
    assert "segment_mean_log2" in signal
