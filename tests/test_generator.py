import gen_data_dict
from tests.conftest import REPO_ROOT, run_validate_spec


def test_otters_generates_valid_spec(data_dict_bin):
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    assert "name: Otter" in out
    assert "name: Territory" in out
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output
